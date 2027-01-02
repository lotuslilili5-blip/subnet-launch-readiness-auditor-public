"""Build the web page: python3 web/build.py OUT [--packages DIR] [--template DIR]

OUT gets the files of this folder, this tool as it is in a zip, its own lists of what it does not read, the
result for the official subnet template, the names of the files in the subnets that it offers, and two packages from npm that are checked against the sums below:
Python for the browser (Pyodide) and the typeface. Every web server that hands out files can serve it.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
sys.path[:0] = [str(ROOT), str(WEB)]

import job  # noqa: E402

from auditor.files import SKIP_DIRS, SKIP_NAMES, SKIP_SUFFIXES  # noqa: E402
from auditor.migrate.deps import LOCK_TOOLS  # noqa: E402

PAGE = (
    "index.html",
    "sn50.json",
    "style.css",
    "app.js",
    "result.js",
    "source.js",
    "worker.js",
    "icon.svg",
    "preview.png",
    "bulletin.html",
    "bulletin.css",
    "bulletin.js",
    "validators.html",
    "validators.js",
    "rules.html",
    "rules.css",
    "rules.js",
    "newcomers.html",
    "newcomers.css",
    "newcomers.js",
    "why.html",
    "why.css",
    "why.js",
    "join.html",
    "join.css",
    "join.js",
    "dom.js",
)
OTHER = ("*.zh.html", "zh*.js", "zh*.css")  # the pages in Chinese, with what is only theirs
FILE = 10_000_000  # the largest file that the page downloads, in bytes
COUNT = 6_000  # the most files
OFFERED = ("data-universe", "bitmind-subnet")  # the subnets that index.html links to


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    integrity: str  # as npm publishes it
    files: dict[str, str]  # in the package: on the page

    @property
    def archive(self) -> str:
        return f"{self.name.split('/')[-1]}-{self.version}.tgz"


PACKAGES = (
    Package(
        "pyodide",
        "314.0.8",
        "sha512-74Wq1kXOC+CCEzAfxuRAO701nAcCMLjf8NrwvWpu8S41dVMXwXmLQ05dYB+F4e46AdnGo0oq7YHSVUpHsoarLQ==",
        {
            name: f"pyodide/{name}"
            for name in (
                "pyodide.mjs",
                "pyodide.asm.mjs",
                "pyodide.asm.wasm",
                "python_stdlib.zip",
                "pyodide-lock.json",
            )
        },
    ),
    Package(
        "@fontsource-variable/recursive",
        "5.3.1",
        "sha512-y9DBsexPQeQTUpIJ/mJf1Tap+mkylAipDpEDILrcFYhi3LHGSfS84MVxvByyfJbtkEbX+L7SI+fhycHcivaGag==",
        {"files/recursive-latin-mono-normal.woff2": "recursive.woff2", "LICENSE": "recursive-LICENSE.txt"},
    ),
)


def rules() -> dict:
    """What the tool does not look into, for the page, which has to know it before it downloads anything."""
    return {
        "folders": sorted(SKIP_DIRS),
        "endings": sorted(SKIP_SUFFIXES),
        "names": sorted(SKIP_NAMES),
        "locks": sorted(LOCK_TOOLS),
        "file": FILE,
        "all": job.ALL,
        "count": COUNT,
    }


def pack() -> bytes:
    """The tool and the page's job in a zip, the same bytes for the same files."""
    packed = io.BytesIO()
    tool = [
        path for path in (ROOT / "auditor").rglob("*") if path.is_file() and "__pycache__" not in path.parts
    ]
    with zipfile.ZipFile(packed, "w", zipfile.ZIP_DEFLATED) as archive:
        for path in [*sorted(tool), WEB / "job.py"]:
            name = path.name if path.parent == WEB else path.relative_to(ROOT).as_posix()
            archive.writestr(zipfile.ZipInfo(name), path.read_bytes(), zipfile.ZIP_DEFLATED)
    return packed.getvalue()


def page(out: Path, commit: str) -> None:
    """The page's own files; ``commit`` is this repository's."""
    proof = json.loads((ROOT / "demo-reports" / "chain-proof.json").read_text(encoding="utf-8"))
    facts = {
        "commit": commit,
        "comparisons": f"{proof['total']:,}",
        "different": str(proof["counts"]["different"]),
        "known": str(proof["counts"]["known difference"]),
        "v10": proof["sdks"]["v10"]["bittensor"],
        "v11": proof["sdks"]["v11"]["bittensor"],
        **{name: f"{one['repo']}/tree/{one['commit']}" for name, one in subnets().items()},
    }
    out.mkdir(parents=True, exist_ok=True)
    for name in (*PAGE, *(path.name for other in OTHER for path in sorted(WEB.glob(other)))):
        shutil.copyfile(WEB / name, out / name)
    text = (WEB / "index.html").read_text(encoding="utf-8")
    text = re.sub(r"\{\{([\w.-]+)\}\}", lambda mark: facts[mark[1]], text)
    (out / "index.html").write_text(text, encoding="utf-8")
    (out / "tool.zip").write_bytes(pack())
    known = {subnets()[name]["commit"]: owner_and_name(subnets()[name]) for name in OFFERED}
    (out / "tool.json").write_text(json.dumps({**rules(), "known": known}), encoding="utf-8")


def subnets() -> dict[str, dict]:
    """The real subnets that this repository measures itself on, with the commit of each."""
    known = json.loads((ROOT / "examples" / "real-subnets" / "subnets.json").read_text(encoding="utf-8"))
    return {one["name"]: one for one in known}


def owner_and_name(subnet: dict) -> str:
    return subnet["repo"].removeprefix("https://github.com/")


def keep(out: Path, name: str, folder: Path) -> None:
    """The list of a repository's files at its commit, so that the page need not ask GitHub's API for it."""
    tree = []
    for line in git(folder, "ls-tree", "-r", "-l", "-z", "HEAD").split("\0"):
        if line:
            about, path = line.split("\t", 1)
            mode, kind, _, size = about.split()
            tree.append({"path": path, "mode": mode, "type": kind, "size": 0 if size == "-" else int(size)})
    sha = git(folder, "rev-parse", "HEAD")
    kept = {
        "name": name,
        "sha": sha,
        "time": 1000 * int(git(folder, "log", "-1", "--format=%ct")),
        "tree": tree,
    }
    (out / "known").mkdir(exist_ok=True)
    text = json.dumps(kept, ensure_ascii=False, separators=(",", ":"))
    (out / "known" / f"{sha}.json").write_text(text, encoding="utf-8")


def example(out: Path, folder: Path) -> None:
    """The result for the official template, made by the code that runs in the page; the patch by itself."""
    template = subnets()["bittensor-subnet-template"]
    shown = job.check(folder)
    (out / "example.patch").write_text(shown.pop("patch"), encoding="utf-8", newline="")
    where = {
        "name": owner_and_name(template),
        "sha": template["commit"],
        "time": 1000 * int(git(folder, "log", "-1", "--format=%ct")),
        "lines": f"{template['repo']}/blob/{template['commit']}/",
        "large": [],
    }
    text = json.dumps({"result": shown, "source": where}, ensure_ascii=False, separators=(",", ":"))
    (out / "example.json").write_text(text, encoding="utf-8")


def clone(name: str, folder: Path) -> Path:
    """A subnet at the commit that this repository measures."""
    subnet = subnets()[name]
    folder.mkdir()
    git(folder, "init", "-q")
    git(folder, "fetch", "-q", "--depth", "1", subnet["repo"], subnet["commit"])
    git(folder, "checkout", "-q", "FETCH_HEAD")
    return folder


def git(folder: Path, *command: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *command], check=True, stdout=subprocess.PIPE)
    return done.stdout.decode("utf-8").strip()


def fetch(package: Package, folder: Path) -> bytes:
    """The package from ``folder``, where it is kept for the next time, or from npm."""
    kept = folder / package.archive
    if not kept.is_file():
        address = f"https://registry.npmjs.org/{package.name}/-/{package.archive}"
        with urllib.request.urlopen(address, timeout=60) as answer:
            folder.mkdir(parents=True, exist_ok=True)
            kept.write_bytes(answer.read())
    return kept.read_bytes()


def unpack(data: bytes, package: Package, out: Path) -> None:
    """Put the package's files on the page, if it is the one whose sum stands above."""
    found = "sha512-" + base64.b64encode(hashlib.sha512(data).digest()).decode()
    if found != package.integrity:
        raise SystemExit(f"{package.name} {package.version} is not what npm published: {found}")
    with tarfile.open(fileobj=io.BytesIO(data)) as archive:
        names = set(archive.getnames())
        for name, place in package.files.items():
            if f"package/{name}" not in names:
                raise SystemExit(f"{package.name} {package.version} has no {name}")
            target = out / place
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.extractfile(f"package/{name}").read())


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("out", type=Path, help="folder for the page")
    parser.add_argument("--packages", type=Path, help="folder that keeps the npm packages for the next build")
    parser.add_argument(
        "--template", type=Path, help="checkout of the official template; without it git gets one"
    )
    given = parser.parse_args(arguments)
    commit = git(ROOT, "rev-parse", "HEAD")
    page(given.out, commit)
    with tempfile.TemporaryDirectory() as tmp:
        for package in PACKAGES:
            unpack(fetch(package, given.packages or Path(tmp)), package, given.out)
        if given.template is None:
            given.template = clone("bittensor-subnet-template", Path(tmp, "bittensor-subnet-template"))
        example(given.out, given.template)
        for name in OFFERED:
            keep(given.out, owner_and_name(subnets()[name]), clone(name, Path(tmp, name)))
    size = sum(path.stat().st_size for path in given.out.rglob("*") if path.is_file())
    print(f"{given.out}: the page of commit {commit[:7]}, {size / 1e6:.1f} MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
