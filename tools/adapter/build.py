"""Build `auditor/migrate/adapter/bittensor_v10*.py` from the official bittensor 10.5.0 wheel.

    python3 tools/adapter/build.py WHEEL --black PATH    write the files, formatted with black
    python3 tools/adapter/build.py WHEEL --check         compare them with the committed files

The templates hold what this project wrote. Everything a `#:take` line names is
copied from the wheel, without docstrings and torch, and `edits.py` lists each
place where the copy differs from the original. `--check` compares syntax trees,
so it needs no formatter and passes only if nothing else was changed. The wheel
is read as text; nothing in it is imported or run.

Template lines this script replaces:

    #:take MODULE NAME... | *       definitions of that v10 module
    #:recipes MODULE CLASS NAME TWIN_MODULE TWIN_CLASS
                                    the class's methods as generators, in a class NAME (recipes.py)
    #:recipe-functions MODULE NAME...
                                    the same for functions
    #:left-out                      v10 methods the adapter does not carry, with their v11 name
    #:groups PACKAGE                the client methods in each group of v10's `SubtensorApi`
    #:names MODULE NAME...          names the template defines itself, with their v10 module
    #:paths                         the table of all names, by v10 module
    #:net-paths                     the same for the names in `bittensor_v10_net.py`
    #:licence                       the licence of bittensor 10.5.0 and of this project
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import inspect
import re
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import recipes  # noqa: E402
from edits import EDITS, SKIP  # noqa: E402

ROOT = HERE.parent.parent
TEMPLATES = HERE / "templates"
OUTPUT = ROOT / "auditor" / "migrate" / "adapter"
NET = "bittensor_v10_net.py"
# Each file and its templates. The network file comes first: the other one lists its names.
FILES = {NET: "net.py", "bittensor_v10.py": "[0-9]*.py"}
WHEEL_SHA256 = "0003daae373f821436be256061690f6ded1dd5f0c32539c71c0916dea61c8dbb"
FORMATTING = "# fmt: off\n"
# v10 modules whose contents are plain names in the adapter: `settings.X` becomes `X`.
FLAT = frozenset({"settings", "networking", "epoch_schedule"})


class Clean(ast.NodeTransformer):
    """Docstrings out, torch branches out, one flat namespace."""

    def __init__(self, *, own_logging: bool) -> None:
        self.own_logging = own_logging  # inside v10's logging package `logging` is Python's

    def _without_docstring(self, node):
        self.generic_visit(node)
        node.body = [n for n in node.body if not _is_text(n)] or [ast.Pass()]
        return node

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = _without_docstring

    def visit_Attribute(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id in FLAT:
            return ast.Name(node.attr, node.ctx)
        return node

    def visit_Name(self, node):
        return ast.Name("stdlogging", node.ctx) if self.own_logging and node.id == "logging" else node

    def visit_Constant(self, node):
        if self.own_logging and isinstance(node.value, str) and re.match(r"logging\.[A-Z]", node.value):
            return ast.Constant("std" + node.value)
        return node

    def visit_If(self, node):
        self.generic_visit(node)
        return node.orelse if _asks_for_torch(node.test) else node

    def visit_IfExp(self, node):
        self.generic_visit(node)
        return node.orelse if _asks_for_torch(node.test) else node

    def visit_Subscript(self, node):
        self.generic_visit(node)
        if isinstance(node.value, ast.Name) and node.value.id == "NDArray":
            return ast.parse("np.ndarray", mode="eval").body
        if (
            isinstance(node.value, ast.Name)
            and node.value.id == "Union"
            and isinstance(node.slice, ast.Tuple)
        ):
            kept = [item for item in node.slice.elts if "torch." not in ast.unparse(item)]
            if len(kept) == 1:
                return kept[0]
            node.slice.elts = kept
        return node


def _is_text(node: ast.stmt) -> bool:
    return (
        isinstance(node, ast.Expr)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    )


def _asks_for_torch(node: ast.expr) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "use_torch"


def _defined(node: ast.stmt) -> list[str]:
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [target.id for target in node.targets if isinstance(target, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    return []


def _unit(node: ast.expr) -> str:
    """A token symbol in one of v10's three spellings: `"t"`, `chr(964)` or `b"...".decode()`."""
    if isinstance(node, ast.Constant):
        return node.value
    return chr(node.args[0].value) if node.args else node.func.value.value.decode()


def _compact_units(node: ast.Assign) -> str:
    """v10 spells its 439 token symbols one per line."""
    units = [_unit(item) for item in node.value.elts]
    rows, row = [], ""
    for unit in units:
        if len(row) + len(unit) > 84:
            rows.append(row)
            row = ""
        row += unit + " "
    rows.append(row.rstrip(" "))
    if "".join(rows).split(" ") != units:
        raise SystemExit("the unit list does not survive packing")
    return "units = UNITS = (\n" + "\n".join("    " + repr(row) for row in rows) + '\n).split(" ")'


class Builder:
    def __init__(self, wheel: Path) -> None:
        if hashlib.sha256(wheel.read_bytes()).hexdigest() != WHEEL_SHA256:
            raise SystemExit(f"{wheel} is not the official bittensor 10.5.0 wheel")
        self._archive = zipfile.ZipFile(wheel)
        self._trees: dict[str, ast.Module] = {}
        self._names: dict[str, str] = {}  # public name -> v10 module
        self._in_net: set[str] = set()
        self._file = ""
        self._left_out: dict[str, set[str]] = {}
        self._unused = set(EDITS)

    def tree(self, module: str) -> ast.Module:
        if module not in self._trees:
            self._trees[module] = ast.parse(self._archive.read(f"bittensor/{module}"))
        return self._trees[module]

    def edited(self, key: tuple[str, str], text: str) -> str:
        """`text` with the edits listed for `key`; each must fit exactly as often as it says."""
        for old, new, *times in EDITS.get(key, ()):
            found, wanted = text.count(old), times[0] if times else 1
            if found != wanted:
                raise SystemExit(
                    f"edit of {key}: {old!r} found {found} times, not {wanted}, in\n{text[:3000]}"
                )
            text = text.replace(old, new)
        self._unused.discard(key)
        return text

    def take(self, module: str, wanted: list[str]) -> str:
        own_logging = module == "core/threadpool.py" or (
            module.startswith("utils/btlogging") and not module.endswith("levels.py")
        )
        found: dict[str, ast.stmt] = {}
        for node in self.tree(module).body:
            for name in _defined(node):
                found.setdefault(name, node)
        if wanted == ["*"]:
            wanted = [name for name in found if name != "__all__" and (module, name) not in SKIP]
        out, done = [], set()
        for name in wanted:
            if name not in found:
                raise SystemExit(f"{module} defines no {name}")
            node = found[name]
            if id(node) in done:
                continue
            done.add(id(node))
            self.name(module, _defined(node))
            if name == "units":
                out.append(_compact_units(node))
                continue
            copy = Clean(own_logging=own_logging).visit(ast.parse(ast.unparse(node)).body[0])
            if isinstance(copy, ast.ClassDef):
                copy.body = [
                    item for item in copy.body if (module, f"{name}.{getattr(item, 'name', '')}") not in SKIP
                ] or [ast.Pass()]
            out.append(self.edited((module, name), ast.unparse(ast.fix_missing_locations(copy))))
        return "\n\n".join(out)

    def name(self, module: str, names: list[str]) -> None:
        """Record that v10 defines these public names in `module` ("-": nowhere)."""
        if module == "-":
            return
        if module.endswith(".py"):
            module = "bittensor." + module.removesuffix(".py").removesuffix("/__init__").replace("/", ".")
        for name in names:
            if name.startswith("_") and name != "__version__":
                continue
            if self._names.setdefault(name, module) != module:
                raise SystemExit(f"{name} is claimed by {self._names[name]} and {module}")
            if self._file == NET:
                self._in_net.add(name)

    def clean(self, node: ast.stmt, *, own_logging: bool = False) -> str:
        copy = Clean(own_logging=own_logging).visit(ast.parse(ast.unparse(node)).body[0])
        return ast.unparse(ast.fix_missing_locations(copy))

    def left_out(self, class_name: str, name: str) -> None:
        """Record a public method that the adapter does not carry."""
        if not name.startswith("_"):
            self._left_out.setdefault(class_name, set()).add(name)

    def left_out_table(self) -> str:
        """`{"transfer": "bittensor.Transfer", ...}`: what the migration rules name in its place."""
        sys.path.insert(0, str(ROOT))
        from auditor.migrate.rules import SUBTENSOR_METHODS

        rows = []
        for name in sorted(self._left_out.get("Subtensor", ())):
            rule = SUBTENSOR_METHODS.get(name)
            rows.append(f"    {name!r}: {rule.v11_ref if rule else None!r},\n")
        return "_LEFT_OUT = {\n" + "".join(rows) + "}"

    def groups(self, package: str) -> str:
        """`{"Queries": "query_constant query_map ...", ...}`: v10 has a class for each that only copies them."""
        rows = []
        for item in self.tree(f"{package}/__init__.py").body:
            if not isinstance(item, ast.ImportFrom) or item.level != 1 or item.module == "utils":
                continue
            group = item.names[0].name
            (init,) = [
                node
                for node in ast.walk(self.tree(f"{package}/{item.module}.py"))
                if isinstance(node, ast.FunctionDef)
            ]
            names = [node.targets[0].attr for node in init.body]
            if [ast.unparse(node) for node in init.body] != [f"self.{n} = subtensor.{n}" for n in names]:
                raise SystemExit(f"{group} of {package} does more than copy methods")
            rows.append(f"    {group!r}: {' '.join(names)!r},\n")
        return "_GROUPS = {\n" + "".join(rows) + "}"

    def name_table(self, title: str, *, in_net: bool) -> str:
        by_module: dict[str, list[str]] = {}
        for name, module in self._names.items():
            if (name in self._in_net) == in_net:
                by_module.setdefault(module, []).append(name)
        rows = [f"    {module!r}: {' '.join(sorted(by_module[module]))!r},\n" for module in sorted(by_module)]
        return title + " = {\n" + "".join(rows) + "}"

    def texts(self) -> dict[str, str]:
        texts = {name: self._text(name, templates) for name, templates in FILES.items()}
        if self._unused:
            raise SystemExit(f"edits that fit nothing: {sorted(self._unused)}")
        return texts

    def _text(self, file: str, templates: str) -> str:
        self._file = file
        out: list[str] = []
        for template in sorted(TEMPLATES.glob(templates)):
            for line in template.read_text(encoding="utf-8").split("\n"):
                word, *rest = line.split() or [""]
                if word == "#:take":
                    out.append(self.take(rest[0], rest[1:]))
                elif word == "#:names":
                    self.name(rest[0], rest[1:])
                elif word == "#:groups":
                    out.append(self.groups(*rest))
                elif word == "#:recipes":
                    out.append(recipes.build(self, *rest))
                elif word == "#:recipe-functions":
                    out.append(recipes.functions(self, rest[0], rest[1:]))
                else:
                    out.append(line)
        text = "\n".join(out)
        for word, block in (
            (
                "#:licence\n",
                lambda: (TEMPLATES / "licence.txt").read_text(encoding="utf-8"),
            ),
            ("#:paths", lambda: self.name_table("_NAMES", in_net=False)),
            ("#:net-paths", lambda: self.name_table("_NET_NAMES", in_net=True)),
            ("#:left-out", self.left_out_table),
        ):
            if word in text:
                text = text.replace(word, block())
        return text


def _shape(text: str) -> str:
    """The syntax tree, with docstrings as black indents them."""
    tree = ast.parse(text)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and _is_text(node.body[0]):
                node.body[0].value.value = inspect.cleandoc(node.body[0].value.value).strip()
    return ast.dump(tree)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("wheel", type=Path)
    parser.add_argument(
        "--check",
        action="store_true",
        help="compare with the committed file, write nothing",
    )
    parser.add_argument("--black", default="black", help="the black to format with")
    args = parser.parse_args()
    failed = False
    for name, text in Builder(args.wheel).texts().items():
        path = OUTPUT / name
        if args.check:
            same = _shape(text) == _shape(path.read_text(encoding="utf-8"))
            failed |= not same
            verdict = "is" if same else "is NOT"
            print(f"{path.relative_to(ROOT)} {verdict} what the official wheel and the templates give")
            continue
        # black leaves a file with `# fmt: off` alone, so that line goes in last.
        if text.count(FORMATTING) != 1:
            raise SystemExit(f"{name}: the head template needs one {FORMATTING!r} line")
        path.write_text(text.replace(FORMATTING, ""), encoding="utf-8")
        subprocess.run([args.black, "-q", "-l", "100", "-t", "py310", str(path)], check=True)
        first, _, rest = path.read_text(encoding="utf-8").partition("\n")
        path.write_text(f"{first}\n{FORMATTING}{rest}", encoding="utf-8")
        print(f"{path.relative_to(ROOT)}: {rest.count(chr(10)) + 2} lines, {path.stat().st_size} bytes")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
