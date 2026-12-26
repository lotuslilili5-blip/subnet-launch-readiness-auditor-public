"""Where a repository says how its programs are started. Read as text; nothing is run.

Maintainers write the start of a miner or a validator into shell scripts, pm2
files, compose files, Dockerfiles, systemd units, supervisor files, Procfiles,
Makefiles, justfiles and Taskfiles. ``find_starts`` lists those starts: the file
and line, the Python file behind the command where it can be told, and the role
it is for.

The role comes from the clearest place that names one: the program (its file,
then its folders), then its arguments (``cli validate``), then the name it runs
under (a pm2 app, a service, a unit), then the launch file. A start is a pointer
for ``auditor.entrypoint``, which looks at the code behind it; on its own it
proves nothing. Commands can hold secrets, so callers never print them.
"""

from __future__ import annotations

import posixpath
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, replace
from pathlib import Path

from auditor.files import Repo, entry_excluded

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover - Python 3.11+ has tomllib
    tomllib = None  # type: ignore[assignment]

ROLES = ("miner", "validator")
_ROLE_WORDS = {"miner": {"miner", "miners"}, "validator": {"validator", "validators", "vali", "valis"}}
_ROLE_VERBS = {"miner": {"mine"}, "validator": {"validate"}}
# A stand-in is never the program itself.
STAND_INS = {"mock", "mocks", "fake", "fakes", "stub", "stubs", "dummy", "test", "tests", "testing"}
# Neither is a program that prepares, checks or removes something for it.
HELPERS = {
    "setup", "install", "uninstall", "preflight", "restore", "stop", "build", "check", "checks", "verify", "update", "upgrade", "register",
    "status", "logs", "clean", "cleanup", "config", "configure", "revert", "backup", "monitor", "smoke", "lint", "format", "generate",
    "create", "bootstrap", "dashboard", "stats", "health", "healthcheck", "doctor", "migrate", "reset", "debug", "bench", "benchmark",
    "download", "prepare", "down", "kill", "delete", "remove", "updater", "autoupdate", "autoupdater", "autoupdates", "grafana", "prometheus", "watchdog", "require", "deploy", "publish", "release",
}  # fmt: skip
# In a command's name "deploy-miner" says how miners take part, "check-miner" does not.
NOT_THE_ROLE = (HELPERS | STAND_INS) - {"deploy", "publish", "release"}
_SKIP_DIRS = {"e2e", "example", "examples", "fixture", "fixtures", "testdata", "vendor", "third_party"}
_MAX_CHARS = 400_000
_MAX_DEPTH = 4


@dataclass(frozen=True)
class Start:
    """One command that starts a program."""

    path: Path
    line: int
    kind: str  # "shell script", "pm2 file", ...
    program: str  # the program's name, without its folder and arguments
    target: Path | None = None  # the Python file behind it
    func: str | None = None
    args: tuple[str, ...] = ()
    name: str = ""  # what it runs as: a pm2 app, a service, a unit, a make target
    missing: str = ""  # a Python file, module or script of this repository that is not there
    script: Path | None = None  # a shell script of this repository that it runs
    role: str | None = None
    by: str = ""  # what names the role: "program", "argument", "name" or "launch file"

    @property
    def helper(self) -> bool:
        """A stand-in, or a program that only prepares or checks something."""
        own = self.target.stem if self.target is not None else (self.missing or self.program)
        own = own.replace(".config.", ".")  # miner.config.js is a list of programs for pm2
        if self.kind == "document" or (self.by == "program" and self.target is not None):
            shown = own
        elif self.by == "name":
            shown = f"{own} {self.name}"
        else:  # every pm2 file is called ecosystem.config.js
            shown = f"{own} {self.name} {self.path.name.replace('.config.', '.')}"
        return bool((HELPERS | STAND_INS) & words_of(shown))


def words_of(text: str) -> set[str]:
    """The words in a name: ``run_demoMiner-2.py`` -> run, demo, miner, py."""
    return {word.lower() for word in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", text)}


def role_in(text: str, *, verbs: bool = False) -> str | None:
    """The one role a name speaks of; None for neither or both."""
    words = words_of(text)
    found = [role for role in ROLES if words & (_ROLE_WORDS[role] | (_ROLE_VERBS[role] if verbs else set()))]
    return found[0] if len(found) == 1 else None


def stand_in(rel: Path) -> bool:
    """Whether the file is a stand-in by its own name (``mock_miner.py``) or its folder's (``mocks/``)."""
    folders = (words_of(part) for part in rel.parts[:-1])
    return bool(STAND_INS & words_of(rel.stem)) or any(words and words <= STAND_INS for words in folders)


def role_of_path(rel: Path) -> str | None:
    """The role in a file's name, else in the nearest folder that names one."""
    for part in reversed(rel.parts):  # with its ending: Dockerfile.validator
        if role := role_in(part):
            return role
    return None


def find_starts(repo: Repo) -> tuple[Start, ...]:
    """Every start in the repository's launch files, in the order of the files."""
    reader = Reader(repo)
    found: list[Start] = []
    for rel in repo.files:
        if entry_excluded(rel) or _SKIP_DIRS & {part.lower() for part in rel.parts[:-1]}:
            continue
        kind = _launch_kind(rel)
        text = repo.text(rel) if kind else None
        if text is None or len(text) > _MAX_CHARS:
            continue
        found.extend(_READERS[kind](reader, rel, text))
    for rel, line, name in reader.images:
        text = repo.text(rel)
        if text is not None and len(text) <= _MAX_CHARS:
            found.extend(replace_name(start, name) for start in _dockerfile(reader, rel, text))
    unique: dict[tuple, Start] = {}
    for start in handed_on(found):
        key = (start.path, start.line, start.role, start.target, start.func, start.missing, start.program)
        unique.setdefault(key, start)
    return tuple(sorted(unique.values(), key=lambda item: (item.path.as_posix(), item.line)))


def handed_on(starts: list[Start]) -> list[Start]:
    """The starts, with the role of whoever runs a script given to what the script starts."""
    inside: dict[Path, list[int]] = {}
    for index, start in enumerate(starts):
        inside.setdefault(start.path, []).append(index)
    starts = list(starts)
    pending = [start for start in starts if start.script is not None and start.role]
    while pending:
        outer = pending.pop()
        for index in inside.get(outer.script, ()):
            if starts[index].role is None:
                starts[index] = replace(starts[index], role=outer.role, by=outer.by, name=outer.name)
                if starts[index].script is not None:
                    pending.append(starts[index])
    # A script of this repository says itself what it starts.
    return [start for start in starts if start.script not in inside]


# --- which file is what ---------------------------------------------------------------------------


def _launch_kind(rel: Path) -> str | None:
    name = rel.name.lower()
    suffix = rel.suffix.lower()
    if suffix in {".sh", ".bash", ".zsh"}:
        return "shell script"
    if re.fullmatch(
        r"(?:ecosystem|pm2|process)[\w.-]*\.(?:c?js|mjs|json|ya?ml)|[\w.-]+\.config\.(?:c?js|mjs|json)", name
    ):
        return "pm2 file"
    if re.fullmatch(r"(?:docker-)?compose[\w.-]*\.ya?ml|[\w.-]+[.-]compose\.ya?ml", name):
        return "compose file"
    if re.fullmatch(r"(?:dockerfile|containerfile)[\w.-]*|[\w.-]+\.(?:dockerfile|containerfile)", name):
        return "Dockerfile"
    if suffix == ".service":
        return "systemd unit"
    if re.fullmatch(r"supervisord?[\w.-]*\.(?:conf|ini)", name):
        return "supervisor file"
    if name in {"procfile", "makefile", "gnumakefile", "justfile"}:
        return "Procfile" if name == "procfile" else "Makefile"
    if re.fullmatch(r"taskfile\.ya?ml", name):
        return "Taskfile"
    return None


# --- commands ---------------------------------------------------------------------------------------

_SHELL = re.compile(r"""(?xs)
      (?P<join>\\\r?\n)
    | (?P<comment>(?<![^\s;&|()])\#[^\n]*)
    | "(?P<double>(?:[^"\\]|\\.)*)"
    | '(?P<single>[^']*)'
    | <<-?[ \t]*["']?(?P<heredoc>\w+)["']?
    | (?P<redirect>\d*>{1,2}(?:&\d?)?|&>{1,2}|<)
    | (?P<newline>\r?\n)
    | (?P<operator>[;&|()]+)
    | (?P<space>[ \t]+)
    | (?P<plain>(?:\\.|\$\{[^}\n]*\}|\$\([^()\n]*\)|[^\s;&|()<>"'\\])+)
    | (?P<other>.)
    """)
_ASSIGNMENT = re.compile(r"([A-Za-z_]\w*)(\+?)=(.*)", re.S)
_FUNCTION = re.compile(r"(?m)^\s*(?:function\s+)?([\w-]+)\s*\(\)")
_VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)(?:\[[@*]\])?(?::?-([^}]*))?\}|\((\w+)\))")
_ALL_ITEMS = re.compile(r"\$\{\w+\[[@*]\]\}")
_OUTPUT = re.compile(r"\$\((?!\w+\))[^()\n]*\)|`[^`\n]*`")  # what another command prints
_NOTHING_KNOWN = re.compile(r"(?:\$(?:[\w@*#?!$-]|\{\w+\})\w*)+")
_MAX_VALUE = 4_000


def shell_commands(
    text: str, values: dict[str, str] | None = None, line: int = 1
) -> Iterator[tuple[int, list[str]]]:
    """(line, words) of each simple command. Known variables are filled in, everything else stays as written."""
    known = values if values is not None else {}
    words: list[str] = []
    word: str | None = None
    quoted = False
    began = line
    drop_next = False
    waiting: list[str] = []
    array = ""  # the variable whose list of words is being read: NAME=(...)
    pattern = False  # between "case ... in" or ";;" and ")": what is matched, no command

    def fill(value: str) -> str:
        for _round in range(4):  # $(cd "$(dirname "$0")" && pwd)
            value, count = _OUTPUT.subn(lambda m: "$python" if "python" in m[0] else "$_", value)
            if not count:
                break
        return _VARIABLE.sub(
            lambda m: known.get(m[1] or m[2] or m[4] or "", m[3] if m[3] is not None else m[0]), value
        )

    def keep(name: str, added: str, value: str) -> None:
        value = known.get(name, "") + value if added else value
        if len(value) <= _MAX_VALUE and not _NOTHING_KNOWN.fullmatch(value):
            known[name] = value

    def close() -> None:
        nonlocal word, quoted, drop_next
        if word is None:
            return
        value = fill(word)
        if drop_next:
            drop_next = False
        elif value != word and " " in value and (not quoted or _ALL_ITEMS.fullmatch(word)):
            words.extend(value.split())
        else:
            words.append(value)
        word, quoted = None, False

    def finish() -> list[str]:
        nonlocal words, drop_next
        close()
        drop_next = False
        done, words = words, []
        for value in done[1:] if done[:1] in (["export"], ["readonly"], ["local"], ["declare"]) else done:
            found = _ASSIGNMENT.fullmatch(value)
            if not found:
                break
            keep(found[1], found[2], found[3])
        return done

    position = 0
    while position < len(text):
        match = _SHELL.match(text, position)
        kind, piece = match.lastgroup, match[0]
        position = match.end()
        if kind in {"double", "single", "plain", "other"}:
            if word is None:
                word = ""
                if not words:
                    began = line
            if kind == "double":
                word += re.sub(r"\\\r?\n", " ", match["double"]).replace('\\"', '"')
                quoted = True
            elif kind == "single":
                word += match["single"]
                quoted = True
            else:
                word += piece.replace("\\", "") if kind == "plain" else piece
        elif kind in {"space", "join"}:
            close()
        elif kind == "redirect":
            close()
            drop_next = "&" not in piece[1:]
        elif kind == "heredoc":
            close()
            waiting.append(match["heredoc"])
        elif array and kind in {"newline", "operator"}:  # the words of a list, up to its closing bracket
            close()
            if ")" in piece:
                keep(array, "", " ".join(words))
                array, words = "", []
        elif kind == "operator" and piece[0] == "(" and word is not None and re.fullmatch(r"\w+\+?=", word):
            array, word, words = word.rstrip("+="), None, []
        elif kind in {"newline", "operator"}:
            done = finish()
            if pattern:
                pattern = ")" not in piece and done[:1] != ["esac"]
                done = []
            elif piece.startswith(";;") or (done[:1] == ["case"] and done[-1:] == ["in"]):
                pattern = True
            if done:
                yield began, done
            if kind == "newline" and waiting:
                line += 1
                for mark in waiting:
                    end = re.compile(rf"(?m)^[ \t]*{re.escape(mark)}[ \t]*$").search(text, position)
                    skipped = text[position : end.end() if end else len(text)]
                    line += skipped.count("\n")
                    position += len(skipped)
                waiting.clear()
                continue
        line += piece.count("\n")
    done = finish()
    if done:
        yield began, done


_NAMED_MODULE = {"-m", "--module"}
_KEYWORDS = {
    "if",
    "then",
    "else",
    "elif",
    "do",
    "while",
    "until",
    "!",
    "{",
    "time",
    "exec",
    "nohup",
    "sudo",
    "setsid",
    "command",
}
# Programs that only wrap another one; their own options are passed over.
_WRAPPERS = {
    "env", "stdbuf", "nice", "ionice", "timeout", "caffeinate", "unbuffer", "xvfb-run", "chronic", "opentelemetry-instrument",
    "ddtrace-run", "newrelic-admin", "dotenv", "dotenvx", "doppler", "infisical", "op", "watchmedo", "tini", "dumb-init", "gosu", "su-exec",
}  # fmt: skip
_RUNNERS = {"uv", "poetry", "pdm", "pipenv", "hatch", "rye", "pixi", "conda", "mamba", "micromamba"}
_SERVERS = {"uvicorn", "gunicorn", "hypercorn", "daphne", "granian"}
_LAUNCH_TOOLS = {"torchrun", "accelerate", "deepspeed", "mpirun"}
# Options of these runners and wrappers that take the next word as their setting.
_RUNNER_VALUES = {
    "--extra", "--no-extra", "--group", "--no-group", "--only-group", "--with", "--with-editable", "--with-requirements", "--python", "-p",
    "--package", "--project", "--directory", "--env-file", "--index", "--default-index", "--index-url", "-i", "--extra-index-url",
    "--find-links", "-f", "--config-file", "--cache-dir", "--color", "-P", "-C", "-n", "--name", "--prefix", "-e", "--env", "-u", "-s",
    "--signal", "-k", "--kill-after", "--config", "-c", "--cwd", "-g", "--user", "--chdir",
}  # fmt: skip
# Tools that start a program only with one of these words.
_CLUSTER_TOOLS = {"kubectl", "helm", "k3s", "oc"}
_CLUSTER_VERBS = {"apply", "create", "install", "upgrade", "run"}
# Modules that `python -m` runs as a tool: no program of the repository.
_TOOL_MODULES = {
    "pip", "pytest", "unittest", "venv", "virtualenv", "build", "black", "ruff", "mypy", "flake8", "isort", "pylint", "coverage",
    "compileall", "json", "http", "ensurepip", "ipykernel", "pre_commit", "twine", "pyright", "cProfile", "timeit", "pdb",
}  # fmt: skip
# Commands that start no program worth naming.
_NO_START = {
    "echo", "printf", "cat", "cp", "mv", "rm", "mkdir", "rmdir", "ln", "chmod", "chown", "ls", "cd", "pushd", "popd", "source", ".",
    "export", "set", "unset", "pip", "pip3", "pipx", "uvx", "apt", "apt-get", "apk", "yum", "dnf", "brew", "git", "gh", "curl", "wget",
    "tar", "unzip", "sed", "awk", "grep", "find", "touch", "tee", "kill", "pkill", "killall", "sleep", "wait", "trap", "return", "exit",
    "test", "[", "[[", "read", "shift", "local", "declare", "readonly", "alias", "ruff", "black", "mypy", "isort", "flake8", "pytest",
    "tox", "nox", "pylint", "btcli", "jq", "openssl", "ssh", "scp", "rsync", "ssh-keygen", "head", "tail", "less", "more", "vim", "nano",
    "vi", "code", "diff", "sort", "uniq", "wc", "cut", "tr", "xargs", "date", "true", "false", "which", "type", "whoami", "id", "ps", "top",
    "htop", "nvidia-smi", "df", "du", "free", "uname", "hostname", "logger", "journalctl", "eval", "for", "case", "esac", "fi", "done",
    "function", "}", "pre-commit", "sqlite3", "psql", "redis-cli", "createdb", "alembic", "aws", "gcloud", "az", "gsutil", "hf",
    "huggingface-cli", "wandb", "nvm", "n", "corepack", "ufw", "iptables", "adduser", "useradd", "usermod", "install", "stat", "getent",
}  # fmt: skip
_PM2_VALUES = {
    "--name", "-n", "--interpreter", "--cwd", "-i", "--instances", "--log", "-l", "--output", "-o", "--error", "-e", "--namespace", "--only",
    "--max-memory-restart", "--restart-delay", "--cron", "--cron-restart", "-c", "--env", "--max-restarts", "--node-args", "--interpreter-args",
    "--exp-backoff-restart-delay", "--kill-timeout", "--log-date-format", "--min-uptime", "--uid", "--gid", "--stop-exit-codes",
}  # fmt: skip
_DOCKER_VALUES = {
    "-f", "--file", "--profile", "--name", "--env-file", "-e", "--env", "-v", "--volume", "-p", "--publish", "-u", "--user", "-w", "--workdir",
    "--network", "--gpus", "--entrypoint", "--restart", "-m", "--memory", "--cpus", "--shm-size", "-l", "--label", "-h", "--hostname", "--mount",
    "--runtime", "--device", "--platform", "--pull", "--project-name", "--project-directory", "--ulimit", "--ipc", "--add-host", "--log-driver",
    "--log-opt", "--cap-add", "--security-opt", "--scale", "-t", "--timeout",
}  # fmt: skip
_START_VERBS = {
    "run",
    "start",
    "deploy",
    "serve",
    "up",
    "launch",
    "mine",
    "validate",
    "submit",
    "upload",
    "commit",
    "init",
}
_PYTHON = re.compile(r"(?i)(?:.*/)?(?:python|pypy)[\d.]*|\$?[({]?\w*python\w*[)}]?")
_NATIVE_TOOLS = {"cargo", "go", "dotnet", "java", "node", "bun", "deno", "npx", "tsx", "ts-node"}


@dataclass(frozen=True)
class Where:
    path: Path
    line: int
    kind: str
    name: str = ""
    cwd: str = ""  # a folder the launch file changes to
    own: frozenset[str] = frozenset()  # functions that the launch file defines
    role: str | None = None  # the role a document is written for
    strict: bool = False  # a code block of unknown language: only what is surely a command counts


class Reader:
    """Turns commands into starts, with the repository's files and console commands at hand."""

    def __init__(self, repo: Repo) -> None:
        self.repo = repo
        self.files = frozenset(repo.files)
        self.folders = frozenset(parent for rel in repo.files for parent in rel.parents)
        self.commands = console_commands(repo)
        self.images: list[tuple[Path, int, str]] = []  # Dockerfiles that a compose service builds

    def text(
        self, text: str, where: Where, values: dict[str, str] | None = None, depth: int = 0
    ) -> Iterator[Start]:
        """The starts in a piece of shell text that begins at ``where``."""
        if depth > _MAX_DEPTH:
            return
        folder = where.cwd
        for line, words in shell_commands(text, values, where.line):
            here = replace(where, line=line, cwd=folder)
            if words[0] in {"cd", "pushd"} and len(words) > 1:
                folder = _joined(folder, words[1])
                continue
            yield from self.words(words, here, depth)

    def words(self, words: list[str], where: Where, depth: int = 0) -> Iterator[Start]:
        """The start that one command makes (more than one when it hands on a quoted command)."""
        words = self.bare(words)
        if not words or depth > _MAX_DEPTH:
            return
        first, rest = words[0], words[1:]
        program = posixpath.basename(first)
        if program in self.commands and not first.endswith((".py", ".sh")):
            module, func, home = self.commands[program]
            yield self._module(program, module, func, rest, where, home)
        elif _PYTHON.fullmatch(first):
            yield from self._python(rest, where)
        elif program in _SERVERS or (program == "fastapi" and rest):
            yield from self._server(program, rest, where)
        elif program in _LAUNCH_TOOLS:
            yield from self._python(self._from_script(rest), where)
        elif program == "pm2":
            yield from self._pm2(rest, where, depth)
        elif program in {"bash", "sh", "zsh", "dash"}:
            yield from self._shell(rest, where, depth)
        elif program == "eval":
            yield from self.text(" ".join(rest), where, None, depth + 1)
        elif program in {"screen", "tmux"}:
            yield from self._terminal(program, rest, where, depth)
        elif program in {"docker", "podman", "nerdctl", "docker-compose"}:
            yield from self._container(program, rest, where, depth)
        elif program in {"systemctl", "service", "supervisorctl"}:
            if any(word in {"start", "restart", "enable"} for word in rest):
                yield from self._named(program, [w for w in rest if not w.startswith("-")], where)
        elif program in _CLUSTER_TOOLS:
            if _CLUSTER_VERBS & set(rest):
                yield from self._named(program, [w for w in rest if not w.startswith("-")], where)
        elif program in {"make", "just", "task", "npm", "pnpm", "yarn", "honcho", "foreman", "overmind"}:
            yield from self._named(
                program, [w for w in rest if not w.startswith("-") and "=" not in w], where
            )
        elif first.endswith((".py", ".sh", ".bash")):
            if where.strict and not first.startswith("./"):
                return  # a line of a directory tree
            if first.endswith(".py"):
                yield self._file(program, first, rest, where)
            else:
                yield from self._script(first, rest, where)
        elif where.strict:
            return
        elif re.fullmatch(r"\w[\w@-]*", program) and program not in _NO_START | _RUNNERS | where.own:
            start = Start(where.path, where.line, where.kind, program, args=tuple(rest), name=where.name)
            start = self._role(start, where)
            # A program that is not Python or not from here: its own name says the role, or its
            # arguments when it is surely a program (`log "validator started"` is none).
            written = where.kind == "document"
            if written and sum(bool(re.fullmatch(r"-?\d+\.\d+|True|False", word)) for word in rest) > 1:
                return  # a line of a table that a command prints
            surely = written or "/" in first or program in _NATIVE_TOOLS
            if program in {"cargo", "go", "dotnet"} and "run" not in rest:
                return  # builds or installs something
            if written and program.lower() in _ROLE_WORDS["miner"] | _ROLE_WORDS["validator"]:
                return  # a line of what a command prints
            clear = {"argument"} if written else {"argument", "name", "launch file"}
            if start.by == "program" or (start.by in clear and surely):
                yield start
            elif written and start.by in {"name", "launch file"} and _START_VERBS & set(rest[:2]):
                yield start

    # What stands before the program itself.

    def bare(self, words: list[str]) -> list[str]:
        """The program and its arguments, without assignments, wrappers and runners."""
        words = list(words)
        for _round in range(8):
            while words and (
                words[0] in _KEYWORDS or _ASSIGNMENT.fullmatch(words[0]) or words[0] in {"$", ">", "%"}
            ):
                words.pop(0)
            if not words:
                return words
            program = posixpath.basename(words[0])
            if program in _RUNNERS and "run" in words[1:8]:
                words = self._program_after(words[words.index("run", 1) + 1 :])
            elif program in _WRAPPERS:
                words = self._program_after(words[1:])
            else:
                return words
        return words

    def _program_after(self, words: list[str]) -> list[str]:
        """What a runner or wrapper starts: the first word that is no option, no setting and no number."""
        index = 0
        while index < len(words):
            word = words[index]
            if word in _NAMED_MODULE:  # uv run -m package.module
                return ["python", "-m", *words[index + 1 :]]
            if word.startswith("-"):
                index += 2 if word in _RUNNER_VALUES else 1
            elif word == "run" or _ASSIGNMENT.fullmatch(word) or re.fullmatch(r"\d+(?:\.\d+)?[smhd]?", word):
                index += 1
            else:
                break
        found = words[index:]
        before = words[index - 1] if 0 < index <= len(words) else ""
        if found and before.startswith("-") and not self._is_program(found[0]) and found[0] not in _NO_START:
            # It may be the setting of an option not known here: a sure program after it goes first.
            for later, word in enumerate(found[:16]):
                if self._is_program(word):
                    return found[later:]
        return found

    def _is_program(self, word: str) -> bool:
        name = posixpath.basename(word)
        return (
            word in self.commands
            or name in _SERVERS | _LAUNCH_TOOLS | _RUNNERS | {"pm2", "bash", "sh", "pytest", "cargo", "go"}
            or bool(re.fullmatch(r"(?:.*/)?(?:python|pypy)[\d.]*", word))
            or word.endswith((".py", ".sh"))
        )

    # One function per kind of program.

    def _python(self, words: list[str], where: Where) -> Iterator[Start]:
        index = 0
        while index < len(words):
            word = words[index]
            if re.fullmatch(r"-[A-Za-z]*m", word):
                if index + 1 >= len(words):
                    return
                module, rest = words[index + 1], words[index + 2 :]
                top = module.split(".")[0]
                if top in _SERVERS:
                    yield from self._server(top, rest, where)
                elif module.startswith(("torch.distributed", "accelerate")):
                    yield from self._python(self._from_script(rest), where)
                elif top and top not in _TOOL_MODULES:  # "python -m ..." in a text names nothing
                    yield self._module(module, module, None, rest, where, Path("."))
                return
            if re.fullmatch(r"-[A-Za-z]*c", word):
                return
            if word in {"-X", "-W"}:
                index += 2
            elif word.startswith("-"):
                index += 1
            elif posixpath.basename(word) in self.commands and not word.endswith(".py"):
                yield from self.words(words[index:], where)
                return
            else:
                yield self._file(posixpath.basename(word), word, words[index + 1 :], where)
                return

    def _from_script(self, words: list[str]) -> list[str]:
        for index, word in enumerate(words):
            if word.endswith(".py") or re.fullmatch(r"-[A-Za-z]*m", word):
                return words[index:]
        return []

    def _server(self, program: str, words: list[str], where: Where) -> Iterator[Start]:
        folder = next((words[i + 1] for i, w in enumerate(words[:-1]) if w in {"--app-dir", "--chdir"}), "")
        for word in words:
            if program == "fastapi" and word.endswith(".py"):
                yield self._file(program, word, [], where)
                return
            found = re.fullmatch(r"([A-Za-z_][\w.]*):([A-Za-z_]\w*)[\w.]*(?:\(.*\))?", word)
            if found:
                here = replace(where, cwd=_joined(where.cwd, folder)) if folder else where
                yield self._module(program, found[1], found[2], [], here, Path("."))
                return

    def _pm2(self, words: list[str], where: Where, depth: int) -> Iterator[Start]:
        verb = next((w for w in words if not w.startswith("-")), "")
        if verb.lower() not in {"start", "restart", "reload", "startorrestart", "startorreload"}:
            return
        words = words[words.index(verb) + 1 :]
        own, args = (
            (words[: words.index("--")], words[words.index("--") + 1 :]) if "--" in words else (words, [])
        )
        script, name, interpreter, folder = "", "", "", ""
        index = 0
        while index < len(own):
            option, _equals, value = own[index].partition("=")
            if option.startswith("-"):
                if option in _PM2_VALUES and not _equals:
                    index += 1
                    value = own[index] if index < len(own) else ""
                if option in {"--name", "-n", "--only"}:
                    name = value
                elif option == "--interpreter":
                    interpreter = value
                elif option == "--cwd":
                    folder = value
            elif not script:
                script = own[index]
            else:
                args.append(own[index])
            index += 1
        here = replace(
            where, name=name or where.name, cwd=_joined(where.cwd, folder) if folder else where.cwd
        )
        if not script or (verb.lower() != "start" and re.fullmatch(r"[\w@-]+", script)):
            yield from self._named("pm2", [script or name], here)
            return
        if re.search(r"\s", script):
            yield from self.text(script, here, None, depth + 1)
        elif re.search(r"\.(?:c?js|mjs|json|ya?ml)$", script):
            yield self._role(
                Start(here.path, here.line, here.kind, posixpath.basename(script), name=here.name), here
            )
        elif script.endswith(".py") or _PYTHON.fullmatch(interpreter or "-"):
            yield self._file(posixpath.basename(script), script, args, here)
        else:
            yield from self.words([script, *args], here, depth + 1)

    def _shell(self, words: list[str], where: Where, depth: int) -> Iterator[Start]:
        for index, word in enumerate(words):
            if re.fullmatch(r"-[a-z]*c", word):
                if index + 1 < len(words):
                    yield from self.text(words[index + 1], where, None, depth + 1)
                return
            if not word.startswith("-"):
                yield from self._script(word, words[index + 1 :], where)
                return

    def _terminal(self, program: str, words: list[str], where: Where, depth: int) -> Iterator[Start]:
        name = where.name
        for index, word in enumerate(words[:-1]):
            if re.fullmatch(r"-[a-zA-Z]*S", word) if program == "screen" else word in {"-s", "-t"}:
                name = words[index + 1]
                if program == "screen" and index + 2 < len(words):
                    yield from self.words(words[index + 2 :], replace(where, name=name), depth + 1)
                    return
        for word in words:
            if re.search(r"\s", word):
                yield from self.text(word, replace(where, name=name), None, depth + 1)

    def _container(self, program: str, words: list[str], where: Where, depth: int) -> Iterator[Start]:
        """``docker run IMAGE``, ``docker exec BOX COMMAND`` and ``docker compose -f FILE up SERVICE``."""
        plain: list[str] = []  # the words that are neither options nor their settings
        named: list[str] = []  # the ones that can name a role: files, profiles, services, images
        index = 0
        while index < len(words):
            word = words[index]
            if word.startswith("-"):
                option, equals, value = word.partition("=")
                if option in _DOCKER_VALUES and not equals:
                    index += 1
                    value = words[index] if index < len(words) else ""
                if option in {"-f", "--file", "--profile", "--name"}:
                    named.append(value)
            else:
                plain.append(word)
                if plain[0] == "exec" and len(plain) == 2:
                    yield from self.words(words[index + 1 :], where, depth + 1)
                    return
            index += 1
        compose = program == "docker-compose" or plain[:1] == ["compose"]
        plain = plain[1:] if plain[:1] == ["compose"] else plain
        if plain and plain[0] in {"up", "run", "start", "restart"}:
            names = [*named, *plain[1:]]
            found = list(self._named("docker compose" if compose else program, names, where))
            yield from found
            if compose and not found and where.kind == "document":
                # Its heading or its document can say what the whole file, or a service of it, is for.
                service = {word for name in plain[1:2] for word in words_of(name)}
                start = Start(where.path, where.line, where.kind, "docker compose", args=tuple(names))
                start = self._role(replace(start, name=where.name), where)
                if start.role and not (plain[0] == "run" and service & (HELPERS | STAND_INS)):
                    yield start

    # A start, with what is known about the program.

    def _named(self, program: str, names: list[str], where: Where) -> Iterator[Start]:
        """A tool that starts something by its name: a service, a unit, a target."""
        roles = {role for name in names if (role := role_in(name)) and not HELPERS & words_of(name)}
        if len(roles) == 1:
            start = Start(where.path, where.line, where.kind, program, args=tuple(names), name=where.name)
            yield replace(start, role=roles.pop(), by="argument")

    def _script(self, script: str, rest: list[str], where: Where) -> Iterator[Start]:
        name = posixpath.basename(script)
        if re.fullmatch(r"[\w.@-]+", name):
            found = self._find(script, where)
            start = Start(
                where.path, where.line, where.kind, name, args=tuple(rest), name=where.name, script=found
            )
            if found is None:
                start = replace(start, missing=self._lost(script, where))
            yield self._role(start, where)

    def _file(self, program: str, path: str, rest: list[str], where: Where) -> Start:
        start = Start(where.path, where.line, where.kind, program, args=tuple(rest), name=where.name)
        found = self._find(path, where)
        if found is not None and found in self.folders:
            found = next((f for f in (found / "__main__.py",) if f in self.files), None)
        if found is not None:
            return self._role(replace(start, target=found), where)
        return self._role(replace(start, missing=self._lost(path, where)), where)

    @staticmethod
    def _lost(path: str, where: Where) -> str:
        """The path of a file that should be here; "" when the command does not say so clearly."""
        clean = posixpath.normpath(path)
        known = clean.endswith((".py", ".sh", ".bash")) and not re.search(r"[$<{%*]", clean)
        return _joined(where.cwd, clean) if known and not clean.startswith(("/", "..", "~")) else ""

    def _module(
        self, program: str, module: str, func: str | None, rest: list[str], where: Where, home: Path
    ) -> Start:
        start = Start(
            where.path, where.line, where.kind, program, func=func, args=tuple(rest), name=where.name
        )
        beside = [home, *(self._folders(where) if home == Path(".") else ())]
        inside = Path(*module.split("."))
        for folder in beside:
            for base in (folder / inside, folder / "src" / inside):
                own = [base.with_name(f"{base.name}.py"), base / ("__init__.py" if func else "__main__.py")]
                if found := next((f for f in own if f in self.files), None):
                    return self._role(replace(start, target=found), where)
        found = self.repo.find_module(module, home / "pyproject.toml")
        if found is not None and found.name == "__init__.py" and not func:
            found = found.with_name("__main__.py") if found.with_name("__main__.py") in self.files else None
        if found is not None:
            return self._role(replace(start, target=found), where)
        # A module of a package that is here, but the module is not: named. Any other is a library.
        top = module.split(".")[0]
        here = any((folder / top) in self.folders and self._holds_python(folder / top) for folder in beside)
        return self._role(replace(start, missing=module if here and "." in module else ""), where)

    def _holds_python(self, folder: Path) -> bool:
        return any(rel.suffix == ".py" and folder in rel.parents for rel in self.files)

    def _folders(self, where: Where) -> list[Path]:
        """Where a relative path in this launch file can start from, the likeliest first."""
        parents = list(where.path.parents)
        found = (
            [Path(posixpath.normpath((folder / where.cwd).as_posix())) for folder in parents]
            if where.cwd
            else []
        )
        return [folder for folder in dict.fromkeys([*found, *parents]) if ".." not in folder.parts]

    def _find(self, path: str, where: Where) -> Path | None:
        """The repository's file or folder behind a path as a launch file writes it."""
        parts = [part for part in path.replace("\\", "/").split("/") if part not in {"", "."}]
        known = [index for index, part in enumerate(parts) if re.search(r"[$({%<~]|^\.\.$", part)]
        parts = parts[known[-1] + 1 :] if known else parts
        if not parts:
            return None
        rooted = bool(known) or path.startswith("/")
        # /srv/app/neurons/miner.py in an image is neurons/miner.py here.
        for cut in range(len(parts) if rooted else 1):
            rest = Path(*parts[cut:])
            for folder in self._folders(where):
                if folder / rest in self.files or (folder / rest in self.folders and rest.suffix != ".py"):
                    return folder / rest
        if parts[-1].endswith(".py"):
            tail = "/" + "/".join(parts[-2:])
            matches = [
                rel for rel in self.repo.python_named(parts[-1]) if f"/{rel.as_posix()}".endswith(tail)
            ]
            if len(matches) == 1:
                return matches[0]
        elif (rooted or where.kind == "document") and parts[-1].endswith((".sh", ".bash")):
            # Copied into the image from another folder, or run from a folder that the document names in words.
            matches = [rel for rel in self.repo.files if rel.name == parts[-1]]
            if len(matches) == 1:
                return matches[0]
        return None

    def _role(self, start: Start, where: Where) -> Start:
        """The start with its role, from the clearest place that names one."""
        if start.target is not None or start.missing:
            shown = (
                start.target if start.target is not None else Path(start.missing.replace(".", "/") + ".py")
            )
            if stand_in(shown):
                return start
        by_program = role_in(start.func or "", verbs=True)
        if by_program is None and start.target is not None:
            by_program = role_of_path(start.target)
        elif by_program is None:
            by_program = role_of_path(Path(start.missing)) if start.missing.endswith(".py") else None
            by_program = by_program or role_in(start.missing) or role_in(start.program)
        if by_program:
            return replace(start, role=by_program, by="program")
        if by_argument := role_of_args(start.args):
            return replace(start, role=by_argument, by="argument")
        if by_name := role_in(start.name):
            return replace(start, role=by_name, by="name")
        if by_file := where.role or role_of_path(start.path):
            return replace(start, role=by_file, by="launch file")
        return start


def replace_name(start: Start, name: str) -> Start:
    """The same start under another name (a compose service that builds the image)."""
    role = role_in(name)
    if start.by in {"program", "argument"} or role is None:
        return start
    return replace(start, name=name, role=role, by="name")


_ROLE_OPTION = {"run", "start", "as", "is", "only", "mode", "node", "neuron", "enable", "with"}
_OTHER_OPTIONS = re.compile(
    r"(?i)wallet|hotkey|coldkey|key|name|path|dir|file|config|log|url|user|env|network|netuid|port|host|image|tag"
)


def role_of_args(args: Iterable[str]) -> str | None:
    """The role in a command's leading words (``-v validate``) or in an option such as ``--role miner``."""
    args = list(args)
    seen_word = False
    for index, word in enumerate(args):
        if word.startswith("-"):
            option, equals, value = word.partition("=")
            if equals and re.search(r"(?i)role|mode|type|neuron|component", option) and role_in(value):
                return role_in(value)
            if role_in(option) and words_of(option) <= _ROLE_OPTION | _ROLE_WORDS[role_in(option)]:
                return role_in(option)
            continue
        before = args[index - 1] if index else ""
        if before.startswith("--") and "=" not in before and _OTHER_OPTIONS.search(before):
            continue
        if seen_word and not before.startswith("--"):
            if args[index - 1].startswith("-"):
                continue
        role = role_in(word, verbs=True) if not re.search(r"[/=\s]", word) else None
        if role and not NOT_THE_ROLE & words_of(word):
            return role
        seen_word = True
    return None


def _joined(folder: str, step: str) -> str:
    """``folder`` after a ``cd step``; a step that is not constant or absolute starts afresh."""
    step = step.strip()
    if re.search(r"[$`~]", step) or step.startswith("/"):
        return ""
    return posixpath.normpath(posixpath.join(folder, step)) if step else folder


def console_commands(repo: Repo) -> dict[str, tuple[str, str | None, Path]]:
    """Commands that installing this repository makes: name -> (module, function, project folder)."""
    found: dict[str, tuple[str, str | None, Path]] = {}
    for rel in repo.files:
        if rel.name not in {"pyproject.toml", "setup.py", "setup.cfg"} or entry_excluded(rel):
            continue
        text = repo.text(rel) or ""
        entries: dict[str, str] = {}
        if rel.name == "pyproject.toml":
            entries = _script_tables(text)
        else:
            entries = dict(re.findall(r"""(?m)(?:^\s*|["'])([\w.-]+)\s*=\s*([\w.]+:[\w.]+)""", text))
        for name, value in entries.items():
            module, _colon, func = value.partition(":")
            found.setdefault(name, (module.strip(), func.strip().split(".")[0] or None, rel.parent))
    return found


def _script_tables(text: str) -> dict[str, str]:
    data: dict = {}
    if tomllib is not None:
        try:
            data = tomllib.loads(text)
        except (tomllib.TOMLDecodeError, ValueError, RecursionError):
            data = {}
    tables = []
    for keys in (("project", "scripts"), ("project", "gui-scripts"), ("tool", "poetry", "scripts")):
        table = data
        for key in keys:
            table = table.get(key, {}) if isinstance(table, dict) else {}
        tables.append(table)
    return {
        str(name): value
        for table in tables
        if isinstance(table, dict)
        for name, value in table.items()
        if isinstance(value, str)
    }


# --- the launch files ---------------------------------------------------------------------------------


def _shell_file(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    yield from reader.text(text, Where(rel, 1, "shell script", own=frozenset(_FUNCTION.findall(text))))


_JS = re.compile(
    r"""(?xs)//[^\n]*|/\*(?:.*?\*/|.*)|"(?P<a>(?:[^"\\\n]|\\.)*)"|'(?P<b>(?:[^'\\\n]|\\.)*)'|`(?P<c>(?:[^`\\]|\\.)*)`
    |(?P<sign>[{}\[\](),:])|(?P<word>[A-Za-z_$][\w$.]*)|\s+|."""
)


def _pm2_file(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    if rel.suffix.lower() in {".yml", ".yaml"}:
        apps = _yaml_groups(text, "script")
    else:
        apps = _js_objects(text)
    for app in apps:
        line, script = app.get("script", (0, ""))
        if not isinstance(script, str) or not script:
            continue
        name = app.get("name", (0, ""))[1]
        interpreter = app.get("interpreter", (0, ""))[1]
        args = app.get("args", (0, ""))[1]
        folder = app.get("cwd", (0, ""))[1]
        extra = (
            list(args)
            if isinstance(args, list)
            else [w for _l, words in shell_commands(args or "") for w in words]
        )
        where = Where(rel, line, "pm2 file", name if isinstance(name, str) else "")
        if isinstance(folder, str) and folder:
            where = replace(where, cwd=_joined("", folder))
        words = shell_words(script) + extra
        if (
            isinstance(interpreter, str)
            and interpreter not in {"", "none"}
            and not script.endswith((".js", ".cjs"))
        ):
            words = [interpreter, *words]
        yield from reader.words(words, where)


def shell_words(text: str) -> list[str]:
    return next((words for _line, words in shell_commands(text)), [])


def _js_objects(text: str) -> list[dict[str, tuple[int, str | list[str]]]]:
    """Every object literal's text values, with their lines; anything computed is left out."""
    objects: list[dict[str, tuple[int, str | list[str]]]] = []
    stack: list[tuple[str, dict | list, int]] = []
    keys: list[str | None] = []
    waiting: str | None = None
    line = 1

    def give(value: str | list[str], at: int) -> None:
        if not stack:
            return
        sign, holder, _line = stack[-1]
        if sign == "{" and keys[-1] is not None:
            holder.setdefault(keys[-1], (at, value))
        elif sign != "{" and isinstance(value, str):
            holder.append(value)

    for match in _JS.finditer(text):
        sign, word = match["sign"], match["word"]
        string = next((match[g] for g in "abc" if match[g] is not None), None)
        if string is not None or word:
            if stack and stack[-1][0] == "{" and keys[-1] is None:
                waiting = string if string is not None else word
            elif string is not None:
                give(string, line)
        elif sign in {"{", "[", "("}:
            stack.append((sign, {} if sign == "{" else [], line))
            keys.append(None)
        elif sign in {"}", "]", ")"} and stack:
            opened, holder, at = stack.pop()
            keys.pop()
            if opened == "{":
                objects.append(holder)
            elif opened == "[":
                give(holder, at)
            elif holder:  # path.join(__dirname, "scripts/run.py")
                give(holder[-1], at)
        elif sign == ":" and stack and stack[-1][0] == "{" and keys[-1] is None:
            keys[-1], waiting = waiting, None
        elif sign == "," and stack:
            keys[-1], waiting = None, None
        line += match[0].count("\n")
    return objects


def _yaml_values(text: str) -> list[tuple[tuple[str, ...], int, str | list[str]]]:
    """(keys, line, value) of the texts and lists of texts in a YAML file: the plain subset launch files use."""
    lines = text.splitlines()
    found: list[tuple[tuple[str, ...], int, str | list[str]]] = []
    stack: list[tuple[int, str]] = []
    index = 0
    items = 0

    def deeper(indent: int) -> list[str]:
        nonlocal index
        taken = []
        while index < len(lines):
            line = lines[index]
            if line.strip() and len(line) - len(line.lstrip()) <= indent:
                break
            taken.append(line.strip())
            index += 1
        return taken

    while index < len(lines):
        raw = lines[index]
        number = index + 1
        index += 1
        body = raw.strip()
        if not body or body.startswith(("#", "---", "...", "%")):
            continue
        indent = len(raw) - len(raw.lstrip())
        while body == "-" or body.startswith("- "):
            while stack and (
                stack[-1][0] > indent
                or stack[-1] == (indent, "-")
                or stack[-1][1].startswith("-")
                and stack[-1][0] == indent
            ):
                stack.pop()
            items += 1
            stack.append((indent, f"-{items}"))
            rest = body[1:].lstrip()
            indent += len(body) - len(rest)
            body = rest
        if not body or body.startswith("#"):
            continue
        entry = (
            None
            if body[0] in "[{\"'" and not re.match(r"""["'][^"']+["']\s*:""", body)
            else re.match(r"""(.+?):(?:\s+(.*))?$""", body)
        )
        if entry:
            while stack and stack[-1][0] >= indent:
                stack.pop()
            stack.append((indent, entry[1].strip().strip("\"'")))
            value = re.sub(r"^(?:[&!][^\s]+\s*)+", "", entry[2] or "")
        else:
            value = body
        if not value or value.startswith(("#", "*")):
            continue
        path = tuple(key for _indent, key in stack)
        if re.match(r"[|>][+-]?\d*\s*(?:#.*)?$", value):
            joined = deeper(indent)
            number = number + 1 if joined else number
            found.append((path, number, ("\n" if value[0] == "|" else " ").join(joined)))
        elif value[0] == "[":
            while value.count("[") > value.count("]") and index < len(lines) and len(value) < 20_000:
                value += " " + lines[index].strip()
                index += 1
            found.append(
                (
                    path,
                    number,
                    [
                        m[1] or m[2] or m[3]
                        for m in re.finditer(
                            r"""\"((?:[^"\\]|\\.)*)\"|'([^']*)'|([^\s,\[\]"'][^,\[\]"']*)""", value
                        )
                    ],
                )
            )
        elif value[0] in "\"'":
            closed = re.match(r"""\"((?:[^"\\]|\\.)*)\"|'([^']*)'""", value)
            text_value = (
                (closed[1] or closed[2] or "")
                if closed
                else " ".join([value[1:], *deeper(indent)]).rstrip("\"'")
            )
            found.append((path, number, text_value))
        elif value[0] != "{":
            value = re.split(r"\s#", value, maxsplit=1)[0].strip()
            more = deeper(indent) if entry else []
            found.append((path, number, " ".join([value, *more])))
    return found


def _yaml_groups(text: str, wanted: str) -> list[dict[str, tuple[int, str | list[str]]]]:
    """The mappings of a YAML file that hold the key ``wanted``."""
    groups: dict[tuple[str, ...], dict[str, tuple[int, str | list[str]]]] = {}
    for path, line, value in _yaml_values(text):
        if path and path[-1].startswith("-") and len(path) > 1:  # an item of a list of texts
            holder = groups.setdefault(path[:-2], {})
            old = holder.get(path[-2], (line, []))
            if isinstance(old[1], list) and isinstance(value, str):
                holder[path[-2]] = (old[0], [*old[1], value])
        elif path:
            groups.setdefault(path[:-1], {}).setdefault(path[-1], (line, value))
    return [group for group in groups.values() if wanted in group]


def _compose_file(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    services: dict[str, dict[str, tuple[int, list[str]]]] = {}
    lines = text.splitlines()
    for path, line, value in _yaml_values(text):
        if len(path) < 3 or path[0] != "services":
            continue
        service = services.setdefault(path[1], {})
        key = ".".join(part for part in path[2:] if not part.startswith("-"))
        if isinstance(value, list):
            service.setdefault(key, (line, value))
        elif path[-1].startswith("-"):
            at, held = service.get(key, (_key_line(lines, line, path[-2]), []))
            service[key] = (at, [*held, value])
        else:
            service.setdefault(
                key,
                (
                    line,
                    [value] if key in {"build", "build.context", "build.dockerfile"} else shell_words(value),
                ),
            )
    for name, service in services.items():
        entry, command = service.get("entrypoint"), service.get("command")
        line, image_name = service.get("image", (0, []))
        if entry or command:
            yield from _entry_and_command(reader, rel, "compose file", name, entry, command)
        elif "build" in service or "build.context" in service or "build.dockerfile" in service:
            context = (service.get("build.context") or service.get("build") or (0, ["."]))[1]
            file = service.get("build.dockerfile", (0, ["Dockerfile"]))[1]
            where = Where(rel, 1, "compose file", cwd=_joined("", context[0] if context else ""))
            image = reader._find(file[0] if file else "Dockerfile", where)
            if image is not None and image in reader.files:
                reader.images.append((image, 1, name))
        elif image_name and (
            role := role_in(name) or role_in(posixpath.basename(image_name[0]).split(":")[0])
        ):
            yield Start(rel, line, "compose file", "image", name=name, role=role, by="name")


def _key_line(lines: list[str], item: int, key: str) -> int:
    """The line of ``key:`` above a list item."""
    for number in range(item, max(0, item - 200), -1):
        if re.match(rf"\s*(?:-\s+)?[\"']?{re.escape(key)}[\"']?\s*:", lines[number - 1]):
            return number
    return item


def _entry_and_command(
    reader: Reader,
    rel: Path,
    kind: str,
    name: str,
    entry: tuple[int, list[str]] | None,
    command: tuple[int, list[str]] | None,
) -> Iterator[Start]:
    """What an image runs: its entrypoint, with the command as arguments."""
    alone = list(reader.words(entry[1], Where(rel, entry[0], kind, name))) if entry else []
    if entry and (not command or any(start.target or start.missing for start in alone)):
        whole = [*entry[1], *(command[1] if command else ())]
        yield from reader.words(whole, Where(rel, entry[0], kind, name))
    elif command:
        whole = [*(entry[1] if entry else ()), *command[1]]
        yield from reader.words(whole, Where(rel, command[0], kind, name))


def _dockerfile(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    values: dict[str, str] = {}
    entry: tuple[int, list[str]] | None = None
    command: tuple[int, list[str]] | None = None

    def close() -> Iterator[Start]:
        yield from _entry_and_command(reader, rel, "Dockerfile", "", entry, command)

    for number, line in _joined_lines(text):
        match = re.match(r"(?i)\s*(FROM|ENV|ARG|CMD|ENTRYPOINT)\b\s*(.*)$", line, re.S)
        if not match:
            continue
        word, rest = match[1].upper(), match[2].strip()
        if word == "FROM":
            yield from close()
            entry = command = None
        elif word in {"ENV", "ARG"}:
            values.update(dict(re.findall(r"""([A-Za-z_]\w*)=["']?([^\s"'$]+)""", rest)))
        elif rest.startswith("["):
            words = [m[1].replace('\\"', '"') for m in re.finditer(r'"((?:[^"\\]|\\.)*)"', rest)]
            entry, command = ((number, words), command) if word == "ENTRYPOINT" else (entry, (number, words))
        elif rest:
            words = ["sh", "-c", _VARIABLE.sub(lambda m: values.get(m[1] or m[2] or "", m[0]), rest)]
            entry, command = ((number, words), command) if word == "ENTRYPOINT" else (entry, (number, words))
    yield from close()


def _joined_lines(text: str) -> Iterator[tuple[int, str]]:
    """Lines with their backslash continuations; comment lines are left out."""
    held: list[str] = []
    began = 1
    for number, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if not held:
            began = number
        if line.rstrip().endswith("\\"):
            held.append(line.rstrip()[:-1])
            continue
        yield began, " ".join([*held, line]) if held else line
        held = []
    if held:
        yield began, " ".join(held)


def _unit(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    for number, line in _joined_lines(text):
        match = re.match(r"\s*ExecStart\s*=\s*[-@:+!]*(.+)$", line)
        if match:
            yield from reader.text(match[1], Where(rel, number, "systemd unit", rel.stem))


def _supervisor(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    name = ""
    for number, line in _joined_lines(text):
        if section := re.match(r"\s*\[program:([^\]]+)\]", line):
            name = section[1]
        elif match := re.match(r"\s*command\s*=\s*(.+)$", line):
            yield from reader.text(match[1], Where(rel, number, "supervisor file", name))


def _procfile(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    for number, line in _joined_lines(text):
        if match := re.match(r"\s*([\w.-]+)\s*:\s*(.+)$", line):
            yield from reader.text(match[2], Where(rel, number, "Procfile", match[1]))


def _makefile(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    """Recipes of a Makefile or justfile, each under its target's name."""
    values: dict[str, str] = {}
    name = ""
    for number, line in _joined_lines(text):
        if line[:1] in {"\t", " "}:
            if name and line.strip():
                yield from reader.text(
                    line.strip().lstrip("@-+ "), Where(rel, number, "Makefile", name), dict(values)
                )
        elif assigned := re.match(r"(?:export\s+)?([A-Za-z_]\w*)\s*(?:[?:+]?:?=)\s*([^$#]*)$", line[:2_000]):
            values[assigned[1]] = assigned[2].strip().strip("\"'")
        elif target := re.match(r"@?([\w./%-]+)[^:=]*:(?!=)", line[:2_000]):
            name = target[1]


def _taskfile(reader: Reader, rel: Path, text: str) -> Iterator[Start]:
    for path, line, value in _yaml_values(text):
        if len(path) > 2 and path[0] == "tasks" and path[2] in {"cmds", "cmd"} and isinstance(value, str):
            if path[-1] in {"cmds", "cmd"} or path[-1].startswith("-"):
                yield from reader.text(value, Where(rel, line, "Taskfile", path[1]))


_READERS = {
    "shell script": _shell_file,
    "pm2 file": _pm2_file,
    "compose file": _compose_file,
    "Dockerfile": _dockerfile,
    "systemd unit": _unit,
    "supervisor file": _supervisor,
    "Procfile": _procfile,
    "Makefile": _makefile,
    "Taskfile": _taskfile,
}
