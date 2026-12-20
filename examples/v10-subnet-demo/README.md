# The example subnet's migration, replayable offline

```bash
python3 examples/v10-subnet-demo/run_demo.py
```

This migrates [`examples/v10-subnet`](../v10-subnet/README.md) from bittensor
10.5.0 to 11.1.0 in a temporary git repository and checks each step against
the reports recorded in [`output/`](output/). It needs Python 3.11+ and git,
installs nothing, uses no network, and never imports or runs the subnet's code.
The last line it prints is `All 7 steps as expected.`

| Step | What runs | Exit | Report |
|---|---|---:|---|
| 1 | `migrate scan`: what must change | 1 | [1-scan.md](output/1-scan.md) |
| 2 | `migrate apply --write --scaffold`: the automatic rewrites, plus the v11 models, server and client | 1 | [2-apply.md](output/2-apply.md) |
| 3 | `migrate tasks --baseline before`: the 45 tasks left, for a person or an AI coding tool | 1 | [MIGRATION_TASKS.md](output/MIGRATION_TASKS.md), [JSON](output/migration_tasks.json) |
| 4 | The AI step: `git apply ai-step.patch` | 0 | [ai-step.patch](ai-step.patch) |
| 5 | `migrate apply --write` again: pins `bittensor>=11.1,<12` now that nothing else is left | 0 | [4-apply-pin.md](output/4-apply-pin.md) |
| 6 | `migrate verify --baseline before`: no bittensor 10 usage left, nothing introduced or broken | 0 | [5-verify.md](output/5-verify.md) |
| 7 | `migrate tasks --baseline before`: no task left | 0 | [6-tasks-after.md](output/6-tasks-after.md) |

Exit 1 means work is left, exit 0 that none is.

## The AI step

Claude Code, an AI coding tool, did step 4: it was given the task list from
step 3 and worked through it in the copy that step 2 left, keeping to the
list's rules. Its change is recorded as `ai-step.patch`, so the replay calls no
AI. The choices it made:

- **Command line:** bittensor 11 parses no command line, so the flags that
  `Wallet.add_args`, `Subtensor.add_args`, `Axon.add_args` and
  `logging.add_args` registered keep their names (`--wallet.name`,
  `--subtensor.network`, `--axon.port`, `--logging.debug`, ...) in a new
  `reverse_subnet/options.py` shared by both neurons. Logging is WARNING by
  default and INFO or DEBUG with the flags, as in bittensor 10.
- **Miner:** `forward` became `Miner.reverse`, the handler the generated
  server calls. The blacklist needed no code: the generated `check_caller`
  already refuses unregistered hotkeys and hotkeys without a validator permit,
  which is all it checked. bittensor 11 has no priority queue, so the miner
  answers at most `--axon.max_workers` requests at a time. It publishes its
  address with the generated `publish_endpoint` (looking up its public IP when
  `--axon.external_ip` is not given, as the axon did), serves the generated app
  with uvicorn, and resyncs the metagraph every 100 blocks.
- **Validator:** `dendrite(...)` became the generated `query_reverse`, and
  `Reverse.deserialize` a function over its responses. `set_weights` became
  `client.execute(bittensor.SetWeights(...), wallet, wait_for_inclusion=True)`;
  a refusal is logged as before, whether it comes back as a failed result or,
  when bittensor 11 catches it before signing, as a `ChainError`.
- **Protocol:** `reverse_subnet/protocol.py` and the package's import of it are
  deleted; the generated files were not edited.
- **Dependencies:** fastapi, httpx, pydantic and uvicorn are declared; the
  bittensor pin is left for step 5.

Two bittensor 10 behaviours were not kept:

- **Weights version:** bittensor 10's `set_weights` sent the SDK's version
  number as `version_key` unless told otherwise; `bittensor.SetWeights`
  defaults to 0, and the migrated validator passes none (its task, T21, says
  to pass the subnet's key if it enforces one). The example subnet checks no
  weights version, so 0 is what it sends. A subnet whose validators must send
  a particular `version_key` has to pass it.
- **bt.Config's own flags:** `bt.Config(parser)` added `--config FILE`
  (defaults from a YAML file), `--strict` and `--no_version_checking`.
  `options.py` keeps only the flags the `add_args` calls registered; the
  example never used these three, so `--config miner.yaml` now fails as an
  unknown flag.

## What this does and does not show

It shows that the tool takes this subnet from bittensor 10 code to code that
`verify` passes: every call matches bittensor 11.1.0's API as indexed, every
file compiles, and the generated server and client keep their checks. It does
not show that the migrated subnet works: bittensor 11, FastAPI and the other
packages were not installed here, and the subnet never ran on a chain.

## Options

- `--until tasks` stops after step 3. With `--keep DIR`, the copy stays in
  `DIR/work` and the task list in `DIR/MIGRATION_TASKS.md`: give it to your own
  AI coding tool, then run `python3 -m auditor migrate verify DIR/work --baseline DIR/before`.
- `--update` records this run's reports in `output/`, only when every step
  exited as expected.
