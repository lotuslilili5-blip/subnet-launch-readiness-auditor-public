# Bittensor 11 migration demo: the archived subnet template

| Item | Value |
|---|---|
| Target | `RaoFoundation/bittensor-subnet-template` @ `539b77c30d60dea236ab1c48a3bde7f495caf516` (its last commit marks it superseded by Bittensor 11 and archived) |
| Tool | this repository, at the commit that the [README's judge section](../README.md#judge-quick-reproduction-pinned) names |
| SDK | bittensor 10.5.0 -> 11.3.16, from the committed indexes |
| Scan | [1-scan.md](v11-migration-rao-template-539b77c/1-scan.md) |
| Keep the code | [2-adapter-apply.md](v11-migration-rao-template-539b77c/2-adapter-apply.md), [3-adapter-verify.md](v11-migration-rao-template-539b77c/3-adapter-verify.md) |
| Move to the API of 11 | [4-apply.md](v11-migration-rao-template-539b77c/4-apply.md), [MIGRATION_TASKS.md](v11-migration-rao-template-539b77c/MIGRATION_TASKS.md), [migration_tasks.json](v11-migration-rao-template-539b77c/migration_tasks.json) |

## Re-run

```bash
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
python3 examples/v10-subnet-demo/run_demo.py --target target --report-dir out
# 1. scan before: exit 1 ok
# 2. apply adapter --adapter --write: exit 1 ok
# 3. verify adapter --baseline before: exit 1 ok
# 4. apply work --write --scaffold: exit 1 ok
# 5. tasks work --baseline before --out MIGRATION_TASKS.md: exit 1 ok
# All 5 steps as expected.
```

`--target` copies the checkout into a temporary folder and takes both ways of the
[example demo](../examples/v10-subnet-demo/README.md) there. The checkout itself
is not changed. Exit 1 means that work is left.

## What the scan finds

262 findings in 21 of 35 Python files:

| Tier | Meaning | Findings |
|---|---|---:|
| A | automatic rewrite | 119 |
| B | exact 11.3 target, by hand | 117 |
| C | structural: scaffold and tasks | 26 |
| U | uncertain | 0 |

The template declares no bittensor requirement, so there is no pin to change.

## Keep the code

`apply --adapter --write` settles 245 of the 262 findings. It changes the
bittensor import in 21 files and no other line, and adds the adapter's two files
in two places: in `template/`, and in `docs/stream_tutorial/`, whose scripts run
from their own folder. `verify` finds nothing introduced and nothing broken.

17 places are left. They use what bittensor 10.5.0 itself no longer has (`bt.defaults`,
`bittensor.subnets`, `bt.MockWallet`, `bittensor.mock.wallet_mock`,
`__ss58_format__`, `NeuronInfo._neuron_dict_to_namespace`). The template was
written for an older release, so these lines were broken before the switch. 12
of them are in its tests.

The template also names none of the packages that the adapter's network classes need
(`aiohttp`, `fastapi`, `uvicorn` and others) and that installing bittensor 10 brought along. The
reports of `scan` and `apply` list them.

The report asks for three files to be started once by hand, because the signs
that they find the adapter are weaker, and it names one file that it left alone.

## Move to the API of 11

`apply --write --scaffold`:

- It rewrote 115 findings in 12 files, all of them `bt.logging` calls.
- It left 4 `get_current_block()` calls alone, because the object they run on is
  known only by its name. They come back as tasks.
- It generated the bittensor 11 replacement for the `Dummy` Synapse in
  `template/protocol.py`:
  - `template/protocol_v11.py`: the request and response models;
  - `template/protocol_v11_server.py`: a FastAPI router that verifies each
    request's signature before anything else;
  - `template/protocol_v11_client.py`: an httpx client that signs exactly what it
    sends.
- Each generated file passed its own integrity check. `StreamPrompting`, the
  streaming Synapse in the docs tutorial, was not scaffolded; a task explains how
  to serve it.

163 tasks in 22 files are left for a person or an AI coding tool, by phase:

| Phase | Tasks |
|---|---:|
| Generated request and response models | 1 |
| Serve requests with the generated server | 11 |
| Send requests with the generated client | 5 |
| Chain client, metagraph and wallet | 62 |
| Command-line configuration | 7 |
| Logging | 32 |
| Retire the bittensor 10 protocol | 13 |
| Tests | 31 |
| Dependencies | 1 |

Each task names the file and line, the code there, what to do, and the 11.3
target with its signature.

## What this does and does not show

- **Static only.** For this report the template's code was parsed and compiled, never
  imported or run. The migrated template was started elsewhere:
  [template-trial.md](template-trial.md). That the adapter gives bittensor 10's
  answers is shown elsewhere, on a real chain: [chain-proof.md](chain-proof.md).
- **Nobody worked through the 163 tasks here.** This report shows how much the
  tool does by itself on a real, public bittensor 10 code base, and what it
  hands over. The [example subnet](../examples/v10-subnet-demo/README.md) goes
  the second way to its end, AI step included.
- The template is archived; its maintainers point users to Bittensor 11.

## Licence of the quoted code

The reports quote lines of the template, which is MIT-licensed:
"Copyright (c) 2023 Opentensor". The template's full licence text is in its
repository.
