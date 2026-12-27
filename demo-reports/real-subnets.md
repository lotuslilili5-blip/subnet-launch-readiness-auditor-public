# The migration measured on pinned public subnet repositories

Measured on 2026-12-27 (Python 3.13.18, Linux-6.18.44-fc-v5796-x86_64-with-glibc2.39, 4 CPUs).
Tool: the `auditor` package with git tree `228c4feebe935306b5e4e66cf14fbecf3a3a50d7` (check with `git rev-parse HEAD:auditor`).

Each repository was fetched at the pinned commit and copied three times without `.git`. `before` stays as it is; `adapter` and `work` are migrated in the two ways that the tool offers.

## With the adapter

The code keeps using the API of bittensor 10. Its import lines are pointed at files that the tool adds to the repository, which carry that API over to bittensor 11.

```
python3 -m auditor migrate apply adapter --adapter --write --force --json
python3 -m auditor migrate verify adapter --baseline before --json
python3 -m auditor migrate tasks adapter --baseline before --json
```

| Repository | Findings | Gone | Files changed | Lines changed | Files added | Introduced / broken | Tasks left | Seconds |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| [RaoFoundation/bittensor-subnet-template](https://github.com/RaoFoundation/bittensor-subnet-template) | 263 | 246 (93.5%) | 21 | 27 | 4 | 0 / 0 | 17 | 7.0 |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe) | 803 | 800 (99.6%) | 49 | 52 | 2 | 0 / 0 | 3 | 30.4 |
| [backend-developers-ltd/ComputeHorde](https://github.com/backend-developers-ltd/ComputeHorde) | 104 | 72 (69.2%) | 26 | 37 | 4 | 0 / 0 | 32 | 41.9 |
| [macrocosm-os/apex](https://github.com/macrocosm-os/apex) | 25 | 24 (96.0%) | 7 | 15 | 1 | 0 / 0 | 1 | 10.9 |
| [manifold-inc/targon](https://github.com/manifold-inc/targon) | 8 | 8 (100.0%) | 2 | 6 | 1 | 0 / 0 | 0 | 5.3 |
| [ridgesai/ridges](https://github.com/ridgesai/ridges) | 71 | 67 (94.4%) | 24 | 35 | 1 | 0 / 0 | 4 | 39.6 |
| [rayonlabs/G.O.D](https://github.com/rayonlabs/G.O.D) | 0 | 0 | 0 | 0 | 0 | 0 / 0 | 0 | 52.1 |
| [Datura-ai/desearch](https://github.com/Datura-ai/desearch) | 2 | 0 (0.0%) | 0 | 0 | 0 | 0 / 0 | 2 | 6.9 |
| [bitmind-ai/bitmind-subnet](https://github.com/bitmind-ai/bitmind-subnet) | 1,017 | 1,016 (99.9%) | 56 | 69 | 3 | 0 / 0 | 1 | 17.9 |
| **Total** | 2,293 | 2,233 (97.4%) | 185 | 241 | 16 | 0 / 0 | 60 | 212.0 |

## To the API of bittensor 11

```
python3 -m auditor migrate scan work --json
python3 -m auditor migrate apply work --write --force --scaffold --json
python3 -m auditor migrate verify work --baseline before --json
python3 -m auditor migrate tasks work --baseline before --json
```

| Repository | Commit | Findings | Rewritten automatically | Network-layer files | Introduced / broken | Tasks left | Seconds |
|---|---|---:|---:|---:|---:|---:|---:|
| [RaoFoundation/bittensor-subnet-template](https://github.com/RaoFoundation/bittensor-subnet-template) | [`539b77c`](https://github.com/RaoFoundation/bittensor-subnet-template/tree/539b77c30d60dea236ab1c48a3bde7f495caf516) | 263 | 115 (43.7%) | 3 | 0 / 0 | 164 | 7.2 |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe) | [`45adf5a`](https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) | 803 | 682 (84.9%) | 3 | 0 / 0 | 158 | 39.0 |
| [backend-developers-ltd/ComputeHorde](https://github.com/backend-developers-ltd/ComputeHorde) | [`be61dab`](https://github.com/backend-developers-ltd/ComputeHorde/tree/be61dabafe5875014fd3a0f59aec9242629a6497) | 104 | 2 (1.9%) | 0 | 0 / 0 | 102 | 42.5 |
| [macrocosm-os/apex](https://github.com/macrocosm-os/apex) | [`1ca51f6`](https://github.com/macrocosm-os/apex/tree/1ca51f65e3de62c060d47185c465f3e76d9503c6) | 25 | 0 (0.0%) | 0 | 0 / 0 | 25 | 10.6 |
| [manifold-inc/targon](https://github.com/manifold-inc/targon) | [`ea2ec08`](https://github.com/manifold-inc/targon/tree/ea2ec08acb48208d908635318148c5c724a9294a) | 8 | 0 (0.0%) | 0 | 0 / 0 | 8 | 4.4 |
| [ridgesai/ridges](https://github.com/ridgesai/ridges) | [`0dbb411`](https://github.com/ridgesai/ridges/tree/0dbb41169fbb2555c7abe2c08c48fb6b9c968d80) | 71 | 0 (0.0%) | 0 | 0 / 0 | 71 | 41.8 |
| [rayonlabs/G.O.D](https://github.com/rayonlabs/G.O.D) | [`54e1bf3`](https://github.com/rayonlabs/G.O.D/tree/54e1bf3bff069c731041dc884ba1802e5d09d34e) | 0 | 0 | 0 | 0 / 0 | 0 | 55.5 |
| [Datura-ai/desearch](https://github.com/Datura-ai/desearch) | [`dfc0af5`](https://github.com/Datura-ai/desearch/tree/dfc0af5a58c5743ab08e305dda5c3c77bf6b6eff) | 2 | 0 (0.0%) | 0 | 0 / 0 | 2 | 7.9 |
| [bitmind-ai/bitmind-subnet](https://github.com/bitmind-ai/bitmind-subnet) | [`5fd9672`](https://github.com/bitmind-ai/bitmind-subnet/tree/5fd96727b8f41d8376348f6dd8a11cd5069bce45) | 1,017 | 908 (89.3%) | 0 | 0 / 0 | 111 | 22.6 |
| **Total** | | 2,293 | 1,707 (74.4%) | 6 | 0 / 0 | 641 | 231.5 |

1,705 of the 1,707 automatic rewrites are `bt.logging` calls moved to Python's `logging` (rules A-LOG-CALL and A-LOG-LEVEL); the others: A-BLOCK 2. The network and chain changes are generated as scaffold or listed as tasks.

What the columns mean:

- **Findings**: places `migrate scan` flags as needing a change for Bittensor 11.
- **Gone**: findings that are no longer there after `migrate apply --adapter --write --force`.
- **Files changed**, **Lines changed**: in files that the repository had before: import lines, paths that tests patch, and the requirements.
- **Files added**: the adapter, one file or two (the second is for Axon, Dendrite and Synapse), in each place that the code is known to import from.
- **Rewritten automatically**: findings `migrate apply --write --force` rewrote by itself.
- **Network-layer files**: files `--scaffold` generated to replace Synapse/Axon/Dendrite (models, server router, client).
- **Introduced / broken**: from `migrate verify`. Introduced counts findings the rewrite added; broken counts Python files it changed or added that do not compile (changed files only if they compiled before). Both must be 0.
- **Tasks left**: the worklist from `migrate tasks`, for a person or an AI assistant.
- **Seconds**: wall time of the commands on this machine, up to four of them at the same time.

Limits: these are this tool's own static counts. Nothing from these repositories was installed, imported or run, so the tables do not show that the migrated code runs on chain. Timings hold only for the machine above.

The repositories:

- **bittensor-subnet-template**: The subnet template many subnets start from. Also measured by other v11 tools.
- **data-universe**: Subnet 13 (Data Universe).
- **ComputeHorde**: Subnet 12 (ComputeHorde).
- **apex**: Subnet 1 (Apex). Also measured by other v11 tools.
- **targon**: Subnet 4 (Targon).
- **ridges**: Subnet 62 (Ridges).
- **G.O.D**: Subnet 56 (G.O.D).
- **desearch**: Subnet 22 (Desearch). It asks for bittensor 11.1 already, so the adapter leaves it as it is.
- **bitmind-subnet**: Subnet 34 (BitMind). Also measured by other v11 tools.

Reproduce (needs git and network access; the folder must be new or empty):

```
python3 examples/real-subnets/measure.py WORKDIR
```
