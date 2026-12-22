# The migration measured on pinned public subnet repositories

Measured on 2026-12-22 (Python 3.13.18, Linux-6.18.44-fc-v4990-x86_64-with-glibc2.39, 4 CPUs).
Tool: the `auditor` package with git tree `447d5d3c142e72d3d704c7984df3ff7e2a21d929` (check with `git rev-parse HEAD:auditor`).

Each repository was fetched at the pinned commit and copied twice without `.git`, as `before` and `work`. These four steps ran on the copies:

```
python3 -m auditor migrate scan work --json
python3 -m auditor migrate apply work --write --force --scaffold --json
python3 -m auditor migrate verify work --baseline before --json
python3 -m auditor migrate tasks work --baseline before --json
```

| Repository | Commit | Findings | Rewritten automatically | Network-layer files | Introduced / broken | Tasks left | Seconds |
|---|---|---:|---:|---:|---:|---:|---:|
| [RaoFoundation/bittensor-subnet-template](https://github.com/RaoFoundation/bittensor-subnet-template) | [`539b77c`](https://github.com/RaoFoundation/bittensor-subnet-template/tree/539b77c30d60dea236ab1c48a3bde7f495caf516) | 264 | 115 (43.6%) | 3 | 0 / 0 | 165 | 2.7 |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe) | [`45adf5a`](https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) | 803 | 682 (84.9%) | 3 | 0 / 0 | 158 | 12.5 |
| [backend-developers-ltd/ComputeHorde](https://github.com/backend-developers-ltd/ComputeHorde) | [`be61dab`](https://github.com/backend-developers-ltd/ComputeHorde/tree/be61dabafe5875014fd3a0f59aec9242629a6497) | 116 | 1 (0.9%) | 0 | 0 / 0 | 115 | 11.8 |
| [macrocosm-os/apex](https://github.com/macrocosm-os/apex) | [`1ca51f6`](https://github.com/macrocosm-os/apex/tree/1ca51f65e3de62c060d47185c465f3e76d9503c6) | 27 | 0 (0.0%) | 0 | 0 / 0 | 27 | 2.9 |
| [manifold-inc/targon](https://github.com/manifold-inc/targon) | [`ea2ec08`](https://github.com/manifold-inc/targon/tree/ea2ec08acb48208d908635318148c5c724a9294a) | 8 | 0 (0.0%) | 0 | 0 / 0 | 8 | 0.9 |
| [ridgesai/ridges](https://github.com/ridgesai/ridges) | [`0dbb411`](https://github.com/ridgesai/ridges/tree/0dbb41169fbb2555c7abe2c08c48fb6b9c968d80) | 72 | 0 (0.0%) | 0 | 0 / 0 | 72 | 15.5 |
| [rayonlabs/G.O.D](https://github.com/rayonlabs/G.O.D) | [`54e1bf3`](https://github.com/rayonlabs/G.O.D/tree/54e1bf3bff069c731041dc884ba1802e5d09d34e) | 0 | 0 | 0 | 0 / 0 | 0 | 30.0 |
| [Datura-ai/desearch](https://github.com/Datura-ai/desearch) | [`dfc0af5`](https://github.com/Datura-ai/desearch/tree/dfc0af5a58c5743ab08e305dda5c3c77bf6b6eff) | 1 | 0 (0.0%) | 0 | 0 / 0 | 1 | 6.1 |
| [bitmind-ai/bitmind-subnet](https://github.com/bitmind-ai/bitmind-subnet) | [`5fd9672`](https://github.com/bitmind-ai/bitmind-subnet/tree/5fd96727b8f41d8376348f6dd8a11cd5069bce45) | 1,018 | 908 (89.2%) | 0 | 0 / 0 | 112 | 14.2 |
| **Total** | | 2,309 | 1,706 (73.9%) | 6 | 0 / 0 | 658 | 96.6 |

1,705 of the 1,706 automatic rewrites are `bt.logging` calls moved to Python's `logging` (rules A-LOG-CALL and A-LOG-LEVEL); the others: A-BLOCK 1. The network and chain changes are generated as scaffold or listed as tasks.

What the columns mean:

- **Findings**: places `migrate scan` flags as needing a change for Bittensor 11.
- **Rewritten automatically**: findings `migrate apply --write --force` rewrote by itself.
- **Network-layer files**: files `--scaffold` generated to replace Synapse/Axon/Dendrite (models, server router, client).
- **Introduced / broken**: from `migrate verify`. Introduced counts findings the rewrite added; broken counts Python files it changed or added that do not compile (changed files only if they compiled before). Both must be 0.
- **Tasks left**: the worklist from `migrate tasks`, for a person or an AI assistant.
- **Seconds**: wall time of the four steps on this machine.

Limits: these are this tool's own static counts. Nothing from these repositories was installed, imported or run, so the table does not show that the migrated code runs on chain. Timings hold only for the machine above.

The repositories:

- **bittensor-subnet-template**: The subnet template many subnets start from. Also measured by other v11 tools.
- **data-universe**: Subnet 13 (Data Universe).
- **ComputeHorde**: Subnet 12 (ComputeHorde).
- **apex**: Subnet 1 (Apex). Also measured by other v11 tools.
- **targon**: Subnet 4 (Targon).
- **ridges**: Subnet 62 (Ridges).
- **G.O.D**: Subnet 56 (G.O.D).
- **desearch**: Subnet 22 (Desearch).
- **bitmind-subnet**: Subnet 34 (BitMind). Also measured by other v11 tools.

Reproduce (needs git and network access; the folder must be new or empty):

```
python3 examples/real-subnets/measure.py WORKDIR
```
