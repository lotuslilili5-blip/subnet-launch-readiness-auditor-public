"""Would the checks notice if the adapter were wrong? Plant mistakes in it, one at a time, and see.

    python3 examples/planted-mistakes/run.py --count 200 --part 1/20 --out part-1.json
    python3 examples/planted-mistakes/run.py --merge part-*.json --report demo-reports

A mistake is one small change at a random place of the two adapter files: `<` for `<=`, `and` for
`or`, a number one too high, a result that gets lost. Each goes into a fresh copy of this folder,
and the checks that are published here run on it, the quick ones first, until one of them notices:

    questions   `migrate prove --no-chain --all`: amounts, keys, wallets, logging, helpers
    messages    a miner and a validator on either SDK (examples/chain-proof/interop.py)
    chain       the whole chain proof on a fresh local chain (examples/chain-proof/run.py --docker)

Each part begins with a copy that has no mistake in it, and there all the checks have to pass.
Otherwise a check that fails by chance would look like one that notices something.

It needs what the chain proof needs: Linux, Docker, Python 3.11 or newer.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from auditor.migrate import adapter, prove  # noqa: E402

FOLDER = Path("auditor/migrate/adapter")
SCHEMA = "slra-planted-mistakes/1"
SEED = 20270103
MEMORY = 6 * 2**30  # for each program: a mistake can make a loop that fills a list for ever
NEEDED = ("auditor", "examples/chain-proof", "examples/v10-subnet")
OPPOSITE = {
    ast.Eq: "!=",
    ast.NotEq: "==",
    ast.Lt: "<=",
    ast.LtE: "<",
    ast.Gt: ">=",
    ast.GtE: ">",
    ast.Is: "is not",
    ast.IsNot: "is",
    ast.In: "not in",
    ast.NotIn: "in",
}
ARITHMETIC = {ast.Add: "-", ast.Sub: "+", ast.Mult: "/", ast.Div: "*"}
QUESTIONS, MESSAGES, CHAIN = CHECKS = ("questions", "messages", "chain")
MISSED = ""


@dataclass(frozen=True)
class Mistake:
    file: str
    where: str  # the function or method
    line: int
    column: int
    end_line: int
    end_column: int
    kind: str
    old: str
    new: str


# ---- Planting


def change(node: ast.AST, text) -> tuple[ast.AST, str, str] | None:
    """What to replace, by what, and what kind of mistake that is; None where none of them fits."""
    match node:
        case ast.Compare(left=left, ops=[one], comparators=[right]) if type(one) in OPPOSITE:
            return node, f"({text(left)} {OPPOSITE[type(one)]} {text(right)})", "a comparison"
        case ast.BoolOp(op=op, values=[left, right]):
            word = "or" if isinstance(op, ast.And) else "and"
            return node, f"({text(left)} {word} {text(right)})", "and / or"
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return node, f"bool({text(operand)})", "a lost not"
        case ast.BinOp(left=left, op=op, right=right) if type(op) in ARITHMETIC:
            if isinstance(left, ast.Constant):  # a text put together
                return None
            return node, f"({text(left)} {ARITHMETIC[type(op)]} {text(right)})", "arithmetic"
        case ast.Constant(value=bool(value)):
            return node, str(not value), "true / false"
        case ast.Constant(value=int(value)) if value < 2**40:
            return node, str(value + 1), "a number one too high"
        case ast.Return(value=value) if value is not None and not (
            isinstance(value, ast.Constant) and value.value is None
        ):
            return value, "None", "a lost result"
    return None


def places(file: str, source: str) -> Iterator[Mistake]:
    """Every mistake that can be planted into the functions of this file, in order."""
    lines = source.encode().split(b"\n")

    def text(node: ast.AST) -> str:  # ast.get_source_segment splits the whole file each time
        taken = lines[node.lineno - 1 : node.end_lineno]
        taken[-1] = taken[-1][: node.end_col_offset]
        taken[0] = taken[0][node.col_offset :]
        return b"\n".join(taken).decode()

    functions = (ast.FunctionDef, ast.AsyncFunctionDef)
    for top in ast.parse(source).body:
        found = [(top.name, top)] if isinstance(top, functions) else []
        if isinstance(top, ast.ClassDef):
            found = [(f"{top.name}.{one.name}", one) for one in top.body if isinstance(one, functions)]
        for name, function in found:
            for node in ast.walk(function):
                if (one := change(node, text)) is None:
                    continue
                at, new, kind = one
                place = (at.lineno, at.col_offset, at.end_lineno, at.end_col_offset)
                yield Mistake(file, name, *place, kind, text(at), new)


def plant(source: str, one: Mistake) -> str:
    """The source with this mistake in it. Columns count bytes, as in Python's own syntax tree."""
    lines = source.encode().split(b"\n")
    before = b"\n".join([*lines[: one.line - 1], lines[one.line - 1][: one.column]])
    after = b"\n".join([lines[one.end_line - 1][one.end_column :], *lines[one.end_line :]])
    return (before + one.new.encode() + after).decode()


def valid(source: str, one: Mistake) -> bool:
    try:
        compile(plant(source, one), one.file, "exec", dont_inherit=True)
    except (SyntaxError, ValueError):
        return False
    return True


def draw(count: int, seed: int = SEED) -> tuple[list[Mistake], int]:
    """These mistakes, by chance but always the same ones, and out of how many."""
    sources = {file: (ROOT / FOLDER / file).read_text(encoding="utf-8") for file in adapter.FILES}
    everything = [one for file, source in sources.items() for one in places(file, source)]
    order = random.Random(seed).sample(everything, len(everything))
    chosen = []
    for one in order:
        if len(chosen) == count:
            break
        if valid(sources[one.file], one):
            chosen.append(one)
    return chosen, len(everything)


# ---- The checks


def limit_memory() -> None:
    import resource  # not on Windows

    resource.setrlimit(resource.RLIMIT_AS, (MEMORY, MEMORY))


def run(command: list[object], cwd: Path, seconds: float) -> tuple[int | None, str]:
    """Exit code and output; None where it did not come to an end."""
    child = subprocess.Popen(
        [str(word) for word in command],
        cwd=cwd,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
        start_new_session=True,
        preexec_fn=limit_memory if sys.platform == "linux" else None,
    )
    try:
        output, _ = child.communicate(timeout=seconds)
        return child.returncode, output
    except subprocess.TimeoutExpired:
        if os.name == "posix":
            os.killpg(child.pid, signal.SIGKILL)
        else:
            child.kill()
        output, _ = child.communicate()
        return None, output


def last_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1][:200] if lines else ""


def notice(check: str, copy: Path, pythons: dict[str, str], show: bool = False) -> str:
    """What this check says about the copy; empty where it finds nothing. `show` prints all it says then."""
    sides = ["--v10-python", pythons["v10"], "--v11-python", pythons["v11"]]
    if check == QUESTIONS:
        command = ["-m", "auditor", "migrate", "prove", "--no-chain", "--all", *sides]
        code, output = run([sys.executable, *command], copy, 300)
    elif check == MESSAGES:
        code, output = run([sys.executable, "examples/chain-proof/interop.py", *sides], copy, 150)
    else:
        report = copy / "report"
        command = ["examples/chain-proof/run.py", "--docker", "--stop-early", "--no-random-numbers"]
        code, output = run([sys.executable, *command, "--report", report, *sides], copy, 1500)
        subprocess.run(["docker", "rm", "--force", "slra-chain-proof"], capture_output=True)
        if code == 1 and (report / "chain-proof.json").exists():
            return of_report(json.loads((report / "chain-proof.json").read_text(encoding="utf-8")))
    if code == 0:
        return MISSED
    if show:
        print(output[-20000:], file=sys.stderr)
    if code is None:
        return "comes to no end"
    found = [line.strip() for line in output.splitlines() if "different" in line.lower()]
    return (found or [last_line(output) or f"exit code {code}"])[0][:200]


def of_report(report: dict) -> str:
    rows = [(group["part"], row) for group in report["groups"] for row in group["other"]]
    for status in ("different", "not compared"):
        found = [(part, row["name"]) for part, row in rows if row["status"] == status]
        if found:
            part, name = found[0]
            return f"{part}, {len(found)} {status}, first: {name}"[:200]
    return "exit code 1"


def examine(one: Mistake | None, pythons: dict[str, str], checks: tuple[str, ...]) -> dict:
    """Which check notices this mistake, and how. Without a mistake: what any check says at all."""
    row = {**(asdict(one) if one else {}), "noticed_by": MISSED, "how": ""}
    started = time.time()
    with tempfile.TemporaryDirectory(prefix="slra-mistake-") as folder:
        copy = Path(folder)
        for part in NEEDED:
            shutil.copytree(ROOT / part, copy / part, ignore=shutil.ignore_patterns("__pycache__"))
        if one:
            file = copy / FOLDER / one.file
            file.write_text(plant(file.read_text(encoding="utf-8"), one), encoding="utf-8")
        for check in checks:
            if how := notice(check, copy, pythons, show=one is None):
                row |= {"noticed_by": check, "how": how.replace(folder, "")}
                break
    return row | {"seconds": round(time.time() - started)}


# ---- The report


def merge(parts: list[dict], notes: dict[str, str], earlier: dict | None = None) -> dict:
    """One report. A part that is missing or that failed without a mistake in it stops everything."""
    counts = {part["count"] for part in parts}
    if len({(part["seed"], part["count"], json.dumps(part["adapter"])) for part in parts}) != 1:
        raise SystemExit("these parts are not from one run")
    rows = sorted((row for part in parts for row in part["mistakes"]), key=lambda row: row["number"])
    if [row["number"] for row in rows] != list(range(1, counts.pop() + 1)):
        raise SystemExit("a part is missing")
    if bad := [part["unchanged"]["how"] for part in parts if part["unchanged"]["noticed_by"]]:
        raise SystemExit(f"a check failed without a mistake: {bad[0]}")
    for row in rows:
        if not row["noticed_by"]:
            row["why"] = notes.get(key(row), "")
    first = parts[0]
    return {
        "schema": SCHEMA,
        **{name: first[name] for name in ("seed", "count", "places", "sdks", "adapter", "checks")},
        "unchanged_runs": len(parts),
        "noticed": {check: sum(row["noticed_by"] == check for row in rows) for check in first["checks"]},
        "missed": sum(not row["noticed_by"] for row in rows),
        **({"earlier": {name: earlier[name] for name in ("seed", "count", "missed")}} if earlier else {}),
        "mistakes": rows,
    }


def key(row: dict) -> str:
    return f"{row['file']}:{row['where']}: {row['old']} -> {row['new']}"


def code(text: str) -> str:
    text = " ".join(text.split())
    return f"`{text[:90] + ' ...' if len(text) > 94 else text}`".replace("|", "\\|")


def to_markdown(report: dict) -> str:
    count, missed = report["count"], report["missed"]
    seen = count - missed
    lines = [
        "# Planted mistakes: would the checks notice a wrong adapter?",
        "",
        f"**{seen} of {count} noticed ({seen / count:.0%}).** One small mistake at a time was planted at a random "
        f"place of the adapter, out of {report['places']:,} places, and the published checks ran on it until one "
        "of them noticed.",
        "",
        "| Check | Noticed first by it |",
        "|---|---:|",
        *(f"| {TITLES[check]} | {found} |" for check, found in report["noticed"].items()),
        f"| nobody noticed | {missed} |",
        "",
        f"Before that, all checks ran on {report['unchanged_runs']} copies without a mistake, and none of them "
        "raised a false alarm.",
        "",
        "| Kind of mistake | Planted | Noticed |",
        "|---|---:|---:|",
    ]
    kinds = Counter(row["kind"] for row in report["mistakes"])
    good = Counter(row["kind"] for row in report["mistakes"] if row["noticed_by"])
    lines += [f"| {kind} | {number} | {good[kind]} |" for kind, number in kinds.most_common()]
    if missed:
        rows = [row for row in report["mistakes"] if not row["noticed_by"]]
        lines += ["", f"## Not noticed ({missed})", ""]
        if any(row["why"] for row in rows):
            lines += [
                "Each of these was read by hand. Some change nothing that a caller can see; the others are real "
                "blind spots.",
                "",
                "| Where | Was | Planted | Why nobody noticed |",
                "|---|---|---|---|",
            ]
        else:
            lines += ["| Where | Was | Planted |", "|---|---|---|"]
        lines += [
            f"| `{row['where']}` | {code(row['old'])} | {code(row['new'])} |"
            + (f" {row['why']} |" if row["why"] else "")
            for row in rows
        ]
    if first := report.get("earlier"):
        seen = first["count"] - first["missed"]
        lines += [
            "",
            "## The run before this one",
            "",
            f"With the questions we had then, {seen} of {first['count']} ({seen / first['count']:.0%}) were "
            f"noticed: [all of them](planted-mistakes-first.md), seed {first['seed']}. We read the others, added "
            "questions of the same kinds, and drew new mistakes for this run, which nobody had seen when the "
            "questions were written. The new questions also found two real mistakes in the adapter, now fixed "
            "([changelog](../CHANGELOG.md)).",
        ]
    lines += [
        "",
        "It says how good the checks are at noticing small mistakes in the adapter. It does not say how many "
        "mistakes are in it, and nothing about a subnet's own code. "
        "[`examples/planted-mistakes/run.py`](../examples/planted-mistakes/run.py) does it again; every mistake is in "
        "[`planted-mistakes.json`](planted-mistakes.json).",
        "",
        "## What ran",
        "",
        f"- bittensor {report['sdks']['v10']} against the adapter on bittensor {report['sdks']['v11']}, seed "
        f"{report['seed']}",
        *(f"- `{name}`: SHA-256 `{digest}`" for name, digest in report["adapter"].items()),
    ]
    return "\n".join(lines) + "\n"


TITLES = {
    QUESTIONS: "questions without a chain (`migrate prove --no-chain --all`, seconds)",
    MESSAGES: "messages between miners and validators (`interop.py`, seconds)",
    CHAIN: "the local chain (`chain-proof/run.py`, minutes)",
}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--count", type=int, default=200, help="how many mistakes in all (default 200)")
    parser.add_argument("--seed", type=int, default=SEED)
    parser.add_argument("--part", default="1/1", help="which share of them to do here, such as 3/20")
    parser.add_argument("--no-chain", action="store_true", help="only the checks that need no chain")
    parser.add_argument("--v10-python", help="a Python with bittensor 10.5.0")
    parser.add_argument("--v11-python", help="a Python with bittensor 11.3 and the adapter's needs")
    parser.add_argument("--out", type=Path, help="write this share here as JSON")
    parser.add_argument(
        "--merge", type=Path, nargs="+", metavar="FILE", help="make the report from all shares"
    )
    parser.add_argument("--earlier", type=Path, metavar="FILE", help="the report of the run before")
    parser.add_argument("--report", type=Path, default=Path("."), help="folder for the report")
    args = parser.parse_args()
    if args.merge:
        notes = json.loads(Path(__file__).with_name("notes.json").read_text(encoding="utf-8"))
        earlier = json.loads(args.earlier.read_text(encoding="utf-8")) if args.earlier else None
        report = merge([json.loads(path.read_text(encoding="utf-8")) for path in args.merge], notes, earlier)
        text = json.dumps(report, indent=1, ensure_ascii=False) + "\n"
        (args.report / "planted-mistakes.json").write_text(text, encoding="utf-8")
        (args.report / "planted-mistakes.md").write_text(to_markdown(report), encoding="utf-8")
        print(to_markdown(report))
        return 0
    share, shares = map(int, args.part.split("/"))
    checks = CHECKS[:2] if args.no_chain else CHECKS
    v10, v11 = prove.sides(args.v10_python, args.v11_python, None, own_calls=True)
    pythons = {"v10": str(v10.interpreter), "v11": str(v11.interpreter)}
    chosen, out_of = draw(args.count, args.seed)

    def say(what: str, row: dict) -> None:
        found = f"{row['noticed_by']}: {row['how']}" if row["noticed_by"] else "NOBODY NOTICES"
        print(f"[{row['seconds']:4} s] {what}: {found}", file=sys.stderr, flush=True)

    result = {
        "seed": args.seed,
        "count": args.count,
        "places": out_of,
        "sdks": {"v10": v10.sdk, "v11": v11.sdk},
        "adapter": {name: adapter.sha256(name) for name in adapter.FILES},
        "checks": list(checks),
        "unchanged": examine(None, pythons, checks),
        "mistakes": [],
    }
    say("no mistake", result["unchanged"])
    if result["unchanged"]["noticed_by"]:
        chosen = []  # every mistake would seem to be noticed
    for number, one in enumerate(chosen, 1):
        if number % shares != share % shares:
            continue
        row = examine(one, pythons, checks)
        say(f"{number}. {one.where}, line {one.line}, {one.kind}", row)
        result["mistakes"].append({"number": number, **row})
    text = json.dumps(result, indent=1, ensure_ascii=False) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 1 if result["unchanged"]["noticed_by"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
