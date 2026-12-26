# Subnet Launch Readiness Auditor

**Can your subnet launch on today's chain?** Give the code and the subnet's number, and get GO, LOOK FIRST or
NO-GO, with the line to change. If bittensor 11 is what stands in the way, one command moves the subnet there and keeps
your code: on [nine public subnets](demo-reports/real-subnets.md) it settled 97.4% of what breaks, and it lists the rest by file and line.

```bash
pipx install git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public
subnet-auditor path/to/subnet --netuid N                          # may it launch? reads only, no key, no wallet
subnet-auditor migrate apply path/to/subnet --adapter --write     # to bittensor 11, with your code
subnet-auditor migrate prove path/to/subnet --netuid N            # the same answers from the chain, before and after
```

Nothing to install: [type a subnet's number in the browser](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/), or
[watch the demo](https://youtu.be/4z9DBwQQQ78) of the migration, which takes less than two minutes.

## Before a launch: your code against the live subnet

The code alone looks fine, and so do the chain's settings. Only together do they show this trap: a subnet can ask
validators for a version key. If yours sends a lower one, the chain does not count its weights, and where weights are
taken by commit and reveal **it still answers "success"**. bittensor 10 sends 10005000 when the code names no key;
bittensor 11 sends 0. From the board for our example subnet:

```text
LOOK FIRST: On bittensor 11 this validator's weights would be refused   neurons/validator.py:53
  The call names no version_key. bittensor 10 fills in its own version (10,005,000), bittensor 11
  sends 0, and the subnet asks for 21,706 or higher.
  Next: Pass version_key=21706, or read it from the chain, before you change the package.
```

It also looks at mechanisms, registration, the start, the [20 audit checks](docs/audit.md) and what bittensor 11
breaks. Held against the official local chain, [it was right in 16 of 16 cases](demo-reports/launch-board.md) about
whose weights are counted; in 3 of them the validator had been told that all was well.

## To bittensor 11, with your code

bittensor 11 has no Axon, no Dendrite, no Synapse and no `bt.logging`, and its
`Subtensor` is another one, so code written for bittensor 10 does not run on it. A pin to 10 still
works, but [10.5.0 of June 2026](https://pypi.org/project/bittensor/10.5.0/) is the last release of that line, and
the chain moves on: `announce_coldkey_swap`, which 10.5.0 still offers, is always refused by its current runtime.
On 2026-12-26 we read every public repository that a subnet of the main network names on the chain: 107 use
bittensor, and version 11 breaks something in 78 of them ([census](demo-reports/census.md), in totals, without names).

`migrate apply --adapter` changes import lines and requirements, and in tests the paths
they patch (`patch("bittensor.logging.info")`): nothing else in your files. It adds
the *adapter* to your repository, one file or two, which carries bittensor 10's API
over to bittensor 11.3:

```diff
-import bittensor as bt
+from my_subnet import bittensor_v10 as bt
```

- **The same answers.** 3,915 comparisons with bittensor 10.5.0 on the official
  local chain: reads, every metagraph field, weights, transfers and registrations to
  the last unit of money, signed messages and a whole subnet. Nothing differs but the
  11 known cases that the [report](demo-reports/chain-proof.md) explains
  ([how it works](examples/chain-proof/README.md)).
- **No flag day.** Requests and weights keep bittensor 10's format, so migrated
  and unmigrated miners and validators work together in one subnet.
- **Your files stay yours.** The adapter is plain Python under the MIT licence, with no new service or
  package behind it. It runs on bittensor 10 too: change the imports today, the version later.
- **Check it on your own subnet**, read only and without a wallet:
  `subnet-auditor migrate prove path/to/subnet --netuid N` asks the chain the same
  questions through both versions and compares every answer.

Measured on nine public subnet repositories at pinned commits
([table and method](demo-reports/real-subnets.md)):

| Nine repositories | Keep the code: `--adapter` | To the API of 11: `--scaffold` |
|---|---:|---:|
| Places that bittensor 11 breaks (`migrate scan`) | 2,293 | 2,293 |
| Settled by the command | 2,233 of 2,293 (97.4%) | 1,707 of 2,293 (74.4%) |
| The same without `bt.logging` calls | 528 of 588 (90%) | 2 of 588 |
| Left as tasks for a person or an AI coding tool | 60 | 641 |
| New findings / changed files that no longer compile | 0 / 0 | 0 / 0 |

**What is left, and what it costs.** 32 of the 60 places are in one repository; another had nothing to
move. In the official template 17 are left, all of names that bittensor 10.5.0 had already
dropped. With the adapter, 241 lines in 185 files changed: imports, requirements and, in
tests, the paths that they patch. It also adds one or two files that you now carry, about 12,800 lines
together, most of them bittensor 10.5.0's own code. When this tool ships a fix for them, the same command
puts the new version in place. On the other way, 1,705 of the 1,707 rewrites are `bt.logging`
calls moved to Python's `logging`, and the signed network layer is generated.

A subnet team that made the move by hand changed 90 files in its pull request; from the same
commit, the command changes 40 lines in 35 of them and adds the adapter
([side by side](demo-reports/hand-made-migration.md), and why that is no contest).

The tool is static: it reads the repository, never imports or runs its code, starts no
program that the repository's own git settings name, and needs only Python's standard library. The one exception carries its own name:
`migrate rehearse` runs your own tests, before and after, and compares them.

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
subnet-auditor migrate rehearse /tmp/before                          # your own tests, on 10 and migrated on 11
```

With `--adapter --package` no file is added: [one requirement line](docs/migration.md#apply---adapter-keep-the-code)
installs the adapter.

These last two install something: `prove` the two official SDKs, into a cache folder of its
own, and `rehearse` your requirements. `rehearse` also runs your tests, on two copies, so it is for your
own repository; it names each test that passed before and not after.

A clone needs no installation: `python3 -m auditor` is the same command there. It
also has an example subnet, which this script migrates in both ways, offline:

```bash
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
cd auditor-tool
python3 examples/v10-subnet-demo/run_demo.py
```

The board, the check and the patch also come as a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/): it runs in the
browser tab, for a [subnet's number](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?netuid=13), a public repository's address or a folder on your computer, and sends your files nowhere
([how it works](web/README.md)).

![The web page with the official subnet template: each file that breaks is a strip, each place a mark](web/preview.png)

## Where to look, by judging criterion

| Criterion | Look at |
|---|---|
| Relevance | a launch fails quietly where [code and chain disagree](#before-a-launch-your-code-against-the-live-subnet); code written for bittensor 10 does not run on 11; [a census](demo-reports/census.md) of every subnet that names a public repository: 78 of 107 are affected |
| Practical value | [GO or NO-GO for a subnet's number](#before-a-launch-your-code-against-the-live-subnet), then [one command](#try-it) moves the code; [a team's hand-made migration](demo-reports/hand-made-migration.md) shows the size of the work |
| Technical execution | [3,915 comparisons on a chain](demo-reports/chain-proof.md), [the table of checks](#how-it-was-checked), [the limits](#what-it-does-not-do) |
| Originality | [a board](#before-a-launch-your-code-against-the-live-subnet) that holds code against the live chain, an adapter that lets old and new neurons share a subnet, `prove` against a live chain, and [`rehearse`](docs/migration.md#rehearse) with a repository's own tests |
| Developer experience | one line to install, a dry run by default, a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/) with nothing to install, reports that name file and line |
| Interoperability | [AI coding tools, GitHub Action, code scanning, pre-commit](docs/integrations.md), JSON for the rest; no dependency but Python |

## Two ways to bittensor 11

| | Keep the code | Move to the API of 11 |
|---|---|---|
| Command | `migrate apply --adapter` | `migrate apply --scaffold`, then `migrate tasks` |
| Changes in your files | import lines, patched paths in tests, requirements | logging calls by the tool; chain, network and command line by a person or an AI coding tool |
| Added files | the adapter | request and response models, a server that checks every signature, a signing client |
| Unmigrated miners and validators | work with the migrated ones | do not: bittensor 11 signs requests in another format |
| What is left of bittensor 10 | the adapter | nothing |

The two combine: with the adapter in place, a repository can move to bittensor 11's own API file by
file. The [example subnet](examples/v10-subnet-demo/README.md) goes both ways, step by step, and
[`docs/migration.md`](docs/migration.md) describes every command.

## How it was checked

| What | Result |
|---|---|
| [Chain proof](demo-reports/chain-proof.md): everything twice on the official local chain, with bittensor 10.5.0 and with the adapter on 11.3 | 3,915 comparisons: 3,888 the same, 16 the same error in other words, 11 with a known difference, 0 different, 0 not compared |
| The main network, read only: subnet 1 at block 9,807,205 (2026-12-26), blocking and async client | 1,349 questions, the same answers, 3 of them with a known difference; all 244 metagraph fields the same with each client |
| The example subnet with old and new neurons in one subnet | one miner and one validator on each SDK: the same scores, the same weights on the chain, every miner answers every validator |
| [The official template's own miner and validator](demo-reports/template-trial.md), migrated with one command and started on that local chain | on bittensor 10 and on 11, all in one subnet: the scores, the weights on the chain and the miner's address are as expected on both. No line was changed by hand. As it is, the template does not start on 10.5.0 either: it uses names that only older releases have |
| [The launch board](demo-reports/launch-board.md) on that local chain: four validators, two subnets, two version keys | right in 16 of 16 cases about whose weights are counted |
| The board's own reading of the main network, against bittensor 11.3.16's | 2,920 values of 145 subnets at one block, [0 different](demo-reports/board-check.json) |
| [Rehearsal](examples/rehearsal): the example subnet's own tests, before and after | the same 7 pass, among them real requests between a miner and a validator; without the migration all 7 fail on 11.3 |
| [Real subnets' own tests](demo-reports/real-rehearsals.md), before and after, on throwaway machines | four public repositories: 5,586 tests pass on both; 12 fail after it, all tests of bittensor 10 itself or of its absence, at places that the tool had named. A fifth's tests never load bittensor and show nothing. No team has operated a migrated subnet |
| [Would these checks notice a wrong adapter?](demo-reports/planted-mistakes.md) 200 small mistakes planted at random, one at a time | they noticed 157 of 200; the others are listed with the reason. In [the first run](demo-reports/planted-mistakes-first.md) it was 120 of 200. We added questions, which also found two real mistakes, now fixed, and drew 200 new ones |
| The adapter on Python 3.10, 3.11, 3.12, 3.13 and 3.14: the questions that need no chain | the same answers on each |
| The generated server and client (`--scaffold`) under bittensor 11.3 | 15 of 15 cases as expected: valid requests are answered; unsigned, altered, replayed, wrongly addressed, unregistered and permit-less ones are refused |
| Nine public repositories, both ways | [the table above](demo-reports/real-subnets.md); `examples/real-subnets/measure.py` reproduces it |
| This repository, on every push | on Linux, macOS and Windows: more than 1000 unit tests, the example subnet migrated in both ways, and the installed command, which does the same as a clone (Windows skips the 43 tests that need bittensor's wallet) |

[CI](.github/workflows/chain-proof.yml) repeats the chain proof whenever the adapter
changes and every week, with 11.3.16 and with the newest release of 11.3, because
`pip` installs that one, and asks the main network again with 11.3.16.

An [early warning](.github/workflows/early-warning.yml) repeats it every day with the newest 11.3, on the chain's
newest builds for the development, the test and the main network, and opens an issue when something differs
twice in a row or when a bittensor comes out that the adapter has not been tried with. A change of the chain usually
passes these three in turn, but it can do so within hours: a warning, not a guarantee.

Most of the adapter is bittensor 10.5.0's own code.
`python3 tools/adapter/build.py WHEEL --check` makes it again from the official
wheel and passes only if nothing else is in it but the edits and the part of our
own that stand in [`tools/adapter`](tools/adapter).

## What it does not do

- **The adapter leaves out calls that hardly any published subnet makes**: staking,
  crowdloans, proxies and coldkey swaps. They raise an error that names
  bittensor 11's call, and `migrate scan` keeps listing them.
  Weights, commitments, transfers and registrations are in it.
- **It is not bittensor 10 in every detail.** Some errors have other words, and
  a few odd values differ. All known differences are
  [listed](docs/migration.md#what-is-different-with-the-adapter).
- **A green result is not a running subnet.** `scan`, `apply` and `verify` read
  code; `prove` and the chain proof compare the SDKs, not your program; `rehearse`
  knows only what your tests check. Test on a test network before you switch.
- **No outside team has used it yet.** Your
  [report](.github/ISSUE_TEMPLATE/migration-report.md) would be the first.

## In your AI coding tool

A model that learned bittensor 10 writes calls that bittensor 11 does not have. The installation
above brings a local server for the Model Context Protocol, with which the coding tool looks names up in both
official packages, checks what it wrote and does the migration step by step:

```bash
claude mcp add bittensor-11 -- subnet-auditor-mcp     # Claude Code; others: docs/integrations.md
```

[Setup for other tools, and what the server answers](docs/integrations.md#ai-coding-tools). Without a
server, `subnet-auditor migrate lookup bt.Axon` says the same on the command line.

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
      - uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@cd62d7f294834d5c0165dcb658f629e61df51d48
        with:
          command: migrate-scan   # or audit, migrate-tasks
          fail: "false"           # report without failing the job
```

It writes a report to the job's summary, marks the first findings at their lines, and has
[inputs and outputs](docs/integrations.md#github-action) for a gate, for GitHub's
[code scanning](docs/integrations.md#code-scanning) and for a list of tasks. It is tested on Linux
runners, here and in [another repository](demo-reports/ci-crossrepo-check.md). There is a
[pre-commit hook](docs/integrations.md#pre-commit) as well, which keeps old calls from coming back.

## Launch readiness audit

```bash
subnet-auditor path/to/subnet --threshold 80
```

20 static checks, a score from 0 to 100 with the file and line of each piece of
evidence, and exit codes for CI: 0 passed, 1 below the threshold, 2 a hard fail,
3 a tool or input error. A missing miner or validator entrypoint, or a hardcoded
key, is a hard fail at any score. What each check looks for, and the limits:
[`docs/audit.md`](docs/audit.md).

[Three public subnets](docs/audit.md#on-real-repositories), checked by hand against the code, score 81 to 97.

> Static readiness only; a high score is not a launch guarantee.

## Judge quick reproduction (pinned)

Auditor: `cd62d7f294834d5c0165dcb658f629e61df51d48` in this repository. Public case:
`RaoFoundation/bittensor-subnet-template` at
`539b77c30d60dea236ab1c48a3bde7f495caf516`. Python 3.11 or newer and git; checked
with 3.11.18 and 3.13.18. Nothing is installed, no login is needed, and no code of
the public case is run.

```bash
mkdir slra-judge && cd slra-judge          # two sibling directories
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout cd62d7f294834d5c0165dcb658f629e61df51d48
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
# 85.51, exit=2, hard_fail=true (validator entrypoint missing)
python3 -m auditor ../target --threshold 80 --archived --json; echo "exit=$?"
# 70.11, exit=2, hard_fail=true (its protocol is only an example; the archived flag adds a banner, not points)
```

With a few more minutes, these two install the official SDKs from PyPI into
`~/.cache/slra`. The second needs Linux and Docker:

```bash
python3 -m auditor migrate prove --netuid 1        # reads the main network through both versions
python3 examples/chain-proof/run.py --docker       # the whole chain proof, about ten minutes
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
