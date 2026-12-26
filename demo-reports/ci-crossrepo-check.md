# The GitHub Action used from another repository

On 2026-12-25 a workflow in a separate repository (a private one, owned by
the same account) used the action and the copied-workflow example of
`lotuslilili5-blip/subnet-launch-readiness-auditor-public`, both pinned to
commit `b3bbad5d31a17b9859edd16e1f48fdbaf4694e05`, on the archived subnet
template, `RaoFoundation/bittensor-subnet-template` at
`539b77c30d60dea236ab1c48a3bde7f495caf516`. GitHub Actions run 51818423369,
on `ubuntu-latest` and triggered by a push, passed both of its jobs. The
run's log is not public, because that repository is not; the workflow is
below, so that the same check can be run from any repository.

| Job and step | What happened |
|---|---|
| `action`: the runner fetches the action | `lotuslilili5-blip/subnet-launch-readiness-auditor-public@b3bbad5d31a17b9859edd16e1f48fdbaf4694e05` |
| `audit`, with `fail: "false"` | output `exit-code` 1; the report says `Static gate: below threshold 80.00 (exit 1) — 79.37/100`; the step passed |
| `migrate-tasks`, with `fail: "false"` | output `exit-code` 1 and a non-empty `migration_tasks.json`; the step passed |
| `migrate-scan`, with `fail` left at `true` | exit 1 failed the step, as it should (the job allows it with `continue-on-error`); 10 findings were annotated, with the notice "252 more findings are in the report but not annotated" |
| `action`: the check step | every value above as expected, and the template's checkout unchanged (`git status --porcelain` empty) |
| `copied-example`: the steps of [`examples/github-action.yml`](../examples/github-action.yml), with the template as the target, then a step that checks the gate's result | the auditor, checked out next to the target at the same commit, exited 1 with the same report line, so the gate step failed as expected |

The action ran with the Python that `actions/setup-python` set up for it
(3.12.16 on this runner). That it leaves the job's own `python3` as it was is
checked in the CI job `action-self-test`, not in this run.

What this does not show: other runners than `ubuntu-latest`, a repository of
another account, or the gate passing (the template scored 79.37 at that commit, below 80).

## The workflow

As it ran, except that its push trigger was limited to one branch of that
repository.

```yaml
name: crossrepo-check

on:
  push:

permissions:
  contents: read

jobs:
  action:
    runs-on: ubuntu-latest
    steps:
      - name: Check out the subnet template
        uses: actions/checkout@v7
        with:
          repository: RaoFoundation/bittensor-subnet-template
          ref: 539b77c30d60dea236ab1c48a3bde7f495caf516
          path: subnet
      - id: audit
        uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@b3bbad5d31a17b9859edd16e1f48fdbaf4694e05
        with:
          command: audit
          path: subnet
          fail: "false"
      - id: tasks
        uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@b3bbad5d31a17b9859edd16e1f48fdbaf4694e05
        with:
          command: migrate-tasks
          path: subnet
          fail: "false"
      - id: scan
        continue-on-error: true
        uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@b3bbad5d31a17b9859edd16e1f48fdbaf4694e05
        with:
          command: migrate-scan
          path: subnet
      - name: Check the outputs
        env:
          AUDIT: ${{ steps.audit.outputs.exit-code }}
          AUDIT_REPORT: ${{ steps.audit.outputs.report }}
          TASKS: ${{ steps.tasks.outputs.exit-code }}
          TASKS_JSON: ${{ steps.tasks.outputs.json }}
          SCAN: ${{ steps.scan.outputs.exit-code }}
          SCAN_OUTCOME: ${{ steps.scan.outcome }}
        run: |
          test "$AUDIT" = 1
          test -s "$AUDIT_REPORT"
          grep -F "below threshold 80.00 (exit 1)" "$AUDIT_REPORT"
          test "$TASKS" = 1
          test -s "$TASKS_JSON"
          test "$SCAN" = 1
          test "$SCAN_OUTCOME" = failure
          test -z "$(git -C subnet status --porcelain)"

  copied-example:
    runs-on: ubuntu-latest
    steps:
      - name: Check out target repository
        uses: actions/checkout@v7
        with:
          repository: RaoFoundation/bittensor-subnet-template
          ref: 539b77c30d60dea236ab1c48a3bde7f495caf516
          path: target
      - name: Check out auditor (sibling, outside the target)
        uses: actions/checkout@v7
        with:
          repository: lotuslilili5-blip/subnet-launch-readiness-auditor-public
          ref: b3bbad5d31a17b9859edd16e1f48fdbaf4694e05
          path: auditor-tool
      - uses: actions/setup-python@v7
        with:
          python-version: "3.11"
      - name: Run readiness audit (threshold gate)
        id: gate
        continue-on-error: true
        run: |
          set +e
          cd auditor-tool
          python3 -m auditor ../target --threshold 80 \
            --output ../readiness-report.md
          code=$?
          cd ..
          if [ ! -s readiness-report.md ]; then
            echo "::error::auditor produced no report (exit $code); treating as tool error"
            exit 3
          fi
          cat readiness-report.md
          exit $code
      - name: Check the gate result
        env:
          GATE_OUTCOME: ${{ steps.gate.outcome }}
        run: |
          test "$GATE_OUTCOME" = failure
          test -s readiness-report.md
          grep -F "below threshold 80.00 (exit 1)" readiness-report.md
```
