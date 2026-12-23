# The example subnet's migration, replayable offline

```bash
python3 examples/v10-subnet-demo/run_demo.py
```

This migrates [`examples/v10-subnet`](../v10-subnet/README.md) from bittensor
10.5.0 to 11.3 in both ways the tool offers, each in a temporary git repository
of its own, and checks each step against the reports recorded in
[`output/`](output/). It needs Python 3.11+ and git, installs nothing, uses no
network, and never imports or runs the subnet's code. The last line it prints
is `All 9 steps as expected.`

| Step | What runs | Exit | Report |
|---|---|---:|---|
| 1 | `migrate scan`: what must change (40 findings) | 1 | [1-scan.md](output/1-scan.md) |

**With the adapter:** one command, and the code keeps its bittensor 10 calls.

| Step | What runs | Exit | Report |
|---|---|---:|---|
| 2 | `migrate apply --adapter --write`: three import lines and the requirements change, two adapter files are added | 0 | [2-adapter-apply.md](output/2-adapter-apply.md) |
| 3 | `migrate verify --baseline before`: nothing left to migrate, no finding added, no file that stops compiling | 0 | [3-adapter-verify.md](output/3-adapter-verify.md) |

**To the API of bittensor 11 itself:** more work, and no adapter to keep.

| Step | What runs | Exit | Report |
|---|---|---:|---|
| 4 | `migrate apply --write --scaffold`: the automatic rewrites, plus the v11 models, server and client | 1 | [4-apply.md](output/4-apply.md) |
| 5 | `migrate tasks --baseline before`: the 45 tasks left, for a person or an AI coding tool | 1 | [MIGRATION_TASKS.md](output/MIGRATION_TASKS.md), [JSON](output/migration_tasks.json) |
| 6 | The AI step: `git apply ai-step.patch` | 0 | [ai-step.patch](ai-step.patch) |
| 7 | `migrate apply --write` again: pins `bittensor>=11.3.16,<11.4` now that nothing else is left | 0 | [7-apply-pin.md](output/7-apply-pin.md) |
| 8 | `migrate verify --baseline before`: no bittensor 10 usage left or added, no changed file that stops compiling | 0 | [8-verify.md](output/8-verify.md) |
| 9 | `migrate tasks --baseline before`: no task left | 0 | [9-tasks-after.md](output/9-tasks-after.md) |

Exit 1 means work is left, exit 0 that none is.

The result of step 2 has also run: on the official local chain, with a miner and
a validator on bittensor 10.5.0 and another pair, migrated by this command, on
11.3, all in one subnet. The scores and the weights on the chain were the same:
see [the chain proof](../chain-proof/README.md).

## The AI step

Claude Code, an AI coding tool, did step 6: it was given the task list from
step 5 and worked through it in the copy that step 4 left, keeping to the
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
  bittensor pin is left for step 7.

Two bittensor 10 behaviours were not kept:

- **Weights version:** bittensor 10's `set_weights` sent the SDK's version
  number as `version_key` unless told otherwise; `bittensor.SetWeights`
  defaults to 0, and the migrated validator passes none. The example subnet
  checks no weights version, so 0 is what it sends. A subnet whose validators
  must send a particular `version_key` has to pass it: `scan` and `verify`
  point at the line and say how ("Also check" in [8-verify.md](output/8-verify.md)).
  The adapter keeps bittensor 10's number.
- **bt.Config's own flags:** `bt.Config(parser)` added `--config FILE`
  (defaults from a YAML file), `--strict` and `--no_version_checking`.
  `options.py` keeps only the flags the `add_args` calls registered; the
  example never used these three, so `--config miner.yaml` now fails as an
  unknown flag.

## What this does and does not show

The replay shows that the tool takes this subnet from bittensor 10 code to
code that `verify` passes, in either way: every call is one that bittensor
11.3.16's API has, as indexed, or that the adapter carries; every file compiles;
and the generated server and client keep their checks. The replay itself
installs nothing and runs none of the subnet's code.

The optional runtime check below goes one step further for the second way: under
bittensor 11.3 the migrated validator's request reaches the migrated miner, gets
the right answer and is scored, and the callers the bittensor 10 blacklist
refused are still refused. It does not show that this version works on a chain:
nothing connected to one, published an endpoint or set weights. The version with
the adapter has run on one ([the chain proof](../chain-proof/README.md)).

## Runtime check (optional)

`runtime_check.py` runs the miner and validator code of the second way (steps 4
to 9) under bittensor 11.3, with no chain:

```bash
python3 examples/v10-subnet-demo/run_demo.py --keep DIR
python3 -m venv DIR/venv
DIR/venv/bin/pip install -r DIR/work/requirements.txt   # the step-7 pin installs bittensor 11.3
DIR/venv/bin/python examples/v10-subnet-demo/runtime_check.py DIR/work
```

It builds the miner's metagraph by hand from bittensor 11.3's own types, makes
wallets in a temporary folder (no key is printed), serves the miner's
generated app with uvicorn on the loopback interface, and has the validator's
code query it. The nine checks:

| Check | What it shows |
|---|---|
| `versions` | bittensor 11.3 and the example's other requirements are installed |
| `miner --help`, `validator --help` | both neurons import and parse their flags under bittensor 11.3 |
| `signed request answered` | the validator's `query_reverse` reaches the miner, which answers; `deserialize` and `reward` score the reply 1.0 |
| `unregistered caller refused` | a request signed by a hotkey that is not in the metagraph gets 403 |
| `caller without validator permit refused` | a registered hotkey without a validator permit gets 403 |
| `listed ed25519 caller answered` | a validator whose hotkey uses the other signature scheme is answered, once the server lists it |
| `wrong signature scheme refused` | a caller listed with one scheme that signs with another gets 401 |
| `SetWeights intent builds` | `bittensor.SetWeights(netuid=..., uids=..., weights=...)`, with the keywords the migrated validator uses, builds an intent object under 11.3; nothing is sent to a chain |

Result on 2026-12-23, following the four commands above in a new folder
(Python 3.13.18, bittensor 11.3.17, fastapi 0.168.4, httpx 0.29.0, pydantic
2.14.4, uvicorn 0.58.0): `9/9 checks passed`.

bittensor 11.3 refuses every request from a sender whose signature scheme the
server has not named. The generated server names sr25519, the scheme that
bittensor makes hotkeys with, for every registered caller, and takes a list of
the exceptions.

Not covered: connecting to a chain, `publish_endpoint`, `client.execute`
(setting weights on chain), the metagraph sync and the external IP lookup.
With another bittensor version, or none, the script prints `needs bittensor
11.3` with the version it found, and exits 2.

## Options

- `--until tasks` stops after step 5. With `--keep DIR`, the copies stay in
  `DIR/adapter` and `DIR/work` and the task list in `DIR/MIGRATION_TASKS.md`: give it to your own
  AI coding tool, then run `python3 -m auditor migrate verify DIR/work --baseline DIR/before`.
- `--update` records this run's reports in `output/`, only when every step
  exited as expected.
