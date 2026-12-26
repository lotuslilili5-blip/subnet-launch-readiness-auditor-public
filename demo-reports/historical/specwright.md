> **HISTORICAL — not a current result.** Generated on 2026-12-16 by an earlier development revision of the auditor, at threshold 70, against a target checkout whose commit was not recorded. Not re-run or re-verified with the current auditor. See [README.md](README.md).

# Subnet Launch Readiness: 75.40/100

- Archive status: unknown (not supplied; an offline audit cannot detect it — pass `--archived` when the host marks the repository archived)
- Static gate: passed at threshold 70.00 (exit 0) — 75.40/100
- Runtime not verified: target code was not executed, and SDK compatibility, network interaction, and live miner/validator behaviour were not checked. A passing static gate only means the scored evidence was found in this snapshot.
- Target: `demo-repos/specwright`
- Points: 67.86/90.00 scored points; 75.40/100 = 67.86/90.00 x 100 (Docs 25 + Structure 25 + Tests/CI 20 + Security 20; activity unscored)
- Pass/Warn/Fail: 16/0/4

## Category subscores

| Category | Score | Max |
|---|---|---|
| Docs | 17.86 | 25 |
| Structure | 25.00 | 25 |
| Tests/CI | 10.00 | 20 |
| Security | 15.00 | 20 |
| Activity | hint only | 10 |

## Checks

### [PASS] README description (`readme_description`, docs)
README has a project description.
- `README.md:1` description paragraph

### [FAIL] README setup (`readme_setup`, docs)
README does not document setup or install.
- `README.md:1` README does not document setup or install.

### [PASS] README miner (`readme_miner`, docs)
README documents how to run the miner.
- `README.md:261` python scripts/neuron.py miner     --netuid N --wallet W --hotkey miner1    --publish gist:<user>/<gist id> --state miner1.json

### [PASS] README validator (`readme_validator`, docs)
README documents how to run the validator.
- `README.md:260` python scripts/neuron.py validator --netuid N --wallet W --hotkey validator --state validator.json --reports reports/

### [PASS] Dependencies versioned (`deps_versioned`, structure)
All 2 declared requirements carry a version specifier.
- `pyproject.toml:6` versioned requirement bittensor

### [FAIL] LICENSE (`license`, docs)
LICENSE file is missing.
- `.` LICENSE file is missing.

### [PASS] Links (`links`, docs)
Documentation links are well formed and relative targets exist on disk. External targets were not fetched.
- `README.md:19` relative target exists: docs/specwright-pitch-deck.pdf
- `README.md:31` external, not fetched: https://polkadot.js.org/apps/?rpc=wss%3A%2F%2Ftest.finney.opentensor.ai%3A443#/explorer/query/8625335
- `README.md:90` external, not fetched: https://gist.github.com/VladimirRadev/f0a1b590500aa21fdbcd6675310ecdf2
- `README.md:91` external, not fetched: https://gist.github.com/VladimirRadev/4613c0ee37bab316efdc1c2ac26e5ab3
- `README.md:92` external, not fetched: https://gist.github.com/VladimirRadev/6024150a00a0d0d9f87ecc19f0f19e14
- `README.md:93` external, not fetched: https://gist.github.com/VladimirRadev/4e93bc3bea7ad3c19c6b22616d9d4847
- `README.md:94` external, not fetched: https://gist.github.com/VladimirRadev/dfd85a8e66f1098156ba6f50445b13b0
- `README.md:22` external, not fetched: https://youtu.be/t-NgT4EAwK4

### [PASS] Miner entrypoint (`miner_entrypoint`, structure)
Entrypoint evidence found for miner at scripts/neuron.py (scripts).
- `scripts/neuron.py:48` miner entrypoint defines main (scripts)
- `scripts/neuron.py:50` miner subcommand/role dispatch in shared entrypoint
- `scripts/neuron.py:67` reachable code references protocol, wallet

### [PASS] Validator entrypoint (`validator_entrypoint`, structure)
Entrypoint evidence found for validator at scripts/neuron.py (scripts).
- `scripts/neuron.py:48` validator entrypoint defines main (scripts)
- `scripts/neuron.py:50` validator subcommand/role dispatch in shared entrypoint
- `scripts/neuron.py:67` reachable code references protocol, wallet

### [PASS] Protocol (`protocol`, structure)
Protocol surface found (Synapse, HTTP/API, schema, btauth, or wire-format definitions in a protocol module).
- `specwright/protocol.py:34` wire-format @dataclass class PackInfo

### [PASS] Reward logic (`reward_logic`, structure)
Reward module defines scoring logic.
- `specwright/scoring.py:17` function public_suites in scoring

### [PASS] Tests (`tests`, tests_ci)
Found 57 test(s) with assertion/validation evidence.
- `tests/test_attacks.py:52` test test_pack_hides_correct_references_and_certified_mutants

### [FAIL] CI (`ci`, tests_ci)
No CI configuration found.
- `.` No CI configuration found.

### [PASS] Mechanism docs (`mechanism_docs`, docs)
Mechanism or incentive section explains the scoring design.
- `README.md:190` mechanism section

### [PASS] Anti-gaming (`anti_gaming`, security)
Anti-gaming control found in code.
- `scripts/e2e_local.py:37` anti-gaming signal

### [PASS] set_weights (`set_weights`, security)
Validator defines set_weights.
- `specwright/chain.py:63` set_weights definition

### [PASS] Deployment NetUID (`deployment_netuid`, structure)
Deployment configuration names a NetUID value or environment variable.
- `README.md:15` **Live on Bittensor testnet as NetUID 698** (registered 9 Dec 2026). An owner, two validators, an honest

### [PASS] No hardcoded keys (`no_hardcoded_keys`, security)
No hardcoded private key, mnemonic, or dev secret URI found.
- `.` scanned 148 files; secrets masked by omission

### [FAIL] .gitignore wallet/hotkey (`gitignore_wallet`, security)
.gitignore does not ignore wallets or hotkeys.
- `.gitignore:1` no wallet or hotkey pattern

### [PASS] Activity hint (`activity_hint`, activity)
Git HEAD is 2 days old (shallow clone; commit count is not meaningful). Unscored local hint; no network lookup.
- `.` git HEAD age 2 days (shallow clone)

> Static readiness only; a high score is not a launch guarantee.
