# Demo reports

| Report | What it shows |
|---|---|
| [held-back.md](held-back.md) / [.json](held-back.json) | Which part of the miners' rewards every subnet held back, every twelve hours of 90 days, and how often no commit came before a step up. Totals only ([how it works](../examples/held-back/README.md)) |
| [ledger-check.json](ledger-check.json) | What the tool says is burned and recycled, against what the chain has booked, on every subnet that can be compared ([how it works](../docs/updates.md#checked-against-the-chains-own-books)) |
| [score-check.json](score-check.json) | The miners' pay, worked out from the validators' scores, against what the chain wrote down, on every subnet ([how it works](../docs/validators.md#is-it-right)) |
| [owner-check.json](owner-check.json) | Who could take each subnet over, as the tool works it out, against the node's own answer, on every subnet ([how it works](../docs/validators.md#who-could-take-over-the-subnet)) |
| [rule-check.json](rule-check.json) | Each rule of every subnet as the tool reads it, against the node's own list ([how it works](../docs/rules.md#is-it-right)) |
| [newcomers.json](newcomers.json) | What became of the miners who took a place on any subnet in 30 days, in totals ([what that shows](../docs/newcomers.md#all-subnets-together)). [`tools/totals.py`](../tools/totals.py) adds them up from the data of the public page |
| [join.json](join.json) | How many of those who took a place earned back what it had cost, and how many have lost it since, in totals ([what that shows](../docs/join.md#all-subnets-together)), made in the same way |
| [payback-check.json](payback-check.json) | Who earned a place back, as the tool judges it from samples, against the chain's own record of every payout in 30 days, on fourteen subnets ([how it works](../docs/join.md#is-it-right)) |
| [newcomer-check.json](newcomer-check.json) | When each place of every subnet was taken, by whom, and what it is paid, as the tool reads it, against the node's own list ([how it works](../docs/newcomers.md#is-it-right)) |
| [owner-changes.json](owner-changes.json) | Each change of a subnet's owner in 90 days, the block, and whether the tool would have told it at the block before ([what that shows](../docs/validators.md#who-could-take-over-the-subnet)) |
| [left-out-calls.json](left-out-calls.json) | How often 107 public subnet repositories make a call that the adapter does not carry |
| [update-exam.md](update-exam.md) / [.json](update-exam.json) | Three blind exams for the update leaflet: what it missed, and what it said wrongly |
| [chain-proof.md](chain-proof.md) / [.json](chain-proof.json) | The adapter against bittensor 10.5.0 on the official local chain: every read, write and message twice, compared ([how it works](../examples/chain-proof/README.md)) |
| [planted-mistakes.md](planted-mistakes.md) / [.json](planted-mistakes.json) | Would the checks notice a wrong adapter? 200 small mistakes planted at random, one at a time, and every one that nobody noticed ([how it works](../examples/planted-mistakes/README.md)); [the first run](planted-mistakes-first.md) / [.json](planted-mistakes-first.json), before we asked more questions |
| [real-subnets.md](real-subnets.md) / [.json](real-subnets.json) | Nine public subnet repositories at pinned commits, migrated in both ways, with the counts of each. `python3 examples/real-subnets/measure.py WORKDIR` fetches the same commits and reproduces them |
| [census.md](census.md) / [.json](census.json) | Every subnet of the main network: how many public repositories bittensor 11 breaks, and how much of that one command settles. Totals only ([how it works](../examples/census/README.md)) |
| [real-rehearsals.md](real-rehearsals.md) | The own tests of public subnet repositories, on bittensor 10 and migrated on 11.3, with every failure ([data](real-rehearsals.json)) |
| [v11-migration-rao-template-539b77c.md](v11-migration-rao-template-539b77c.md) | The archived subnet template, migrated in both ways: every command's own report |
| [template-trial.md](template-trial.md) / [.json](template-trial.json) | The same template, migrated and started: its own miner and validator on a local chain, on bittensor 10 and on 11.3 ([how it works](../examples/template-trial/README.md), [the run](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/actions/runs/51952935535)) |
| [launch-board.md](launch-board.md) / [.json](launch-board.json) | The launch board (`--netuid`) held against the official local chain: whose weights it said would be lost, and whose were ([how it works](../examples/launch-board/README.md)) |
| [board-check.json](board-check.json) | The board's own reading of every subnet of the main network, compared with bittensor 11's at one block |
| [hand-made-migration.md](hand-made-migration.md) | A real team's own migration to bittensor 11, beside what the command changes from the same commit |
| [real-audits.md](real-audits.md) | The launch readiness audit of three real subnet repositories, and how often it was wrong on 30 |
| [rao-template-539b77c-audit.md](rao-template-539b77c-audit.md) / [.json](rao-template-539b77c-audit.json) | The launch readiness audit of the same template, described below |
| [ci-crossrepo-check.md](ci-crossrepo-check.md) | The GitHub Action, and a copy of `examples/github-action.yml`, used from another repository |
| [historical/](historical/README.md) | Reports of an early revision. They are not current results and have not been re-verified |

An example subnet, migrated to the end in both ways, is in
[examples/v10-subnet-demo](../examples/v10-subnet-demo/README.md).

## Readiness audit of the archived template

| Item | Value |
|---|---|
| Auditor | this repository, at the commit that the [README's judge section](../README.md#judge-quick-reproduction-pinned) names |
| Target | `RaoFoundation/bittensor-subnet-template` @ `539b77c30d60dea236ab1c48a3bde7f495caf516` (last commit adds the deprecation and archive notice) |
| Threshold | 80, with `--archived` |
| Score | **70.11/100** (63.10/90): @@ |
| Exit code | **2** (a hard fail) |
| `hard_fail` | **true**: the protocol is still the template's example, a number that the miner doubles |

The report was made on 2026-12-26. Python 3.11.18 and 3.13.18 give the same one.

### Re-run

Use two sibling directories, as in the README's judge section:

```bash
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout 9fb09be4b22714d937e455797d41b00eb3ee3813
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
cd auditor-tool
python3 -m auditor ../target --threshold 80 --archived; echo "exit=$?"
# 70.11/100, exit=2
python3 -m auditor ../target --threshold 80 --archived --json
# "percent": 70.11, "exit_code": 2, "hard_fail": true
```

The only line that changes from day to day is the unscored Activity hint
(`Git HEAD is N days old`). It does not affect the score or the gate.

### What this does and does not show

- **Static only.** No code from the target was installed or executed. The
  result says nothing about SDK compatibility, testnet/mainnet behaviour or
  launch safety.
- **Archive status is supplied by the caller.** `--archived` is
  caller-supplied metadata (the target's last commit announces the archive). The
  auditor cannot detect it offline. It adds the maintenance-risk banner and
  does not change the score.
- **Example finding, with its exact scope.** The CI check warns *"CI exists but
  a supported test command was not identified"* and cites only
  `.circleci/config.yml:1`. That line number is a file-level location hint, not
  the defect line. A manual review of the pinned source found that the `build`
  job installs the package (`pip install -e .`, line 126) and stores test
  results (`store_test_results`, line 128) but never runs pytest. Lines 126–128
  come from that manual review; the auditor did not locate them. Whether
  CircleCI still runs on the archived repository was not checked.
- Other evidence lines are cited as the report prints them. Absence and summary
  evidence (for example `.gitignore:1` or `.`) is likewise only a location hint.
