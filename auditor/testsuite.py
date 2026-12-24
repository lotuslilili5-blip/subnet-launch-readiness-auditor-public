"""Whether a repository has tests that check something, and whether its CI runs them.

Tests are read, never run. A test counts only with an assertion; a CI command counts by
the program it starts, so `uv run --frozen pytest`, `coverage run -m pytest` and a script
of the repository that calls pytest are the same, and `pip install pytest` is not one.
"""

from __future__ import annotations

import ast
import posixpath
import re
from collections.abc import Iterator
from pathlib import Path

from auditor.files import Repo, posix, vendored
from auditor.imports import call_name
from auditor.launchers import Reader, shell_commands, words_of
from auditor.model import PASS, WARN, Check, evidence, make_check, miss

Found = tuple[str, int, str]  # path, line, name

_TEST_FOLDER = re.compile(r"tests?|testing|e2e|__tests__|(?:unit|integration|e2e|functional)[-_]?tests?")


def is_test_path(rel: Path) -> bool:
    if any(_TEST_FOLDER.fullmatch(part.lower()) for part in rel.parts[:-1]):
        return True
    name = rel.name.lower()
    return (
        name.startswith("test_")
        or name in {"tests.py", "tests.rs"}
        or name.endswith(("_test.py", "_test.go"))
    )


# --- tests ------------------------------------------------------------------------------------------

_PUT_ASIDE = re.compile(r"broken|disabled|deprecated|legacy|old|archived?|skip(?:ped)?|wip")
_VALIDATION_CALL = re.compile(r"(?i)_*(?:assert\w*|expect\w*|validate\w*|verify\w*|check_\w+|raises|fail)")


def check_tests(repo: Repo) -> Check:
    real: list[Found] = []
    empty: list[Found] = []
    files = [rel for rel in repo.py_files() if is_test_path(rel) and not vendored(rel)]
    for rel in files:
        _python_tests(repo, rel, real, empty)
    for rel in repo.files:
        if (language := _LANGUAGES.get(rel.suffix.lower())) and not vendored(rel):
            _native_tests(repo, rel, *language, real, empty)
    if real:
        real = [found for found in real if _is_collected(Path(found[0]))] or real
        path, line, name = real[0]
        summary = f"Found {len(real)} test(s) with assertion/validation evidence."
        return make_check("tests", "Tests", "tests_ci", PASS, summary, [evidence(path, line, f"test {name}")])
    if not empty and not files:
        return miss("tests", "Tests", "tests_ci", "No test files found.")
    path, line, name = empty[0] if empty else (posix(files[0]), 1, "no test functions")
    summary = (
        "Test files exist but no test asserts or validates anything (print/pass-only tests do not count)."
    )
    return make_check("tests", "Tests", "tests_ci", WARN, summary, [evidence(path, line, name)])


def _is_collected(rel: Path) -> bool:
    """Whether a test program finds the file by itself, and it does not lie among tests put aside."""
    if any(_PUT_ASIDE.fullmatch(part.lower()) for part in rel.parts[:-1]):
        return False
    return rel.suffix.lower() != ".py" or bool(re.fullmatch(r"test.*|.*_tests?", rel.stem.lower()))


def _python_tests(repo: Repo, rel: Path, real: list[Found], empty: list[Found]) -> None:
    text = repo.text(rel)
    if text is None or "def test" not in text:
        return
    tree = repo.tree(rel)
    if tree is None:
        empty.append((posix(rel), (repo.syntax_error(rel) or (1, ""))[0], "test file does not parse"))
        return
    helpers: set[str] | None = None
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and (
            node.name.startswith("Test") or any(call_name(base) == "TestCase" for base in node.bases)
        ):
            group = [(f"{node.name}.", item) for item in node.body]
        else:
            group = [("", node)]
        for owner, item in group:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith("test_"):
                skipped = _is_skipped(node) or _is_skipped(item)
                checks = not skipped and _asserts(item.body, set())
                if not checks and not skipped:
                    helpers = _asserting_helpers(tree) if helpers is None else helpers
                    checks = bool(helpers) and _asserts(item.body, helpers)
                (real if checks else empty).append((posix(rel), item.lineno, f"{owner}{item.name}"))


def _is_skipped(node: ast.stmt) -> bool:
    """Whether the test never runs; ``skipif`` and ``skipUnless`` depend on the machine."""
    return any(call_name(one) == "skip" for one in getattr(node, "decorator_list", ()))


def _asserting_helpers(tree: ast.Module) -> set[str]:
    return {
        node.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and not node.name.startswith("test_")
        and _asserts(node.body, set())
    }


def _asserts(body: list[ast.stmt], helpers: set[str]) -> bool:
    """Whether a test can fail: an assertion, a call that validates, an expected exception.

    A call of a helper in the same file counts when the helper asserts. A body that only
    prints, passes or skips does not count.
    """

    def checks(node: ast.AST) -> bool:
        if isinstance(node, ast.Assert):
            return not isinstance(node.test, ast.Constant)
        if isinstance(node, ast.Call):
            name = call_name(node.func)
            return name in helpers or bool(_VALIDATION_CALL.fullmatch(name))
        return False

    if _is_empty(body):
        return False
    # Most tests show it at once; only the others are walked.
    at_once = (statement.value if isinstance(statement, ast.Expr) else statement for statement in body)
    return any(map(checks, at_once)) or any(checks(node) for part in body for node in ast.walk(part))


def _is_empty(body: list[ast.stmt]) -> bool:
    left = [
        node
        for node in body
        if not (
            isinstance(node, ast.Expr)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
    ]
    if len(left) != 1:
        return not left
    only = left[0]
    if isinstance(only, ast.Expr) and isinstance(only.value, ast.Call):
        return call_name(only.value.func) in {"skip", "xfail"}
    return isinstance(only, ast.Pass)


_SCRIPT_TEST = (
    re.compile(r"(?m)^[ \t]*(?:it|test)(?:\.\w+)?\(\s*['\"`]([^'\"`\n]{0,80})"),
    re.compile(r"\bexpect\s*[(.]|\bassert\b"),
    re.compile(r"(?i)[._](?:test|spec|cy)\.[cm]?[jt]sx?$"),
)
# Per language: a test with its name, what makes it check something, the files that hold tests (None: any).
_LANGUAGES: dict[str, tuple[re.Pattern[str], re.Pattern[str], re.Pattern[str] | None]] = {
    ".rs": (
        re.compile(
            r"(?m)^[ \t]*#\[(?:\w+::)*(?:test|rstest|test_case|wasm_bindgen_test)\b[^\n]*\](?:\s*#\[[^\n]*\])*\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)"
        ),
        re.compile(r"\b(?:debug_)?assert\w*!|\bpanic!|should_panic|\bprop_assert|\bassert_\w+\("),
        None,
    ),
    ".go": (
        re.compile(r"(?m)^func\s+(Test\w+)\s*\(\s*\w+\s+\*testing\.T\b"),
        re.compile(r"\bt\.(?:Error|Fatal|Fail)|\b(?:assert|require)\."),
        re.compile(r"_test\.go$"),
    ),
    ".sol": (
        re.compile(r"(?m)^[ \t]*function\s+(test\w+)\s*\("),
        re.compile(r"\bassert\w*\(|\brequire\(|\bexpect\w+\("),
        re.compile(r"\.t\.sol$"),
    ),
    **dict.fromkeys((".js", ".ts", ".jsx", ".tsx", ".mjs", ".cjs", ".mts", ".cts"), _SCRIPT_TEST),
}


def _native_tests(
    repo: Repo,
    rel: Path,
    test: re.Pattern[str],
    check: re.Pattern[str],
    place: re.Pattern[str] | None,
    real: list[Found],
    empty: list[Found],
) -> None:
    if place is not None and not (place.search(rel.name) or is_test_path(rel)):
        return
    text = repo.text(rel)
    if text is None:
        return
    found = list(test.finditer(text))
    for index, match in enumerate(found):
        end = found[index + 1].start() if index + 1 < len(found) else len(text)
        line = text.count("\n", 0, match.start() + len(match[0]) - len(match[0].lstrip())) + 1
        bucket = real if check.search(text, match.start(), end) else empty
        bucket.append((posix(rel), line, match[1]))


# --- CI -----------------------------------------------------------------------------------------------

_CI_FILES = {
    ".gitlab-ci.yml", ".gitlab-ci.yaml", "azure-pipelines.yml", ".travis.yml", "jenkinsfile", "tox.ini", ".drone.yml", ".woodpecker.yml",
    "bitbucket-pipelines.yml", "cloudbuild.yaml", "cloudbuild.yml", "appveyor.yml", ".appveyor.yml", ".cirrus.yml", "buildspec.yml",
}  # fmt: skip
_CI_FOLDERS = re.compile(
    r"\.(?:github|gitea|forgejo)/workflows/[^/]+\.ya?ml|\.circleci/config\.yml|\.woodpecker/[^/]+\.ya?ml"
    r"|\.buildkite/pipeline[^/]*\.ya?ml"
)
_OWN_ACTION = re.compile(r"\.github/actions/.+/action\.ya?ml")


def _is_ci_path(rel: Path) -> bool:
    return rel.name.lower() in _CI_FILES or bool(_CI_FOLDERS.fullmatch(rel.as_posix().lower()))


def check_ci(repo: Repo) -> Check:
    files = [rel for rel in repo.files if _is_ci_path(rel)]
    if not files:
        return miss("ci", "CI", "tests_ci", "No CI configuration found.")
    actions = [rel for rel in repo.files if _OWN_ACTION.fullmatch(rel.as_posix().lower())]
    commands = TestCommands(repo)
    best: tuple[int, Path, int] | None = None
    for rel in files + actions:
        for text, number in _shell_texts(repo.text(rel) or "", rel):
            for line, words in shell_commands(text, None, number):
                steps = commands.steps(words)
                if steps is not None and (best is None or steps < best[0]):
                    best = steps, rel, line
    if best is None:
        summary = "CI exists but a supported test command was not identified."
        shown = [evidence(posix(files[0]), 1, "CI file without an executed test command")]
        return make_check("ci", "CI", "tests_ci", WARN, summary, shown)
    _steps, rel, line = best
    summary = "CI declares a test command. Execution was not verified."
    return make_check(
        "ci", "CI", "tests_ci", PASS, summary, [evidence(posix(rel), line, "test command in CI")]
    )


_KEY = re.compile(r"\s*(?:-\s+)?(?:run|script|commands?|before_script|test_script)\s*:(?:\s+(.*))?$")
_STEP = re.compile(r"""\s*(?:-\s*)?(?:sh|bat|powershell)\s*\(?\s*(['"])(.+)\1\s*\)?\s*$""")
_BLOCK = re.compile(r"[|>][+-]?\d?[+-]?")
_EXPRESSION = re.compile(r"\$\{\{.*?\}\}")


def _shell_texts(text: str, rel: Path) -> Iterator[tuple[str, int]]:
    """(shell text, first line) of what a CI file runs.

    Only what stands under a key such as ``run:`` or ``script:``, after ``commands =`` in
    tox.ini and in Jenkins' ``sh '…'`` counts; comments and the names of steps do not.
    """
    text = _EXPRESSION.sub(lambda found: "python" if "python" in found[0] else "VALUE", text)
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        raw, number = _uncommented(lines[index]), index + 1
        index += 1
        if step := _STEP.fullmatch(raw):
            yield step[2], number
        elif rel.name.lower() == "tox.ini":
            if setting := re.match(r"\s*commands\s*=\s*(.*)$", raw):
                body, index = _deeper(lines, index, _indent(raw))
                yield "\n".join([setting[1], *body]), number
        elif key := _KEY.fullmatch(raw):
            value = (key[1] or "").strip()
            if value:
                shown, first, index = _value(lines, index, value, _indent(raw), number)
                yield shown, first
                continue
            while index < len(lines):
                item = re.match(r"\s*-\s+(.*)$", _uncommented(lines[index]))
                if item is None or _indent(lines[index]) < _indent(raw):
                    if lines[index].strip() and not lines[index].lstrip().startswith("#"):
                        break  # a mapping, whose own keys follow, or the end
                    index += 1
                elif re.match(r"[\w-]+\s*:(?:\s|$)", item[1]):
                    break
                else:
                    number, index = index + 1, index + 1
                    shown, first, index = _value(
                        lines, index, item[1].strip(), _indent(lines[number - 1]), number
                    )
                    yield shown, first


def _value(lines: list[str], index: int, value: str, indent: int, number: int) -> tuple[str, int, int]:
    """(text, its first line, index behind it) of a YAML value: a block, a list in brackets or plain text."""
    if _BLOCK.fullmatch(value):
        body, end = _deeper(lines, index, indent)
        return (" " if value[0] == ">" else "\n").join(body), index + 1, end
    if value.startswith("[") and value.endswith("]"):
        items = re.findall(r"""'([^']*)'|"([^"]*)"|([^,\[\]'"]+)""", value)
        return " ; ".join(next(filter(None, item), "") for item in items), number, index
    if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
        value = value[1:-1]
    return value, number, index


def _deeper(lines: list[str], index: int, indent: int) -> tuple[list[str], int]:
    body = []
    while index < len(lines) and (not lines[index].strip() or _indent(lines[index]) > indent):
        body.append(lines[index].strip())
        index += 1
    return body, index


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _uncommented(line: str) -> str:
    """The line without its comment. A # in quotes is rare; losing the rest can only weaken evidence."""
    return "" if line.lstrip().startswith("#") else re.split(r"\s+#", line, maxsplit=1)[0]


_TEST_TOOLS = {
    "pytest", "py.test", "unittest", "nose", "nose2", "nosetests", "tox", "nox", "vitest", "jest", "mocha", "ava", "gotestsum", "ctest",
    "phpunit", "rspec", "bats",
}  # fmt: skip
_TARGET_TOOLS = {
    "make",
    "just",
    "task",
    "npm",
    "pnpm",
    "yarn",
    "bun",
    "turbo",
    "nx",
    "hatch",
    "rye",
    "pixi",
    "pdm",
    "moon",
}
_VERB_TOOLS = {
    "cargo": {"test", "nextest", "llvm-cov", "tarpaulin"},
    **dict.fromkeys(
        ("go", "forge", "anchor", "hardhat", "truffle", "dotnet", "gradle", "gradlew", "mix", "deno", "swift", "playwright", "cypress"),
        {"test"},
    ),
    "mvn": {"test", "verify"},
}  # fmt: skip
_SAYS_TEST = {"test", "tests", "unittest", "unittests", "pytest", "e2e"}
_EXECUTES = {("pnpm", "exec"), ("pnpm", "dlx"), ("yarn", "exec"), ("npm", "exec")}
_PYTHON = re.compile(r"(?i)(?:python|pypy)[\d.]*|\$?\{?\w*python\w*\}?")
_ONLY_LISTS = {"--collect-only", "--co", "--version", "--help", "--no-run", "--list-tests", "--fixtures"}


class TestCommands:
    """How far a command is from a test program: 0 when it starts one, more through a script or target."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        self.reader = repo.once("reader", Reader)

    def steps(self, words: list[str], depth: int = 0) -> int | None:
        words = self.reader.bare(words)
        if not words or depth > 3 or _ONLY_LISTS & set(words):
            return None
        program, rest = posixpath.basename(words[0]), words[1:]
        plain = [word for word in rest if not word.startswith("-")]
        if program in _TEST_TOOLS:
            return 0
        if program in {"npx", "bunx", "uvx", "pipx"} or (program, *plain[:1]) in _EXECUTES:
            return 0 if any(posixpath.basename(word) in _TEST_TOOLS for word in plain[:3]) else None
        if program in {"coverage", "coverage3"}:
            return self.module(rest[rest.index("run") + 1 :], depth) if plain[:1] == ["run"] else None
        if _PYTHON.fullmatch(program):
            return self.module(rest, depth)
        if program in _VERB_TOOLS:
            verb = next((word for word in plain if not word.startswith("+")), "")
            return 0 if verb in _VERB_TOOLS[program] else None
        if program in {"docker", "podman", "docker-compose", "nerdctl", "kubectl"}:
            inside = [rest[index:] for index, word in enumerate(rest) if _is_runner(word)]
            found = (self.steps(command, depth + 1) for command in inside if {"run", "exec"} & set(plain))
            return next((steps for steps in found if steps is not None), None)
        if program in _TARGET_TOOLS:
            return self.target(program, plain, depth)
        if program in {"bash", "sh", "zsh", "dash"}:
            for index, word in enumerate(rest):
                if re.fullmatch(r"-[a-z]*c", word) and index + 1 < len(rest):
                    return self.text(rest[index + 1], depth)
            return self.script(plain[0], depth) if plain else None
        if "/" in words[0] or program.endswith((".sh", ".bash")):
            return self.script(words[0], depth)
        return None

    def module(self, words: list[str], depth: int) -> int | None:
        """What ``python …`` or ``coverage run …`` starts."""
        for index, word in enumerate(words):
            if re.fullmatch(r"-[A-Za-z]*m", word):
                return self.steps(words[index + 1 :], depth + 1)
            if not word.startswith("-"):
                named = _SAYS_TEST & words_of(posixpath.basename(word))
                return 1 if named or is_test_path(Path(word)) else None
        return None

    def target(self, program: str, plain: list[str], depth: int) -> int | None:
        if any(_SAYS_TEST & words_of(word) for word in plain):
            return None if plain[0] in {"install", "add", "i"} else 1
        if program not in {"make", "just"}:
            return None
        if "check" in plain:
            return 1
        for rel in self.repo.files:
            if rel.name.lower() in {"makefile", "gnumakefile", "justfile", ".justfile"}:
                recipes = _recipes(self.repo.text(rel) or "")
                for word in plain:
                    if self.text(recipes.get(word, ""), depth) is not None:
                        return 1
        return None

    def script(self, path: str, depth: int) -> int | None:
        name = posixpath.basename(path)
        if _SAYS_TEST & words_of(name.rpartition(".")[0] or name):
            return 1
        parts = Path(posixpath.normpath(path)).parts
        own = next((r for r in self.repo.files if r.name == name and r.parts[-len(parts) :] == parts), None)
        text = self.repo.text(own) if own is not None else None
        return None if text is None else self.text(text, depth)

    def text(self, text: str, depth: int) -> int | None:
        """Shell text. What stands in an indented block runs only on a condition and does not count."""
        rows = text.splitlines()
        for line, words in shell_commands(text) if depth < 3 else ():
            if rows[line - 1][:1] not in {" ", "\t"} and self.steps(words, depth + 1) is not None:
                return 1
        return None


def _is_runner(word: str) -> bool:
    name = posixpath.basename(word)
    known = _TEST_TOOLS | set(_VERB_TOOLS) | _TARGET_TOOLS | {"uv", "poetry", "coverage", "bash", "sh"}
    return name in known or name.endswith(".sh") or bool(re.fullmatch(r"(?:python|pypy)[\d.]*", name))


def _recipes(text: str) -> dict[str, str]:
    """The commands below each target of a makefile."""
    found: dict[str, list[str]] = {}
    current: list[str] = []
    for line in text.splitlines():
        if head := re.match(r"([\w./-]+(?:\s+[\w./-]+)*)\s*:(?!=)", line):
            current = []
            for name in head[1].split():
                found[name] = current
        elif line[:1] and line[0] in "\t ":
            current.append(re.sub(r"^[\s@+-]+", "", line))
    return {name: "\n".join(lines) for name, lines in found.items()}
