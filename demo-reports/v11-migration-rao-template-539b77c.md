# Bittensor 11 migration demo: the archived subnet template

| Item | Value |
|---|---|
| Target | `RaoFoundation/bittensor-subnet-template` @ `539b77c30d60dea236ab1c48a3bde7f495caf516` (its last commit marks it superseded by Bittensor 11 and archived) |
| Tool | this repository, at the commit pinned in the [README's judge section](../README.md#judge-quick-reproduction-pinned) |
| SDK | bittensor 10.5.0 -> 11.1.0, from the committed indexes |
| Reports | [1-scan.md](v11-migration-rao-template-539b77c/1-scan.md), [2-apply.md](v11-migration-rao-template-539b77c/2-apply.md), [MIGRATION_TASKS.md](v11-migration-rao-template-539b77c/MIGRATION_TASKS.md), [migration_tasks.json](v11-migration-rao-template-539b77c/migration_tasks.json) |

## Re-run

```bash
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
python3 examples/v10-subnet-demo/run_demo.py --target target --report-dir out
# 1. scan work: exit 1 ok
# 2. apply work --write --scaffold: exit 1 ok
# 3. tasks work --baseline before --out MIGRATION_TASKS.md: exit 1 ok
```

`--target` copies the checkout into a temporary git repository and runs the
first three steps of the [example demo](../examples/v10-subnet-demo/README.md)
there. The checkout itself is not changed: after the run it was still at
`539b77c` with no local changes.

## What the tool did

**Scan:** 264 findings in 21 of 35 Python files. By tier:

| Tier | Meaning | Findings |
|---|---|---:|
| A | automatic rewrite | 119 |
| B | exact 11.1.0 target, by hand | 119 |
| C | structural: scaffold and tasks | 26 |
| U | uncertain | 0 |

The template declares no bittensor requirement, so there is no pin to change.

**Apply with `--write --scaffold`:**
- It rewrote 115 findings in 12 files, mostly `bt.logging` calls.
- It left 4 `get_current_block()` calls alone, because it could not tell which client type they run on. They come back as tasks.
- It generated the bittensor 11 replacement for the `Dummy` Synapse in `template/protocol.py`:
  - `template/protocol_v11.py`: the request and response models;
  - `template/protocol_v11_server.py`: a FastAPI router that verifies each request's signature before anything else;
  - `template/protocol_v11_client.py`: an httpx client that signs exactly what it sends.
- Each generated file passed its own integrity check. `StreamPrompting`, the streaming Synapse in the docs tutorial, was not scaffolded; a task explains how to serve it.

**Tasks:** 165 tasks in 22 files are left for a person or an AI coding tool, by phase:

| Phase | Tasks |
|---|---:|
| Generated request and response models | 1 |
| Serve requests with the generated server | 11 |
| Send requests with the generated client | 5 |
| Chain client, metagraph and wallet | 62 |
| Command-line configuration | 7 |
| Logging | 32 |
| Retire the bittensor 10 protocol | 13 |
| Tests | 33 |
| Dependencies | 1 |

Each task names the file and line, the code there, what to do, and the 11.1.0
target with its signature. The 4 `get_current_block()` calls that apply left
alone are tasks marked "By hand", with apply's reason.

## What this does and does not show

- **Static only.** The template's code was parsed and compiled, never imported
  or run, and no package was installed.
- **No AI step on the template.** Unlike the [example subnet](../examples/v10-subnet-demo/README.md),
  nobody worked through these 165 tasks here, so this report does not show a
  finished migration of the template. It shows how much the tool does
  automatically on a real, public bittensor 10 code base, and what it hands over.
- The template is archived; its maintainers point users to Bittensor 11.

## Licence of the quoted code

The reports quote lines of the template, which is MIT-licensed:
"Copyright (c) 2023 Opentensor". The template's full licence text is in its
repository.
