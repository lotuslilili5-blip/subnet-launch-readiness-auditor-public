# The launch readiness audit

Before starting a subnet, a maintainer can review a snapshot for miner and
validator entry evidence, protocol definitions and tests. A missing role blocks
the gate even above the chosen threshold. Use the cited file and line to inspect
a finding, fix it and run the audit again at the same threshold. Follow up with
runtime tests and monitoring for live behaviour.

> Static readiness only; a high score is not a launch guarantee. No check here
> proves that a subnet runs correctly on a test network or the main network.

## Usage

[One line](../README.md#try-it) installs the command; in a clone of this repository
`python3 -m auditor` is the same one. It needs Python 3.11 or newer. Auditing a
local path needs no network, a GitHub URL needs network access and git. Use a fixed
local checkout to reproduce a specific revision.

```bash
subnet-auditor path/to/subnet
subnet-auditor path/to/subnet --json
subnet-auditor path/to/subnet --threshold 80 --output report.md
subnet-auditor path/to/archived-repo --archived
# Nonstandard shared entrypoint, named explicitly:
subnet-auditor path/to/subnet --entrypoint scripts/cli.py
# Separate role entries (optionally PATH:FUNC):
subnet-auditor path/to/subnet \
  --miner-entrypoint miners/cli/upload.py:upload \
  --validator-entrypoint validator/scoring/weights.py
# https GitHub URL (shallow clone to a temp dir, cleaned up after):
subnet-auditor https://github.com/<owner>/<repo>
```

Only plain `https://github.com/<owner>/<repo>` URLs are accepted; URLs with
embedded credentials, other schemes or other hosts are refused. A target
directory named `migrate` is still audited by `subnet-auditor migrate`.

**Exit codes.** `0` gate passed. `1` below the threshold. `2` a hard fail:
hardcoded key material outside tests, fixtures and documentation, or no evidence
of a miner or validator entrypoint. `3` a tool or input error (an invalid path or
URL): no report is produced, so CI can never take it for a hard fail.

**The score** is `points / 90 x 100`: Docs 25, Structure 25, Tests/CI 20 and
Security 20. Each category averages its checks (pass 1, warn 0.5, fail 0),
multiplies by its weight and rounds to two decimals. The activity hint is not
scored. A hard fail takes precedence over the score. The default threshold is 70;
the example gate, the fixtures and the public demo use 80. Compare runs at the
same threshold and revision.

**In the JSON**, check `percent`, `exit_code`, `hard_fail` and
`hard_fail_reasons`.

## The 20 checks

README, setup, miner and validator documentation, versioned dependencies,
LICENSE, links, miner and validator entrypoint evidence (by syntax tree, in
reachable code only), protocol, reward logic, tests, CI, mechanism
documentation, anti-gaming, `set_weights`, the deployment's NetUID, hardcoded
keys, `.gitignore` coverage of wallets, and an activity hint.

Matches carry file and line numbers. For absence or summary evidence (a missing
file, a count over the repository, a CI file with no test command) the line number
is only a location hint: it may be 0 or 1 and does not point at the defect.
Command evidence omits raw input and external link destinations.

**Keys.** The key check covers the text of the selected files. It reports skipped
reads and cannot certify that there are no secrets. Key material found only in test
code (`tests/`, `test_*.py`, Rust code after `#[cfg(test)]`), fixtures (`fixtures/`,
`testdata/`) or documentation (`docs/`, `.md`/`.rst`) is a warning to review by hand,
because published test vectors and example configs live there. Key material
anywhere else is a hard fail, and the report lists both kinds.

**Documentation.** README miner and validator documentation passes only with a
documented run command (a code block, or a command line under a role or run
heading); a heading, a line of a directory tree or a mention in prose is a warning.
Relative links are checked for existence on disk (missing ones warn); external links
are never fetched.

**Protocol.** The check accepts the old Synapse, btauth and HTTP surface and its
newer equivalents: wire-format definitions (dataclass message types,
`parse_*`/`format_*` codecs) in `protocol.py` or modules directly under a
`protocol/` package, and signed requests. Those are imports of
`bittensor.http_auth` or calls to `http_auth.sign`/`http_auth.verify` (btauth/1), or a
non-stub function that calls `.sign(...)` and builds request headers naming both a
signature and the signing hotkey (for example `X-Signature`/`X-Hotkey` or Epistula's
`Epistula-Request-Signature`/`Epistula-Signed-By`). Header names, comments or a
signing call alone do not count.

**Archived repositories.** An offline audit cannot tell whether a repository is
archived on its host. Pass `--archived` when you know it: the report puts a
maintenance-risk banner first (Markdown) and sets `archive_status: "archived"` with
its source (JSON). Without the flag `archive_status` is `"unknown"`, never inferred as
maintained. It does not change the score: structure and maintenance risk are reported
separately.

## Entrypoint layouts

`miner.py`/`validator.py` (also plural `miners.py`/`validators.py`, `run_*`,
`start_*`, a package's `__main__`) are found in the root, `neurons/`, `scripts/`, a
Python package or `src/`, along with shared dispatchers such as `scripts/neuron.py` or
`scripts/cli.py` that take a `miner` or `validator` subcommand. A top-level role
directory (`miner/`, `miners/`, `validator/`, `validators/`) also counts when it holds
`main.py`, `__main__.py`, `run.py`, `app.py`, `asgi.py`, `wsgi.py` or `server.py`, with or
without `__init__.py`. A module-level `app = <call>` served by uvicorn counts as an
entry, and so does a module-level object built by a call that the `__main__` guard uses
(`app = factory_app()` then `uvicorn.run(app)`).

Evidence must be reachable from the actual entry. An empty `main` (only `pass`, a
docstring or `raise NotImplementedError`) never passes, an uncalled helper whose name
contains `protocol` is not evidence, and a shared dispatcher must prove each role in
reachable code (an argparse choice or `add_parser`, a role comparison, or a Miner or
Validator handler that is referenced): a docstring or a usage line in the README alone does
not prove dispatch.

The auditor also recognizes a literal handler table called via `routes[role](...)` or
`routes.get(role)(...)`, literal `match role` cases, and `if role in ("miner",)` branches.
Both roles must share a selector in one reachable scope. Supported selectors include
`role`, `args.role`, `command`, `subcommand`, `cmd`, `mode` and `sys.argv[1]`. These forms need
calls to non-empty functions defined in the same file: a table on its own, a lookup without a
call or an unused helper provides no evidence. Dispatch nested in `try`/`except`, `with` or a
plain `if` block is recognized; plainly dead branches (`if False:`, `if 1 == 2:`) are not. Check
dynamic tables, imported callbacks and guarded patterns by hand.

Layouts that the filename rules cannot see can be named with `--entrypoint scripts/cli.py` (one
file that dispatches both roles), with `--miner-entrypoint PATH[:FUNC]` and
`--validator-entrypoint PATH[:FUNC]` (separate files, optionally naming the entry function such as
a click group), or declared in `pyproject.toml` `[project.scripts]` (the target function is then
the entry). For a monorepo, audit each subnet subproject by passing its path directly (e.g.
`subnet-auditor apps/my-subnet`). Automatic entry discovery skips subprojects with their own
`pyproject.toml`; other checks can still span a whole tree. Python package `__main__.py` files can
be shared dispatchers. Dynamic registration may lack static evidence: check it by hand before
interpreting a hard fail.

When no Python entry candidate exists, and the repository is mainly Go, Rust, Java, Kotlin, C# or
C++ with a native `main`, the entrypoint checks warn (static evidence for code that is not Python is
not supported) instead of failing hard. A Python subnet with a few native helpers still fails hard.

## Offline fixtures

Three targets without credentials ship in `examples/fixtures/`. They are static inputs: do not
install their requirements or run their neuron scripts. The last two commands are meant to return a
nonzero status.

```bash
python3 -m auditor examples/fixtures/complete --threshold 80
# 97.22/100, exit 0, hard_fail=false
python3 -m auditor examples/fixtures/below --threshold 80 --json
# 75.00/100, exit 1, hard_fail=false (no tests, no CI)
python3 -m auditor examples/fixtures/missing-validator --threshold 80 --json
# 89.81/100, exit 2, hard_fail=true (validator entrypoint missing,
# even though the score is above the threshold)
```

## In CI

The [GitHub Action](../README.md#with-the-github-action) is the short way. This repository's own
`.github/workflows/readiness.yml` runs the tests, a report-only self-audit at 70 (this tool has no
subnet roles, so it must fail for exactly that reason), and the three fixture gates at 80. On Linux,
macOS and Windows it also installs the command and compares it with the clone.

### A copied workflow

[`examples/github-action.yml`](../examples/github-action.yml) does the same without the action, at 80. It
pins the auditor to a full commit SHA, grants the job only `permissions: contents: read`, and needs no
extra token. A copy of it has run in another repository's workflow:
[`demo-reports/ci-crossrepo-check.md`](../demo-reports/ci-crossrepo-check.md).

It checks the target out to `target/` and this auditor to the sibling `auditor-tool/`, then audits
`../target` and writes the report outside both checkouts. Never clone the auditor inside the target and
audit `.`: the auditor's own tests would be counted as the target's evidence. As a second line of
defence the auditor also excludes any nested directory named `auditor-tool` from the target scan
(trade-off: a target directory of that name is skipped; rename it or audit it as the root path). The
workflow checks that the report exists before it trusts the gate's verdict, and uploads it with
`if: always()`.

## The public demo

The reports of the archived subnet template are in [`demo-reports/`](../demo-reports/README.md). Its CI
warning cites only `.circleci/config.yml:1`. That the `build` job (lines 126 to 128) installs the package
and stores test results without running pytest comes from a review by hand, not from the tool.
