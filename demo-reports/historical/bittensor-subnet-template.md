> **HISTORICAL — not a current result.** Generated on 2026-12-16 by an earlier development revision of the auditor, at threshold 70, against a target checkout whose commit was not recorded. Not re-run or re-verified with the current auditor. See [README.md](README.md).

# Subnet Launch Readiness: 77.38/100

## ⚠ Maintenance risk: high (archived repository)

Repository is archived on its host (caller-supplied via --archived; an offline audit cannot detect archive status). The score below reflects static structure only and does not include maintenance risk: an archived template may be unmaintained and its dependencies stale.

- Static gate: passed at threshold 70.00 (exit 0) — 77.38/100
- Runtime not verified: target code was not executed, and SDK compatibility, network interaction, and live miner/validator behaviour were not checked. A passing static gate only means the scored evidence was found in this snapshot.
- Target: `demo-repos/bittensor-subnet-template`
- Points: 69.64/90.00 scored points; 77.38/100 = 69.64/90.00 x 100 (Docs 25 + Structure 25 + Tests/CI 20 + Security 20; activity unscored)
- Pass/Warn/Fail: 13/5/2

## Category subscores

| Category | Score | Max |
|---|---|---|
| Docs | 19.64 | 25 |
| Structure | 25.00 | 25 |
| Tests/CI | 15.00 | 20 |
| Security | 10.00 | 20 |
| Activity | hint only | 10 |

## Checks

### [PASS] README description (`readme_description`, docs)
README has a project description.
- `README.md:1` description paragraph

### [PASS] README setup (`readme_setup`, docs)
Setup instructions are documented.
- `README.md:69` section Installation

### [WARN] README miner (`readme_miner`, docs)
README mentions the miner but shows no run command for it (heading/tree/prose mention is not run documentation).
- `README.md:60` 2. `neurons/miner.py`: Script that defines the subnet miner's behavior, i.e., how the subnet miner responds to requests from subnet validators.

### [WARN] README validator (`readme_validator`, docs)
README mentions the validator but shows no run command for it (heading/tree/prose mention is not run documentation).
- `README.md:61` 3. `neurons/validator.py`: This script defines the subnet validator's behavior, i.e., how the subnet validator requests information from the subnet miners and determines the sco...

### [PASS] Dependencies versioned (`deps_versioned`, structure)
All 7 declared requirements carry a version specifier.
- `requirements.txt:1` versioned requirement starlette

### [PASS] LICENSE (`license`, docs)
LICENSE file is present.
- `LICENSE:1` license file

### [WARN] Links (`links`, docs)
At least one documentation link is a placeholder or points at a relative target missing on disk. External links were not fetched.
- `contrib/CONTRIBUTING.md:75` broken relative link (missing contrib/TESTING.md): ./TESTING.md
- `contrib/CONTRIBUTING.md:200` broken relative link (missing contrib/DEBUGGING.md): ./DEBUGGING.md

### [PASS] Miner entrypoint (`miner_entrypoint`, structure)
Entrypoint evidence found for miner at neurons/miner.py (neurons).
- `neurons/miner.py:169` miner entrypoint __main__ guard (neurons)
- `neurons/miner.py:46` reachable code references dendrite, metagraph, protocol

### [PASS] Validator entrypoint (`validator_entrypoint`, structure)
Entrypoint evidence found for validator at neurons/validator.py (neurons).
- `neurons/validator.py:64` validator entrypoint __main__ guard (neurons)
- `template/base/validator.py:56` used imported module references axon, dendrite, metagraph, reward, wallet

### [PASS] Protocol (`protocol`, structure)
Protocol surface found (Synapse, HTTP/API, schema, btauth, or wire-format definitions in a protocol module).
- `template/protocol.py:43` class Dummy subclasses Synapse

### [PASS] Reward logic (`reward_logic`, structure)
Reward or scoring function found.
- `template/validator/reward.py:24` function reward

### [PASS] Tests (`tests`, tests_ci)
Found 6 test(s) with assertion/validation evidence.
- `tests/test_mock.py:11` test test_mock_subtensor

### [WARN] CI (`ci`, tests_ci)
CI configuration exists but does not run tests.
- `.circleci/config.yml:1` CI file without an executed test command

### [PASS] Mechanism docs (`mechanism_docs`, docs)
Mechanism or incentive section explains the scoring design.
- `README.md:88` mechanism section

### [FAIL] Anti-gaming (`anti_gaming`, security)
No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.
- `.` No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.

### [PASS] set_weights (`set_weights`, security)
Validator calls set_weights.
- `template/base/neuron.py:130` set_weights call

### [PASS] Deployment NetUID (`deployment_netuid`, structure)
Deployment configuration names a NetUID value or environment variable.
- `README.md:156` self.netuid = 99

### [PASS] No hardcoded keys (`no_hardcoded_keys`, security)
No hardcoded private key, mnemonic, or dev secret URI found.
- `.` scanned 53 files; secrets masked by omission

### [FAIL] .gitignore wallet/hotkey (`gitignore_wallet`, security)
.gitignore does not ignore wallets or hotkeys.
- `.gitignore:1` no wallet or hotkey pattern

### [WARN] Activity hint (`activity_hint`, activity)
Git HEAD is 158 days old (shallow clone; commit count is not meaningful). Unscored local hint; no network lookup.
- `.` git HEAD age 158 days (shallow clone)

> Static readiness only; a high score is not a launch guarantee.
