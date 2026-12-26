# Bittensor 11 migration: verification

`adapter` · baseline `before` · bittensor 10.5.0 -> 11.3.16 · 35 Python files scanned

**Result: WORK REMAINS** — 17 findings left.

> Static check: the code was scanned and compiled, never imported or run, so a pass says the code matches bittensor 11.3's API as written, not that the program works.

## Adapter

21 files import `bittensor_v10` (`docs/stream_tutorial/bittensor_v10.py`, `docs/stream_tutorial/bittensor_v10_net.py`, `template/bittensor_v10.py`, `template/bittensor_v10_net.py`), which keeps bittensor 10's names working on the installed bittensor 11.3. There only what it does not carry is a finding.

## Remaining work (17)

| Tier | Meaning | Findings | Files |
|---|---|---:|---:|
| A | automatic rewrite | 0 | 0 |
| B | task with an exact v11 target | 17 | 5 |
| C | structural: scaffold and tasks | 0 | 0 |
| U | uncertain: dynamic access | 0 | 0 |

- B-UNKNOWN — bittensor name that 11.3 does not define: 17

`python3 -m auditor migrate apply adapter` rewrites tier A; `python3 -m auditor migrate scan adapter` lists every finding with its 11.3 target.

## Logging

Not required: the code logs through bittensor 10's logging, which the adapter carries.

## Also check

No finding, and not counted: this code runs under 11.3, but a value may differ from what 10.x gave, a package it needs may no longer be installed or was not read, or a test may replace a name that the code no longer uses.

- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed aiohttp; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.
- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed fastapi; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.
- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed uvicorn; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.
