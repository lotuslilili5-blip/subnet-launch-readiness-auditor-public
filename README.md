# Subnet Launch Readiness Auditor

Static audit of a Bittensor subnet repository. Python standard library
only; no LLM, no on-chain RPC, no paid APIs. Auditing a local path is
fully offline; the network is touched only if you pass a GitHub URL,
which is shallow-cloned to a temporary directory and deleted afterwards.

It has two parts:

- **Launch readiness audit** (`python3 -m auditor PATH`): 20 static checks, a
  0-100 score with file:line evidence, and CI exit codes. A missing miner or
  validator entrypoint, or a hardcoded key, blocks the gate at any score.
- **Bittensor 11 migration assistant** (`python3 -m auditor migrate ...`):
  finds the bittensor 10 code a subnet must change, rewrites what is safe to
  rewrite, generates the signed HTTP replacement for its Synapse protocol,
  hands the rest over as a task list a person or an AI coding tool can work
  through, and verifies the result against the 11.1.0 API without running
  it. [See it end to end on an example subnet](#bittensor-11-migration-scan-apply-tasks-verify).

## What this gate answers

Before starting a subnet, a maintainer can review a snapshot for miner and
validator entry evidence, protocol definitions and tests. A missing role
blocks the gate even above the chosen threshold. Use the cited file and line
to inspect a finding, fix it and rerun at the same threshold. Follow up with
runtime tests and monitoring for live behaviour.

## Hackathon disclosure

Built during the **2026 Bittensor Global Hackathon** (Track 2: Developer
Tools & Infrastructure) as a new project for the hackathon. It performs
static readiness checks only: a high score is not a launch guarantee,
and no check here proves a subnet will run correctly on testnet or
mainnet.

This public repository is a snapshot of the private development
repository, whose history starts on 2026-12-16, during the hackathon. All
code here was written for the hackathon. Third-party material: the API
indexes of bittensor 10.5.0 (MIT) and 11.1.0 (Apache-2.0) described under
the migration section, and lines of the MIT-licensed subnet template quoted
in the demo reports.

It runs 20 checks (README/setup/miner/validator docs, versioned deps,
LICENSE, links, miner/validator entrypoint evidence (AST, reachable
code only),
protocol, reward logic, tests, CI, mechanism docs, anti-gaming,
set_weights, deployment NetUID, hardcoded keys, .gitignore wallet
coverage, activity hint) and reports category subscores
(Docs 25 / Structure 25 / Tests-CI 20 / Security 20; Activity is an
unscored hint). Matches carry file and line numbers. For absence or
summary evidence (a missing file, a repository-wide count, a CI file with no
test command) the line number is only a location hint. It may be 0 or 1 and
does not point at the defect line. Command evidence omits raw input
and external link destinations. The key check covers text in the selected
inventory. It reports skipped reads and cannot certify absence of secrets.
Key material found only in test code (`tests/`, `test_*.py`, Rust code after
`#[cfg(test)]`), fixtures (`fixtures/`, `testdata/`) or documentation
(`docs/`, `.md`/`.rst`) is a warning to review manually, because published
test vectors and example configs live there. Key material anywhere else is
still a hard fail, and the report lists both kinds.

Entrypoint layouts are matched equivalently: `miner.py`/`validator.py`
(also plural `miners.py`/`validators.py`, `run_*`, `start_*`, package
`__main__`) in root, `neurons/`, `scripts/`, a Python package, or `src/`,
plus shared dispatchers such as `scripts/neuron.py` or `scripts/cli.py`
invoked with a `miner` / `validator` subcommand. A top-level role directory
(`miner/`, `miners/`, `validator/`, `validators/`) also counts when it holds
`main.py`, `__main__.py`, `run.py`, `app.py`, `asgi.py`, `wsgi.py` or
`server.py`, with or without `__init__.py`. A module-level `app = <call>`
served by uvicorn counts as an entry. So does a module-level object built by
a call that the `__main__` guard uses (`app = factory_app()` then
`uvicorn.run(app)`). Evidence must be
reachable from the actual entry: an empty `main` (only pass/docstring/
`raise NotImplementedError`) never passes, an uncalled helper whose name
contains `protocol` is not evidence, and a shared dispatcher must prove
each role in reachable code (argparse choice/`add_parser`, role
comparison, or a Miner/Validator handler actually referenced) — a
docstring or README usage line alone does not prove dispatch.

The auditor also recognizes a literal handler table called via
`routes[role](...)` or `routes.get(role)(...)`, literal `match role` cases,
and `if role in ("miner",)` branches. Both roles must share a selector
in one reachable scope. Supported selectors include `role`, `args.role`,
`command`, `subcommand`, `cmd`, `mode` and `sys.argv[1]`. These forms need
calls to non-empty functions defined in the same file. A table on its
own, a lookup without a call or an unused helper provides no evidence.
Dispatch nested in `try`/`except`, `with`, or a plain `if` block is
recognized; plainly dead branches (`if False:`, `if 1 == 2:`) are not.
Check dynamic tables, imported callbacks and guarded patterns manually.

Layouts the filename rules cannot see can be named with
`--entrypoint scripts/cli.py` (one file that dispatches both roles), with
`--miner-entrypoint PATH[:FUNC]` and `--validator-entrypoint PATH[:FUNC]`
(separate files, optionally naming the entry function such as a click
group), or declared in `pyproject.toml`
`[project.scripts]` (the target function is then the entry). For a
monorepo, audit each subnet subproject by passing its path directly
(e.g. `python3 -m auditor apps/my-subnet`). Automatic entry discovery
skips subprojects with their own `pyproject.toml`. Other checks can still
span a whole tree. Python package `__main__.py` files can be shared
dispatchers. Dynamic registration may lack static evidence. Check it
manually before interpreting a hard fail. When no Python entry candidate
exists, and the repository is mainly Go, Rust, Java, Kotlin, C# or C++ with a
native `main`, the entrypoint checks warn (static evidence for non-Python
code is not supported) instead of hard-failing. A Python subnet with a few
native helpers still hard-fails.

The protocol check accepts the old Synapse/btauth/HTTP surface and the
new-stack equivalents: wire-format definitions (dataclass message types,
`parse_*`/`format_*` codecs) in `protocol.py` or modules directly under
a `protocol/` package, and Bittensor 11 signed requests. Those are imports
of `bittensor.http_auth` or calls to `http_auth.sign`/`http_auth.verify`
(btauth/1), or a non-stub function that calls `.sign(...)` and builds request
headers naming both a signature and the signing hotkey (for example
`X-Signature`/`X-Hotkey` or Epistula's `Epistula-Request-Signature`/
`Epistula-Signed-By`). Header names, comments or a signing call alone do not
count. Relative documentation links are checked for existence on disk (existing targets
pass, missing ones warn); external links are never fetched.

Exit codes: **0** gate passed, **1** below threshold, **2** hard fail
(hardcoded key material outside test, fixture and documentation paths, or
no miner/validator entrypoint evidence: no
non-empty entry, no reachable role dispatch for a shared entrypoint, or
no reachable reference to wallet/metagraph/axon/dendrite/protocol/
reward), **3** tool/input error (invalid path or URL; no report is
produced, so CI can never confuse it with a hard fail — previously
invalid input also returned 2).

An offline audit cannot tell whether a repository is archived on its
host. Pass `--archived` with that caller-supplied metadata and the
report puts a maintenance-risk banner first (Markdown) and sets
`archive_status: "archived"` plus its source (JSON). Without the flag,
`archive_status` is `"unknown"` — never inferred as maintained. It does
not change the score: structure readiness and maintenance risk are
reported separately. The report's first screen also states the gate
verdict and that runtime behaviour was not verified.

> Static readiness only; a high score is not a launch guarantee.

## Judge quick reproduction (pinned)

Auditor: `42d8400f1033ed654569d3228cdb263c89eb9ddb` in this repository. Public case:
`RaoFoundation/bittensor-subnet-template` at
`539b77c30d60dea236ab1c48a3bde7f495caf516`. Use Python 3.11 or newer and git;
this procedure was verified with 3.11.18 and 3.13.18. Nothing is installed, no
login is needed, and no target code is executed. The results below are for the
pinned commit; later commits may change them.

```bash
mkdir slra-judge && cd slra-judge          # two sibling directories
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout 42d8400f1033ed654569d3228cdb263c89eb9ddb
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
cd auditor-tool
python3 -m unittest discover                # Ran 380 tests ... OK

# 1. Launch readiness audit
python3 -m auditor examples/fixtures/complete --threshold 80 --json; echo "exit=$?"
# 97.22, exit=0, hard_fail=false
python3 -m auditor examples/fixtures/below --threshold 80 --json; echo "exit=$?"
# 75.00, exit=1, hard_fail=false
python3 -m auditor examples/fixtures/missing-validator --threshold 80 --json; echo "exit=$?"
# 89.81, exit=2, hard_fail=true (validator entrypoint missing)
python3 -m auditor ../target --threshold 80 --archived --json; echo "exit=$?"
# 75.40, exit=1, hard_fail=false (archived banner; score unchanged by the flag)

# 2. Bittensor 11 migration assistant
python3 examples/v10-subnet-demo/run_demo.py
# 7 steps, ends with: All 7 steps as expected.
python3 examples/v10-subnet-demo/run_demo.py --target ../target --report-dir ../rao-migration
# 1. scan work: exit 1 ok
# 2. apply work --write --scaffold: exit 1 ok
# 3. tasks work --baseline before --out MIGRATION_TASKS.md: exit 1 ok
# All 3 steps as expected. (../target itself is not changed)
```

How to read the result: `exit=0` means the gate passed and `1` means the score
is below the threshold. `2` is a hard fail: read `hard_fail_reasons` in the
JSON. It overrides the score, as `missing-validator` shows at 89.81. `3` is a
tool or input error, and no report is produced. In the JSON, check `percent`,
`exit_code`, `hard_fail` and `hard_fail_reasons`. The current Rao report and
its limits are in [`demo-reports/`](demo-reports/README.md). The Rao CI warning
cites only `.circleci/config.yml:1`. That its `build` job (lines 126–128)
installs the package and stores test results without running pytest comes from
manual review, not from the tool.

## Usage

Use Python 3.11 or newer from the repository root. Local audits need no
package installation. A GitHub URL also requires Git and network access.
Use a fixed local checkout to reproduce a specific revision.

```bash
python3 -m auditor /path/to/subnet-repo
python3 -m auditor /path/to/subnet-repo --json
python3 -m auditor /path/to/subnet-repo --threshold 80 --output report.md
python3 -m auditor /path/to/archived-repo --archived
# Nonstandard shared entrypoint, named explicitly:
python3 -m auditor /path/to/subnet-repo --entrypoint scripts/cli.py
# Separate role entries (optionally PATH:FUNC):
python3 -m auditor /path/to/subnet-repo \
  --miner-entrypoint miners/cli/upload.py:upload \
  --validator-entrypoint validator/scoring/weights.py
# https GitHub URL (shallow clone to a temp dir, cleaned up after):
python3 -m auditor https://github.com/<owner>/<repo>
```

Only plain `https://github.com/<owner>/<repo>` URLs are accepted; URLs
with embedded credentials, other schemes, or other hosts are refused.

The headline percent is `points / 90 x 100` (Docs 25 + Structure 25 +
Tests/CI 20 + Security 20). Each category averages its checks (pass 1,
warn 0.5, fail 0), multiplies by its weight and rounds to two decimals.
Activity is excluded. A hard failure takes precedence over the score.
An archived flag changes the maintenance warning only.

The CLI default is 70. The example gate, the fixture walkthrough and the
current Rao demo explicitly use 80. The historical reports in
`demo-reports/historical/` used 70 and an older auditor revision. Compare runs
at the same threshold and revision. README
miner/validator documentation passes only with a documented run command
(code block, or command line under a role/run heading) — a heading,
directory-tree line, or prose mention is a warning, not a pass.

## Offline fixtures (five-minute check)

Three credential-free targets ship in `examples/fixtures/`. They are
static inputs. Do not install their requirements or run their neuron
scripts. After cloning the repository, run each command from its root.
The last two commands intentionally return nonzero statuses. In a POSIX
shell, use `echo $?` immediately after each command to inspect the result.

```bash
python3 -m auditor examples/fixtures/complete --threshold 80
# 97.22/100, exit 0, hard_fail=false
python3 -m auditor examples/fixtures/below --threshold 80 --json
# 75.00/100, exit 1, hard_fail=false (no tests, no CI)
python3 -m auditor examples/fixtures/missing-validator --threshold 80 --json
# 89.81/100, exit 2, hard_fail=true (validator entrypoint missing,
# even though the score is above the threshold)
```

## CI gate

The repository's own `.github/workflows/readiness.yml` runs tests, a
report-only self-audit at 70 (this tool has no subnet roles), and three
fixture gates at 80. For a subnet, use `examples/github-action.yml` at 80.
The example pins the auditor checkout to a full commit SHA
(`ref: 42d8400f1033ed654569d3228cdb263c89eb9ddb`). It grants the job only
`permissions: contents: read`. This repository is public, so the checkout
needs no extra token. A run of this example from another repository has not
been verified yet: so far only the audit step's shell logic has been exercised
locally.

The example checks the target out to `target/`
and this auditor to the sibling `auditor-tool/`, then audits `../target`
and writes the report outside both checkouts. Never clone the auditor
inside the target and audit `.`: the auditor's own tests would be counted
as the target's evidence. As a second line of defence the auditor also
excludes any nested directory named `auditor-tool` from the target scan
(trade-off: a target directory literally named `auditor-tool` is skipped;
rename it or audit it as the root path). The workflow verifies the
report exists before trusting the gate verdict and uploads it with
`if: always()`.

## Bittensor 11 migration: scan, apply, tasks, verify

```bash
python3 -m auditor migrate scan path/to/subnet              # Markdown report
python3 -m auditor migrate scan path/to/subnet --json --output migrate.json
python3 -m auditor migrate scan https://github.com/<owner>/<repo>

cp -r path/to/subnet /tmp/before                            # the code before, for verify
python3 -m auditor migrate apply path/to/subnet             # dry run: prints the diff
python3 -m auditor migrate apply path/to/subnet --write     # needs a clean git work tree
python3 -m auditor migrate apply path/to/subnet --scaffold  # also: the v11 protocol files
python3 -m auditor migrate tasks path/to/subnet --baseline /tmp/before --out MIGRATION_TASKS.md
python3 -m auditor migrate verify path/to/subnet --baseline /tmp/before
```

To see the whole flow on an example bittensor 10 subnet, offline, in one
command (Python 3.11+ and git; nothing is installed or run):

```bash
python3 examples/v10-subnet-demo/run_demo.py   # ends with: All 7 steps as expected.
```

It scans the example, applies the automatic rewrites and the v11 scaffold,
writes the task list, applies the AI step recorded from Claude Code working
through that list, pins bittensor 11, and verifies: see
[`examples/v10-subnet-demo`](examples/v10-subnet-demo/README.md). On the
archived subnet template the same first three steps rewrite 115 of 264
findings, generate the scaffold and leave 165 tasks:
[`demo-reports/v11-migration-rao-template-539b77c.md`](demo-reports/v11-migration-rao-template-539b77c.md).

`migrate scan` lists the code a subnet must change to move from bittensor
10.5.0 to 11.1.0, file by file and line by line, with the 11.1.0 replacement
where one exists. It parses Python files with the standard library's `ast`
and reads bittensor pins in requirements files, `pyproject.toml`, `setup.py`
and `setup.cfg`, along with requirements on `bittensor-wallet` and
`bittensor-cli`, which 11.1.0 supersedes. It never imports or runs the
target's code or bittensor.
Every finding is checked against two committed indexes of the SDK's public
API (module and class names, signatures, and 11.1.0's own hints for removed
names). The indexes were built from the PyPI wheels pinned by SHA-256:

- bittensor 10.5.0, `0003daae373f821436be256061690f6ded1dd5f0c32539c71c0916dea61c8dbb`,
  MIT (© The Opentensor Foundation, Yuma Rao)
- bittensor 11.1.0, `d84e33169249c56c41b4b43f6b2f4ed80bc2fd98afcb69a3d5844720a4d72b58`,
  Apache-2.0

| Tier | Meaning | Examples |
|---|---|---|
| A | automatic rewrite | `bt.logging.info(msg)` → `logger.info(msg)`; `subtensor.get_current_block()` → `subtensor.block`; a pin that excludes 11 |
| B | task with an exact v11 target | Subtensor and Metagraph members 11.1.0 lacks or changed; moved names; `AsyncSubtensor`; calls 11.1.0 would reject; the `bittensor_wallet` package |
| C | structural: scaffold and tasks | the axon/dendrite/Synapse stack; bittensor's argparse config; `MockSubtensor` |
| U | uncertain: dynamic access | `getattr(bt, name)`; `from bittensor import *` |

Exit codes, for all three commands: `0` nothing (left) to migrate, `1`
migration work found or left (for `apply --scaffold`, also scaffold tasks
left; for `verify --baseline`, also scaffold files missing), `2` (verify
only) verification failed: the migration introduced findings or broke files,
a scaffold file fails the integrity check, a file replaces
`bittensor.http_auth` or (with a baseline) adds a copy of bittensor, or,
without a baseline, a file that mentions bittensor does not compile; `3`
tool or input error (bad
arguments, a missing path, a failed clone, an unclean work tree for
`--write`). A `0` covers only
the files that were analysed: files the scan cannot parse are listed in the
report, not counted.

Mappings come from the bittensor 10.5.0 and 11.1.0 sources and were checked
against the official migration guide (`docs/migration.mdx` in
RaoFoundation/subtensor as of the 11.1.0 release, commit `52d7e7cf`). Where
the two disagree, findings follow the source. Two rows would change behaviour
if followed as written:

- `subnet_exists(netuid)`: the guide's `subnets.subnet(netuid)` reads tempo,
  burn and neuron count without checking that the subnet exists. The scan
  points at the `NetworksAdded` storage item that 10.x read.
- `unstake_all(wallet, netuid, hotkey_ss58)`: 10.x emptied one subnet with a
  price limit; the guide's `bt.UnstakeAll` empties every subnet with none.
  The scan points at `bt.RemoveStake(..., amount_alpha="all")`.

Rows of the guide's method tables whose arguments and results were not
compared with 10.x name the guide's 11.1.0 target (checked to exist) and say
that the guide is the source. The guide's sections on `btcli` commands,
chain behaviour and stricter `Balance` arithmetic describe what happens at
run time, which a static scan cannot see.

Limits:

- Static only. A clean scan means no 10-only usage was found in the code. It
  does not mean the subnet runs on 11.1.0.
- Objects are followed through assignments within one file. A finding on an
  object known only by its variable name (`subtensor`, `metagraph`) is marked
  `"confidence": "name"` in JSON and "matched by name" in Markdown.
- Files the running Python cannot parse, and files over 1 MB, are listed under
  "Files not analysed" rather than scanned. A vendored copy of the SDK (a
  `bittensor/` package inside the target) is skipped and listed.
- Lock files (`uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile.lock`,
  `pylock.toml`) that lock bittensor outside `>=11.1,<12` are reported as
  `B-DEP-LOCK`, with the command that regenerates them: an install from a
  stale lock keeps the old version whatever the pin says.

### `migrate apply`: the automatic tier

`apply` rewrites tier A and nothing else: `bt.logging` calls to a module
logger (`logger = logging.getLogger(__name__)`, with `import logging` added
after the file's leading imports; `success()` and `trace()` become `info()`
and `debug()`), the `bt.logging` import that is then unused,
`get_current_block()` to `.block` on a blocking `Subtensor` the file itself
shows (a constructor call or a type annotation), and, once nothing else is
left to migrate, the bittensor pin in a requirements file or a
`pyproject.toml` requirement string. Without `--write`
it changes nothing and prints the diff; lines that look like keys or seed
phrases are shown as `<redacted>`, and `--diff FILE` writes the exact patch.

Each file's rewrite is proven before it is kept: the new text must compile,
and a rescan of it must show exactly the old findings minus the rewritten ones
(same rules, same messages). Otherwise the file is left as it is and the
report says why, as it does for each finding it does not rewrite, for
example: a client known only by its variable name, a name the file already
uses for something else (`logger`, `logging`), a star import, a `bt.logging`
import that other code still uses, a file that is not UTF-8, a hashed or
tool-generated requirements file, a pin in `setup.py`, `setup.cfg` or a
Poetry table, and the pin while other work remains. Run your formatter afterwards: the import goes after the last
leading import, not in sorted order.

`--write` writes only into a git work tree with nothing uncommitted or
untracked under the target, and only to files git tracks, so the rewrite can
be reviewed with `git diff` and undone with `git checkout`; `--force` writes
anyway. A URL target is never written.

The rewritten calls log through the standard library. Neither bittensor 10
nor 11 configures it (10 sets other loggers' levels but adds no handler, and
11 leaves logging to the application), so INFO and DEBUG messages show only once the
program configures logging where the miner and validator start, e.g.
`logging.basicConfig(level=logging.INFO)`. When `apply` finds no such setup
reachable from the entrypoints, it reports `B-LOG-SETUP`.

### `migrate apply --scaffold`: the Synapse protocol

bittensor 11.1.0 has no axon, dendrite or `Synapse`: a miner serves its own
HTTP endpoint, and every request carries a btauth/1 signature
(`bittensor.http_auth`). `--scaffold` generates that replacement for every
Synapse the repository attaches to an axon (every concrete one when it
attaches none), as three new files beside the module that defines it:

- `<stem>_v11.py`: a pydantic `<Name>Request` (the fields the validator fills)
  and `<Name>Response` (the fields the miner fills) per Synapse. The side comes
  from the code: the miner's forward function assigns the field, `deserialize`
  reads it, the validator passes it to the constructor, or it is required or
  frozen. The imports and module-level definitions the fields need are copied;
  a field whose type cannot be copied (a bittensor type, a name the module
  does not define) is typed `typing.Any`.
- `<stem>_v11_server.py`: a FastAPI router. Each route reads the raw body,
  verifies its signature with `bittensor.http_auth.verify`, checks the caller
  (registered on the subnet and, by default, holding a validator permit), and
  only then parses the body and calls your handler. That is bittensor 10's
  order (the blacklist ran before the body was deserialized) with the
  signature check first. Also `create_app` and `publish_endpoint`, which
  publishes the miner's address with the `ServeAxon` intent.
- `<stem>_v11_client.py`: one `query_<name>` function per Synapse. It signs
  the exact bytes it posts, bound to the receiving miner's hotkey, and returns
  a response or `None` per miner.

What cannot be generated becomes a task in the report, with the file and
line it comes from: each forward function to port into the router's
`Handlers` and each blacklist into `check_caller`; priority functions
(11.1.0 has no priority queue); each dendrite call to replace with
`query_<name>`; `deserialize` and the other Synapse methods, which are not
copied; fields whose side the code does not show; a Synapse's base classes
that are not Synapses and its inner classes (`class Config`), which are not
carried over; streaming Synapses, Synapses no axon serves, and attach
arguments that could not be resolved. Two protocol modules whose files would
land on the same paths (`pkg/__init__.py` and `pkg/pkg.py`) get no scaffold,
and a task each.

A file is offered only if it compiles, scans clean against the 11.1.0 index
and passes the integrity check below. Otherwise the module's three files are
held back and the report says why. The dry run shows the new files as diffs.
`--write` creates them along with the rewrites, under the same clean-tree
rule, and never over an existing file. None of the generated code is run:
whether it serves requests is for the subnet's own tests to show.

### `migrate tasks`: the work left, for people and AI coding tools

```bash
python3 -m auditor migrate tasks path/to/subnet --baseline /tmp/before            # Markdown
python3 -m auditor migrate tasks path/to/subnet --baseline /tmp/before --json
python3 -m auditor migrate tasks path/to/subnet --baseline /tmp/before --out MIGRATION_TASKS.md
```

After `apply`, `tasks` turns everything that is left (the findings `apply`
does not rewrite, and anything `verify` would fail) into a checklist ordered by
phase: the generated models, the server, the client, chain calls,
command-line configuration, logging, retiring the bittensor 10 protocol, and
dependencies last. Each task names the file and line, the code there, what to
do, and the 11.1.0 target with its signature from the committed index. The
list opens with rules for every task (keep every feature, swallow no errors,
leave no bittensor 10 call, use only names 11.1.0 has, keep the generated
routes as generated) and with its acceptance test: `verify --baseline` exits 0
and `tasks` lists nothing. `--out FILE` writes the Markdown and a
`migration_tasks.json` beside it (schema `slra-migrate-tasks/1`) for tools.
It exits 1 while tasks are left and 0 when none are.

Made before `apply`, the list starts with the exact `apply` command to run
first and marks each change it makes as Automatic. A tier-A change `apply`
leaves as it is (for example `get_current_block()` on an object it knows only
by name) is marked By hand, with apply's reason. On fresh copies of eight
public subnet repositories (the subnet template and seven active subnets),
`tasks --baseline` exited 0 or 1 on every one,
without an error, in under 6 seconds each.

### `migrate verify`: is the migration done, and did it break anything?

`verify` rescans the tree and compiles its Python files with the running
Python (`compile`, never run). With `--baseline`, a local copy of the code
before the migration, it also reports:

- findings the migration introduced: more of a (file, rule, message) than
  the baseline had, e.g. an invented call such as
  `subtensor.subnets.metagraf(1)` (the scan checks 11.1.0 code too, one
  level into the client's namespaces, signatures included);
- files the migration changed or added that compiled before and no longer
  do (a file that was already broken does not count);
- imports of a module the migration deleted, such as the retired protocol
  module: they raise when the program starts (an import guarded by
  `except ImportError`, or under `TYPE_CHECKING`, is not counted);
- when the baseline logged through `bt.logging`, whether standard logging is
  configured where the program starts.

Every file `--scaffold` generated (it starts with a `# slra-scaffold/1`
marker) is checked again, with or without a baseline, whatever its size.
`verify` fails (exit 2) when an edit, by hand or by an AI tool, breaks a
security step.

The server file is pinned to what the generator writes. `create_router`, its
routes and `create_app` must be the generated code, compared as syntax trees:
comments, docstrings and line breaks may change, the code may not. Each route
reads the raw body, verifies it with the receiver bound to this miner, checks
the caller with `check_caller`, and only then parses that same body and calls
your handler. Any other statement, decorator, parameter, argument, exception
handler, middleware, dependency, router class or mount is reported at its
line. The file's top level holds imports, the `Handlers` stubs and functions
without decorators, and the names the routes use (`bittensor`,
`JSONResponse`, `check_caller`, the request models, `str`, ...) must be their
imports or definitions. The bodies of `check_caller` (your authorization
rules), `publish_endpoint` and your own helper functions are yours to change.

Every scaffold file, the models included, is read as Python reads it (a BOM
is fine, a coding declaration other than UTF-8 is not) and may not reach
around the routes: no `import *`, no `setattr`, `globals()`, `vars()`,
`exec`, `__dict__`, `sys.modules` or `importlib`, and no assignment to
another module's or object's attributes (`self.x` and `cls.x` in methods are
fine). On the client side, a send of other bytes than were signed fails:
`json=` instead of `content=`, headers not from `sign`, or no receiver.

Deleting the marker line does not skip the check: a file named
`*_v11_server.py` or `*_v11_client.py` is checked anyway, and a marked file
is checked by what it holds, whatever kind its marker claims. With
`--baseline`, verify also knows which scaffold files `--scaffold` generates
for the baseline: each is checked even when renamed or stripped of its
marker. One that is gone is listed as missing, so the verification cannot
pass; a server that lost a route the baseline serves fails. Anywhere in the
repository (tests aside), a file that assigns to `bittensor.http_auth` fails,
and with a baseline so does a new `bittensor` package or `bittensor.py`
module, which would be imported instead of the installed SDK.

The check is a tripwire for edits that hollow the generated code, not a
sandbox. It covers authentication (the signature is verified first; the
client signs what it sends), not authorization: what `check_caller` allows is
up to you. Code outside the scaffold files that wraps or intercepts the app
(a middleware in your own module, a second server) is beyond it, and so is
code written to hide from a reader. The generated route reads the whole body
before it can verify it: limit request sizes in front of the server (a
reverse proxy's body limit).

Without a baseline, every file that mentions bittensor must compile, and
logging is not checked. References that resolve into bittensor's native
extension (`bittensor_core`, e.g. `bittensor.sp_core.Keypair`) are listed as
not checked: the 11.1.0 index cannot see their members. Like the scan,
`verify` is static: a pass means the code matches bittensor 11.1.0's API as
written, not that the subnet runs on it.

On copies of eight public subnet repositories (the subnet template and seven
active subnets), `apply --write --force` rewrote 798 of 1,291 findings in 46
files, and `verify --baseline` found nothing introduced and no file broken in
any of them. With `--scaffold`, the subnet template (one Synapse) and
data-universe (three) each got their three files, every one of which passed
its self-check; the other six define no Synapse the scan finds. `verify` found
no scaffold problem and no missing scaffold file, and caught each hollowing
edit seeded into the template's copy (a 401 branch that serves the request, a
second decorator, a receiver taken from a header, a BOM in front of a
swallowed `AuthError`, a removed route), and listed the deleted server as
missing. In a throwaway environment with bittensor 11.1.0, FastAPI and httpx,
the generated server and client exchanged requests over 127.0.0.1 with test
wallets: a valid request was answered, and unsigned, altered, replayed,
wrongly addressed, unregistered and permit-less requests were refused (15 of
15 cases). Publishing the address on chain was not exercised.

The readiness audit is unchanged: a target directory named `migrate` is still
audited by `python3 -m auditor migrate`.

## Tests

```bash
python3 -m unittest discover -v
```
