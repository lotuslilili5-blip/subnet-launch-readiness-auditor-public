# Bittensor 11 migration: verification

`adapter` · baseline `before` · bittensor 10.5.0 -> 11.3.16 · 35 Python files scanned

**Result: WORK REMAINS** — 18 findings left.

> Static check: the code was scanned and compiled, never imported or run, so a pass says the code matches bittensor 11.3's API as written, not that the program works.

## Adapter

21 files import `bittensor_v10` (`docs/stream_tutorial/bittensor_v10.py`, `docs/stream_tutorial/bittensor_v10_net.py`, `template/bittensor_v10.py`, `template/bittensor_v10_net.py`), which keeps bittensor 10's names working on the installed bittensor 11.3. There only what it does not carry is a finding.

## Remaining work (18)

| Tier | Meaning | Findings | Files |
|---|---|---:|---:|
| A | automatic rewrite | 0 | 0 |
| B | task with an exact v11 target | 17 | 5 |
| C | structural: scaffold and tasks | 1 | 1 |
| U | uncertain: dynamic access | 0 | 0 |

- B-UNKNOWN — bittensor name that 11.3 does not define: 17
- C-MOCK — MockSubtensor: 1

`python3 -m auditor migrate apply adapter` rewrites tier A; `python3 -m auditor migrate scan adapter` lists every finding with its 11.3 target.

## Logging

Not required: the code logs through bittensor 10's logging, which the adapter carries.
