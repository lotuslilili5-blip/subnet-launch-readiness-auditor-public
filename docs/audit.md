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
local checkout to reproduce a specific revision. Nothing of the target is run, nor a program that its
own `.git/config` names.

```bash
subnet-auditor path/to/subnet
subnet-auditor path/to/subnet --json
subnet-auditor path/to/subnet --threshold 80 --output report.md
subnet-auditor path/to/subnet --lines                    # file:line:column, as linters print it
subnet-auditor path/to/subnet --sarif readiness.sarif    # for GitHub's code scanning
subnet-auditor path/to/archived-repo --archived
# Nonstandard shared entrypoint, named explicitly:
subnet-auditor path/to/subnet --entrypoint scripts/cli.py
# Separate role entries (optionally PATH:FUNC):
subnet-auditor path/to/subnet \
  --miner-entrypoint miners/cli/upload.py:upload \
  --validator-entrypoint validator/scoring/weights.py
# This repository holds no miner program, by design:
subnet-auditor path/to/subnet --miner-entrypoint none
# https GitHub URL (shallow clone to a temp dir, cleaned up after):
subnet-auditor https://github.com/<owner>/<repo>
```

Only plain `https://github.com/<owner>/<repo>` URLs are accepted; URLs with
embedded credentials, other schemes or other hosts are refused. A target
directory named `migrate` is still audited by `subnet-auditor migrate`.

### Code and chain together

```bash
subnet-auditor path/to/subnet --netuid 13       # the code against the live settings of subnet 13
subnet-auditor --netuid 13                      # the same for the repository that the chain names
subnet-auditor path/to/subnet --netuid 13 --network test --json
```

With `--netuid` the report is a board: GO, LOOK FIRST or NO-GO, with what stops the launch first. It reads the
subnet's settings from a public node, all at one finalized block, and holds the code against them. It needs no keys
and no bittensor, and sends nothing to the chain but questions.

| Point | What is held against what |
|---|---|
| version key | the key that each call in the code sends with its weights, against the one that the subnet asks for. With a lower key the chain drops the weights, and on a subnet that takes them by commit and reveal **nobody is told**: the commit succeeds. Where the code leaves the key out, bittensor 10 sends its own version and bittensor 11 sends 0, so changing the package alone can silence a validator |
| mechanisms | the mechanisms that the code sets weights for, against those that the subnet has |
| start | whether the subnet is started and its emission switched on |
| registration | whether it is open, the price, the places that are taken, how long a new neuron is safe |
| pay | whose scores decide now what the miners are paid: the owner's validator, another account, or several together ([more](validators.md)) |
| repository | the one that the chain names, against the one that is checked |
| audit | a hard fail of the 20 checks below stops the launch; a low score is something to look at |
| package | the places that bittensor 11 breaks, and how many neurons of this subnet were served with bittensor 10 or older |

The key is worked out from constants, version texts, settings with a default, and arguments that are followed to their
callers. What cannot be worked out is said to be unknown and is never shown as passed.

**Is the board right?** On the official local chain it said 16 times of 16 beforehand whose weights would be counted;
in 3 of them the validator had been told "success" and its weights were lost
([report](../demo-reports/launch-board.md)). Its own reader gives the same values as bittensor 11.3.16 for every
subnet of the main network at one block ([data](../demo-reports/board-check.json)). Both run again every week.

**Its exit codes.** `2` for NO-GO, `1` where only the audit's score is below the threshold, `0` otherwise. A chain
that does not answer is an error, `3`, without a verdict.

**Exit codes.** `0` gate passed. `1` below the threshold. `2` a hard fail:
hardcoded key material outside tests, fixtures and documentation, or no evidence
of a miner or validator entrypoint and no sign of one that this tool cannot read
([below](#entrypoint-layouts)). `3` a tool or input error (an invalid path or
URL): no report is produced, so CI can never take it for a hard fail.

**The score** is `points / 90 x 100`: Docs 25, Structure 25, Tests/CI 20 and
Security 20. Each category averages its checks (pass 1, warn 0.5, fail 0),
multiplies by its weight and rounds to two decimals. The activity hint is not
scored. A hard fail takes precedence over the score. The default threshold is 80
everywhere: on the command line, in the GitHub Action, the commit hook, the web page and the
server for AI coding tools (it was 70 in some of them until version 0.8). Compare runs at the same
threshold and revision.

**In the JSON**, check `percent`, `exit_code`, `hard_fail` and
`hard_fail_reasons`.

## The 20 checks

Every check passes, warns or fails. A warning means that something is there which
a person should look at: a weaker sign, or code that this tool cannot read. Go,
Rust, JavaScript and other code is counted, not analysed: where a repository is
mainly written in one of them, the checks of the code warn and say so.

| Check | What passes |
|---|---|
| README description | a paragraph that says what the subnet is |
| README setup, miner, validator | a command that installs the repository or runs the role, in the README or in a document that it leads to |
| Dependencies | every declared requirement carries a version, itself or in a lock file |
| Licence | a licence file with a licence's text; a licence that is only named warns |
| Links | relative links in the documentation lead to files that exist |
| Miner and validator entrypoint | a program for the role that reaches the network ([layouts](#entrypoint-layouts)) |
| Protocol | code that defines how miners and validators talk to each other |
| Reward logic | a function that calculates scores or weights |
| Tests | tests with an assertion; vendored and always skipped ones do not count |
| CI | a workflow that starts a test program, directly or through a script, a make target or a tool such as `uv run` |
| Mechanism docs | a document or section that explains scores or rewards |
| Anti-gaming | code that looks for cheating or decides by it |
| `set_weights` | a call that sets weights, of bittensor 10 or 11 |
| NetUID | a number or an environment variable for the subnet's NetUID |
| Hardcoded keys | no key material in the scanned text |
| `.gitignore` | Git would ignore the coldkeys and hotkeys of a wallet folder |
| Activity | a hint, not scored: the age of the last commit |

Matches carry file and line numbers. For absence or summary evidence (a missing
file, a count over the repository, a CI file with no test command) the line number
is only a location hint: it may be 0 or 1 and does not point at the defect.
Command evidence omits raw input and external link destinations.

**Keys.** The key check covers the text of the selected files. It reports skipped
reads and cannot certify that there are no secrets. Key material found only in test
code (`tests/`, `test_*.py`, Rust code after `#[cfg(test)]`), fixtures (`fixtures/`,
`testdata/`) or documentation (`docs/`, `.md`/`.rst`) is a warning to review by hand,
because published test vectors and example configs live there. The published
development keys (`//Alice` and the like) and test phrases are only counted there; in code that
runs they are a warning, because they leak nothing but anyone can sign with them. Other key material
anywhere else is a hard fail, and the report lists both kinds, without the value.

**Documentation.** A command counts by what it does. One that only configures,
registers or checks a miner does not run it, and installing `pip` or `pm2` does not
set up a subnet. A document that shows the command but that the README does not
lead to is a warning, and so is a command for a file that is not there. External links
are never fetched.

**Dependencies.** `requirements*.txt` with what they include, `pyproject.toml`,
`setup.py`, `setup.cfg` and `Pipfile` are read. A lock file settles the versions for
the project beside it, but not for a `requirements.txt`, which `pip` reads alone. A Git
branch is no version; a tag or a commit is one.

**Protocol.** The clearest evidence is shown: a Synapse class, message types or
codecs in a protocol module, requests signed with the hotkey (`bittensor.http_auth`,
or a function that signs and builds headers with a signature and the hotkey),
commitments on the chain, a service's routes, or an API schema. Header names, comments,
a health page or a client of somebody else's service do not count.

**The official template's example.** Its `Dummy` protocol, a number that the miner doubles, and the reward
for the right double are not a subnet. While they are all there is, the protocol check is a hard fail and
the reward check fails.

**Reward logic.** A function that nothing in the repository uses, tests aside, is a warning. The name and the
use are what is seen: whether the scores are right is not.

**Mechanism and anti-gaming.** "Writing your own incentive mechanism" explains no
mechanism, and "rate limit" or "duplicate" in a log is no control. Anti-gaming is judged
by the names of functions, classes, conditions and errors: it shows that a control exists,
not that it works.

**`.gitignore`** is read by Git's own rules. `~/.bittensor/` does nothing there, because
Git does not expand `~`: that is a warning.

**Archived repositories.** An offline audit cannot tell whether a repository is
archived on its host. Pass `--archived` when you know it: the report puts a
maintenance-risk banner first (Markdown) and sets `archive_status: "archived"` with
its source (JSON). Without the flag `archive_status` is `"unknown"`, never inferred as
maintained. It does not change the score: structure and maintenance risk are reported
separately.

## Entrypoint layouts

A program is found in three ways:

1. **By its name.** `miner.py`/`validator.py` (also `miners.py`, `run_miner.py`,
   `start_miner.py`, `miner_main.py`) in the root, `neurons/`, `scripts/`, a Python package or
   `src/`; a role folder (`miner/`, `validators/`) with `main.py`, `run.py`, `cli.py`, `app.py`,
   `server.py`, `service.py` or `__main__.py`, also one with its own `pyproject.toml`; and a
   console command of `pyproject.toml` that is named after the role.
2. **By the command that starts it.** Shell scripts, pm2 files, compose files, Dockerfiles,
   systemd and supervisor units, Procfiles, Makefiles, justfiles, Taskfiles and the commands
   in the documentation are read as text, never run. A start that names the role leads to the
   Python file behind it, whatever that file is called.
3. **As a shared dispatcher.** `neuron.py`, `cli.py`, `main.py` or `app.py` that takes `miner` or
   `validator` as a subcommand: argparse, click, typer, a comparison, `match` or a table of
   handlers. Each role has to be proved in reachable code; a docstring or a usage line is no proof.

**What a pass needs.** From the entry (a `main`, a `__main__` guard, a served app, a command's
function), reachable code has to use a wallet, the metagraph, an axon or dendrite, the
protocol or the rewards. An empty `main`, an unused helper with a promising name or a dead branch
(`if False:`) never passes. A program that at its start imports a file of a package in this repository, which
is not there and which no requirement brings, is a warning: a clone alone cannot start it.

**What is a warning, not a hard fail.** The report says what was seen and what to look at, when

- a command starts the role, but its program is an image, a binary or another tool's target;
- the program is native code (Go, Rust and so on), or it cannot be read far enough here;
- the documentation says that the role lives in another repository, or that miners hand in an
  agent, a model or code instead of running a neuron;
- only a heading ties a command to the role, or a program that nothing names sets the weights;
- whoever runs the audit says so, with `--miner-entrypoint none` or `--validator-entrypoint none`.

**What stays a hard fail.** No sign at all, a program named after the role that is empty or has
nothing to do with the subnet, or a documented file that does not exist. The report then says
where it looked.

A program that these rules cannot see can be named: `--entrypoint scripts/cli.py` for one file that
dispatches both roles, `--miner-entrypoint PATH[:FUNC]` and `--validator-entrypoint PATH[:FUNC]` for
separate files, optionally with the entry function. In a repository with several subnets, audit
each one by its own path (e.g. `subnet-auditor apps/my-subnet`): checks other than these two span the
whole tree. Imported callbacks and tables built at run time may leave no static evidence: check
by hand before you read a hard fail as a missing program.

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
# 85.51/100, exit 2, hard_fail=true (validator entrypoint missing,
# even though the score is above the threshold)
```

## In CI

The [GitHub Action](integrations.md#github-action) is the short way. This repository's own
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

## On real repositories

We ran it on real public repositories at pinned commits and compared every
verdict below with the code by hand:

| Repository | Score | Did not pass |
|---|---:|---|
| BitMind-AI/bitmind-subnet (SN34) | 97.22 | a `.gitignore` pattern that Git does not expand |
| taoshidev/vanta-network (SN8) | 92.46 | wallets in `.gitignore`, 2 of 187 links |
| macrocosm-os/data-universe (SN13) | 81.34 | CI, wallets in `.gitignore`, 1 of 107 links |

These are our own runs, not reviews that the teams asked for. An earlier version
gave wrong hard fails on 10 of 30 repositories; [the report](../demo-reports/real-audits.md)
says what was wrong and what the audit still cannot tell.

## The public demo

The reports of the archived subnet template are in [`demo-reports/`](../demo-reports/README.md). Its CI
warning cites only `.circleci/config.yml:1`. That the `build` job (lines 126 to 128) installs the package
and stores test results without running pytest comes from a review by hand, not from the tool.
