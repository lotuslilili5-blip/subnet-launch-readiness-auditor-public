# Subnet Launch Readiness: 75.40/100

## ⚠ Maintenance risk: high (archived repository)

Repository is archived on its host (caller-supplied via --archived; an offline audit cannot detect archive status). The score below reflects static structure only and does not include maintenance risk: an archived template may be unmaintained and its dependencies stale.

- Static gate: below threshold 80.00 (exit 1) — 75.40/100
- Runtime not verified: target code was not executed, and SDK compatibility, network interaction, and live miner/validator behaviour were not checked. A passing static gate only means the scored evidence was found in this snapshot.
- Target: `../target`
- Points: 67.86/90.00 scored points; 75.40/100 = 67.86/90.00 x 100 (Docs 25 + Structure 25 + Tests/CI 20 + Security 20; activity unscored)
- Pass/Warn/Fail (including Activity): 12/6/2
- 19 scored checks. PASS = 1, WARN = 0.5, FAIL = 0. Hard failures override the threshold. Archive status is separate.

## Category subscores

| Category | Score | Max |
|---|---|---|
| Docs | 17.86 | 25 |
| Structure | 25.00 | 25 |
| Tests/CI | 15.00 | 20 |
| Security | 10.00 | 20 |
| Activity | hint only | 10 |

## Checks

### [PASS] README description (`readme_description`, docs)
README has a project description.
- `README.md:1` description paragraph

### [WARN] README setup (`readme_setup`, docs)
Setup heading found without a recognized setup command.
- `README.md:69` setup heading only

### [WARN] README miner (`readme_miner`, docs)
README mentions the miner but shows no run command for it (heading/tree/prose mention is not run documentation).
- `README.md:60` miner mention

### [WARN] README validator (`readme_validator`, docs)
README mentions the validator but shows no run command for it (heading/tree/prose mention is not run documentation).
- `README.md:61` validator mention

### [PASS] Dependencies versioned (`deps_versioned`, structure)
All 7 declared requirements carry a version specifier.
- `requirements.txt:1` versioned requirement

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
Protocol surface found (Synapse, HTTP/API, schema, btauth/1 signed requests via bittensor.http_auth or hotkey-signed headers, or wire-format definitions in a protocol module).
- `template/protocol.py:43` class Dummy subclasses Synapse

### [PASS] Reward logic (`reward_logic`, structure)
Reward or scoring function found.
- `template/base/validator.py:319` function update_scores

### [PASS] Tests (`tests`, tests_ci)
Found 6 test(s) with assertion/validation evidence.
- `tests/test_mock.py:11` test test_mock_subtensor

### [WARN] CI (`ci`, tests_ci)
CI exists but a supported test command was not identified.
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
- `README.md:156` NetUID value or environment reference

### [PASS] No hardcoded keys (`no_hardcoded_keys`, security)
No matches in scanned text.
- `.` 53 text files scanned, 0 skipped in inventory

### [FAIL] .gitignore wallet/hotkey (`gitignore_wallet`, security)
.gitignore does not ignore wallets or hotkeys.
- `.gitignore:1` no wallet or hotkey pattern

### [WARN] Activity hint (`activity_hint`, activity)
Git HEAD is 165 days old (304 commit(s)). Unscored local hint; no network lookup.
- `.` git HEAD age 165 days

> Static readiness only; a high score is not a launch guarantee.
