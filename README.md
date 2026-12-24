# Subnet Launch Readiness Auditor

**Move a bittensor 10 subnet to bittensor 11 with one command, and keep your code.**

```bash
pipx install git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public
subnet-auditor migrate apply path/to/subnet --adapter --write
```

bittensor 11 has no Axon, no Dendrite, no Synapse and no `bt.logging`, and its
`Subtensor` is another one, so code written for bittensor 10 no longer runs.
The second command changes import lines and requirements, and nothing else in
your files. It adds the *adapter* to your repository, one file or two, which
carries bittensor 10's API over to bittensor 11.3:

```diff
-import bittensor as bt
+from my_subnet import bittensor_v10 as bt
```

- **The same answers.** 3,575 comparisons with bittensor 10.5.0 on the official
  local chain: reads, every metagraph field, weights, commitments, signed messages
  and a whole subnet. Nothing differs but the 11 known cases that the
  [report](demo-reports/chain-proof.md) explains ([how it works](examples/chain-proof/README.md)).
- **No flag day.** Requests and weights keep bittensor 10's format, so migrated
  and unmigrated miners and validators work together in one subnet.
- **Nothing new to depend on.** The files are plain Python, MIT licensed, and
  yours. They run on bittensor 10 too: change the imports today, the version later.
- **Check it on your own subnet**, read only and without a wallet:
  `subnet-auditor migrate prove path/to/subnet --netuid N` asks the chain the same
  questions through both versions and compares every answer.

Measured on nine public subnet repositories at pinned commits
([table and method](demo-reports/real-subnets.md)):

| Nine repositories | Keep the code: `--adapter` | To the API of 11: `--scaffold` |
|---|---:|---:|
| Places that bittensor 11 breaks (`migrate scan`) | 2,294 | 2,294 |
| Settled by the command | 2,218 of 2,294 (96.7%) | 1,706 of 2,294 (74.4%) |
| Left as tasks for a person or an AI coding tool | 76 | 643 |
| New findings / changed files that no longer compile | 0 / 0 | 0 / 0 |

With the adapter, 220 lines in 176 files changed, all of them imports or
requirements. On the other way, 1,705 of the 1,706 rewrites are `bt.logging`
calls moved to Python's `logging`, and the signed network layer is generated.

The tool is static: it reads the repository, never imports or runs its code,
and needs only Python's standard library.

## Try it

It needs git and Python 3.11 or newer. With [uv](https://docs.astral.sh/uv/), one
line shows what bittensor 11 breaks in a public repository and leaves nothing
installed:

```bash
uvx --from git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public subnet-auditor migrate scan https://github.com/RaoFoundation/bittensor-subnet-template
```

For your own subnet install the command, with `pipx install` as above or with
`uv tool install` and the same address:

```bash
subnet-auditor migrate scan path/to/subnet               # what bittensor 11 breaks, line by line
subnet-auditor migrate apply path/to/subnet --adapter    # dry run: prints the diff, writes nothing
```

Then, in a clean git work tree:

```bash
cp -r path/to/subnet /tmp/before                                     # to compare with
subnet-auditor migrate apply path/to/subnet --adapter --write        # review with git diff
subnet-auditor migrate verify path/to/subnet --baseline /tmp/before  # nothing left, nothing added, all compiles
subnet-auditor migrate prove path/to/subnet --netuid N               # the same answers for your subnet
```

`prove` is the one command that installs something: the two official SDKs, from
PyPI, into a cache folder of its own.

A clone needs no installation: `python3 -m auditor` is the same command there. It
also has an example subnet, which this script migrates in both ways, offline:

```bash
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
cd auditor-tool
python3 examples/v10-subnet-demo/run_demo.py
```

## Two ways to bittensor 11

| | Keep the code | Move to the API of 11 |
|---|---|---|
| Command | `migrate apply --adapter` | `migrate apply --scaffold`, then `migrate tasks` |
| Changes in your files | import lines and requirements | logging calls by the tool; chain, network and command line by a person or an AI coding tool |
| Added files | the adapter | request and response models, a server that checks every signature, a signing client |
| Unmigrated miners and validators | work with the migrated ones | do not: bittensor 11 signs requests in another format |
| What is left of bittensor 10 | the adapter | nothing |

The two combine. With the adapter in place, a repository can move to
bittensor 11's own API file by file, and `subtensor.v11` is bittensor 11's
client on the same endpoint. The
[example subnet](examples/v10-subnet-demo/README.md) goes both ways, step by step,
and [`docs/migration.md`](docs/migration.md) describes every command.

## How it was checked

| What | Result |
|---|---|
| [Chain proof](demo-reports/chain-proof.md): everything twice on the official local chain, with bittensor 10.5.0 and with the adapter on 11.3 | 3,575 comparisons: 3,548 the same, 16 the same error in other words, 11 with a known difference, 0 different, 0 not compared |
| The main network, read only: subnet 1 at block 9,782,415 (2026-12-23), blocking and async client | 1,239 questions, the same answers, 3 of them with a known difference; all 244 metagraph fields the same with each client |
| The example subnet with old and new neurons in one subnet | one miner and one validator on each SDK: the same scores, the same weights on the chain, every miner answers every validator |
| The adapter on Python 3.10, 3.11, 3.12, 3.13 and 3.14: the questions that need no chain | the same answers on each |
| The generated server and client (`--scaffold`) under bittensor 11.3 | 15 of 15 cases as expected: valid requests are answered; unsigned, altered, replayed, wrongly addressed, unregistered and permit-less ones are refused |
| Nine public repositories, both ways | [the table above](demo-reports/real-subnets.md); `examples/real-subnets/measure.py` reproduces it |
| This repository, on every push | on Linux, macOS and Windows: more than 1000 unit tests, the example subnet migrated in both ways, and the installed command, which does the same as a clone (43 tests of `prove` are skipped on Windows: bittensor's wallet has no package for it) |

[CI](.github/workflows/chain-proof.yml) repeats the chain proof whenever the adapter
changes and every week, with 11.3.16 and with the newest release of 11.3, because
`pip` installs that one, and asks the main network again with 11.3.16.

Most of the adapter is bittensor 10.5.0's own code.
`python3 tools/adapter/build.py WHEEL --check` makes it again from the official
wheel and passes only if nothing else is in it but the edits and the part of our
own that stand in [`tools/adapter`](tools/adapter).

## What it does not do

- **The adapter leaves out calls that move funds**, and some that hardly any
  published subnet uses: staking, transfers, registration, crowdloans, proxies,
  coldkey swaps, `MockSubtensor`. They raise an error that names bittensor 11's
  call, and `migrate scan` keeps listing them.
- **It is not bittensor 10 in every detail.** Some errors have other words, and
  a few odd values differ. All known differences are
  [listed](docs/migration.md#what-is-different-with-the-adapter).
- **A green result is not a running subnet.** `scan`, `apply` and `verify` read
  code; `prove` and the chain proof compare the SDKs, not your program. Test on
  a test network before you switch.
- **No outside team has used it yet.** Your
  [report](.github/ISSUE_TEMPLATE/migration-report.md) would be the first.

## In CI

### With the GitHub Action

```yaml
jobs:
  readiness:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7
      - uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@6c39dab1d13c4dff6c4b54c64550b36d2aaddb7e
        with:
          command: migrate-scan   # or audit, migrate-tasks
          fail: "false"           # report without failing the job
```

| Input | Default | Meaning |
|---|---|---|
| `command` | `audit` | `audit` (the readiness gate), `migrate-scan` or `migrate-tasks` |
| `path` | `.` | the directory to check, relative to the workspace |
| `threshold` | `80` | `audit` only: the score the gate needs, 0 to 100 |
| `fail` | `true` | `false` reports without failing the step; a tool or input error (exit 3) fails it either way |
| `report` | a new folder in the runner's temp directory | where to write the Markdown report, relative to the workspace |
| `python-version` | `3.12` | the Python the action runs with, from `actions/setup-python`; your job's `python3` stays as it was. Empty uses the runner's `python3` (3.11+) |

Outputs: `exit-code`, `report` (the report's path) and, for `migrate-tasks`,
`json` (the path of `migration_tasks.json`).

- Pin the action to a full commit SHA, as above: a tag or a branch can move.
- The report also goes to the job's step summary (cut at 1 MB). With
  `migrate-scan`, the first 10 findings are annotated on their files (GitHub
  shows at most 10 warnings per step); a notice counts the rest.
- Inputs reach the action's script only as environment variables, never as
  shell text, and its code runs from the action's own folder, outside your
  checkout.
- It needs a Linux or macOS runner; only Linux runners are tested, by this
  repository's own CI and by a workflow in
  [another repository](demo-reports/ci-crossrepo-check.md).

[`examples/github-action.yml`](examples/github-action.yml) does the same without
the action ([how it works](docs/audit.md#a-copied-workflow)).

## Launch readiness audit

```bash
subnet-auditor path/to/subnet --threshold 80
```

20 static checks, a score from 0 to 100 with the file and line of each piece of
evidence, and exit codes for CI: 0 passed, 1 below the threshold, 2 a hard fail,
3 a tool or input error. A missing miner or validator entrypoint, or a hardcoded
key, is a hard fail at any score. Programs are found by their name and by what
starts them: scripts, pm2 and compose files, console commands, the documentation.
What each check looks for, the entrypoint layouts and the limits:
[`docs/audit.md`](docs/audit.md).

We ran it on real public repositories at pinned commits and compared every
verdict below with the code by hand:

| Repository | Score | Did not pass |
|---|---:|---|
| BitMind-AI/bitmind-subnet (SN34) | 97.22 | a `.gitignore` pattern that Git does not expand |
| taoshidev/vanta-network (SN8) | 92.46 | wallets in `.gitignore`, 2 of 187 links |
| macrocosm-os/data-universe (SN13) | 81.34 | CI, wallets in `.gitignore`, 1 of 107 links |

These are our own runs, not reviews that the teams asked for. An earlier version
gave wrong hard fails on 10 of 30 repositories; [the report](demo-reports/real-audits.md)
says what was wrong and what the audit still cannot tell.

> Static readiness only; a high score is not a launch guarantee.

## Judge quick reproduction (pinned)

Auditor: `6c39dab1d13c4dff6c4b54c64550b36d2aaddb7e` in this repository. Public case:
`RaoFoundation/bittensor-subnet-template` at
`539b77c30d60dea236ab1c48a3bde7f495caf516`. Python 3.11 or newer and git; checked
with 3.11.18 and 3.13.18. Nothing is installed, no login is needed, and no code of
the public case is run.

```bash
mkdir slra-judge && cd slra-judge          # two sibling directories
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout 6c39dab1d13c4dff6c4b54c64550b36d2aaddb7e
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
cd auditor-tool
python3 -m unittest discover               # more than 1000 tests, about a minute; ends with: OK

# 1. bittensor 11 migration
python3 examples/v10-subnet-demo/run_demo.py
# 9 steps; ends with: All 9 steps as expected.
python3 examples/v10-subnet-demo/run_demo.py --target ../target --report-dir ../rao-migration
# 5 steps; ends with: All 5 steps as expected. (../target itself is not changed)

# 2. launch readiness audit
python3 -m auditor examples/fixtures/complete --threshold 80 --json; echo "exit=$?"
# 97.22, exit=0, hard_fail=false
python3 -m auditor examples/fixtures/below --threshold 80 --json; echo "exit=$?"
# 75.00, exit=1, hard_fail=false
python3 -m auditor examples/fixtures/missing-validator --threshold 80 --json; echo "exit=$?"
# 87.82, exit=2, hard_fail=true (validator entrypoint missing)
python3 -m auditor ../target --threshold 80 --archived --json; echo "exit=$?"
# 79.37, exit=1, hard_fail=false (archived banner; score unchanged by the flag)
```

With a few more minutes, these two install the official SDKs from PyPI into
`~/.cache/slra`. The second needs Linux and Docker:

```bash
python3 -m auditor migrate prove --netuid 1        # reads the main network through both versions
python3 examples/chain-proof/run.py --docker       # the whole chain proof, about five minutes
```

The reports of the public case are in [`demo-reports/`](demo-reports/README.md).
The Checkpoint 2 prototype is commit `db313f33597e89c271ee66e3d1ffeb721f207efe`.

## Hackathon disclosure

Built for the **2026 Bittensor Global Hackathon** (Track 2: Developer Tools &
Infrastructure), as a new project: its history starts on 2026-12-16. This public
repository is a snapshot of the development repository. Third-party material:

- the adapter ([`auditor/migrate/adapter`](auditor/migrate/adapter)): most of it
  comes from bittensor 10.5.0 (MIT, © The Opentensor Foundation, Yuma Rao), whose
  licence text it carries;
- the API indexes of bittensor 10.5.0 (MIT) and 11.3.16 (Apache-2.0): names,
  signatures and hints read from the official wheels;
- lines of the MIT-licensed subnet template that the demo reports quote.

## Tests and licence

```bash
python3 -m unittest discover -v
```

CI also runs a self-audit that must fail for the right reasons (this repository
is no subnet), the fixtures' gates and the action itself. MIT licensed, see
[`LICENSE`](LICENSE).
