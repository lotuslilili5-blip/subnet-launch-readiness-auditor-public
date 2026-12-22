# Demo reports

## Current demonstration: archived Rao template

| Item | Value |
|---|---|
| Auditor | `lotuslilili5-blip/subnet-launch-readiness-auditor-public` @ `bea8cc5998f5eb635b6bebeb2c881bd7f40d7e64` |
| Target | `RaoFoundation/bittensor-subnet-template` @ `539b77c30d60dea236ab1c48a3bde7f495caf516` (last commit adds the deprecation and archive notice) |
| Threshold | 80, with `--archived` |
| Score | **75.40/100** (67.86/90): Docs 17.86, Structure 25.00, Tests/CI 15.00, Security 10.00; 12 pass / 6 warn / 2 fail |
| Exit code | **1** (below threshold) |
| `hard_fail` | **false** (no hard-fail reasons) |
| Report | [rao-template-539b77c-audit.md](rao-template-539b77c-audit.md) / [.json](rao-template-539b77c-audit.json) |

The report was regenerated on 2026-12-20 with the pinned auditor, with Python
3.11.18 and 3.13.18 giving the same score, exit code and `hard_fail` value.

### Re-run

Use two sibling directories, as in the main README's judge section:

```bash
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout bea8cc5998f5eb635b6bebeb2c881bd7f40d7e64
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
cd auditor-tool
python3 -m auditor ../target --threshold 80 --archived; echo "exit=$?"
# 75.40/100, exit=1
python3 -m auditor ../target --threshold 80 --archived --json
# "percent": 75.4, "exit_code": 1, "hard_fail": false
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

## Bittensor 11 migration demo

[v11-migration-rao-template-539b77c.md](v11-migration-rao-template-539b77c.md):
`migrate scan`, `apply --write --scaffold` and `tasks` on a copy of the archived
`RaoFoundation/bittensor-subnet-template` at `539b77c` (264 findings, 115
rewritten automatically, the Synapse scaffold generated, 165 tasks left). The
end-to-end migration of an example subnet, AI step included, is in
[examples/v10-subnet-demo](../examples/v10-subnet-demo/README.md).

## Bittensor 11 migration on nine public subnet repositories

[real-subnets.md](real-subnets.md) / [.json](real-subnets.json): `migrate scan`,
`apply --write --force --scaffold`, `verify` and `tasks` on copies of the
subnet template and eight subnets, each at a pinned commit (2,309 findings,
1,706 rewritten automatically, 0 findings introduced, 0 changed files that no
longer compile). `python3 examples/real-subnets/measure.py WORKDIR` fetches
the same commits and reproduces the counts.

## GitHub Action used from another repository

[ci-crossrepo-check.md](ci-crossrepo-check.md): a workflow in another
repository ran the action (`audit`, `migrate-tasks`, `migrate-scan`) and a
copy of `examples/github-action.yml`, pinned to a public commit, on the
subnet template. Both jobs passed: every exit code and report was as
expected (the template scores 75.40, below the gate of 80).

## Historical reports

Earlier reports (generated before the freeze, at threshold 70, target commits
not recorded) are kept in [historical/](historical/README.md). They are not
current results and have not been re-verified.
