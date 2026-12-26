# Subnet Launch Readiness: 70.11/100

## ⚠ Maintenance risk: high (archived repository)

Repository is archived on its host (caller-supplied via --archived; an offline audit cannot detect archive status). The score below reflects static structure only and does not include maintenance risk: an archived template may be unmaintained and its dependencies stale.

- Static gate: HARD FAIL (exit 2) — 70.11/100
- Runtime not verified: target code was not executed, and SDK compatibility, network interaction, and live miner/validator behaviour were not checked. A passing static gate only means the scored evidence was found in this snapshot.
- Target: `../target`
- Points: 63.10/90.00 scored points; 70.11/100 = 63.10/90.00 x 100 (Docs 25 + Structure 25 + Tests/CI 20 + Security 20; activity unscored)
- Pass/Warn/Fail (including Activity): 12/4/4
- 19 scored checks. PASS = 1, WARN = 0.5, FAIL = 0. Hard failures override the threshold. Archive status is separate.

## HARD FAIL

- Protocol: Only the official template's example protocol was found: a number that the miner doubles. Replace it with the subnet's own before a launch.

## Category subscores

| Category | Score | Max |
|---|---|---|
| Docs | 21.43 | 25 |
| Structure | 16.67 | 25 |
| Tests/CI | 15.00 | 20 |
| Security | 10.00 | 20 |
| Activity | hint only | 10 |

## Checks

### [PASS] README description (`readme_description`, docs)
README has a project description.
- `README.md:36` description paragraph

### [PASS] README setup (`readme_setup`, docs)
README leads to a document with setup instructions.
- `docs/running_on_staging.md:112` setup command

### [PASS] README miner (`readme_miner`, docs)
README leads to a document that shows how to run the miner.
- `docs/running_on_staging.md:301` documented miner command

### [PASS] README validator (`readme_validator`, docs)
README leads to a document that shows how to run the validator.
- `docs/running_on_staging.md:307` documented validator command

### [PASS] Dependencies versioned (`deps_versioned`, structure)
All 7 declared requirements carry a version specifier.
- `requirements.txt:1` versioned requirement

### [PASS] LICENSE (`license`, docs)
LICENSE file is present.
- `LICENSE:1` license file

### [WARN] Links (`links`, docs)
Documentation links that lead nowhere (a placeholder, or a file that is not there): 2 of 58. External links were not fetched.
- `contrib/CONTRIBUTING.md:75` broken relative link (missing contrib/TESTING.md)
- `contrib/CONTRIBUTING.md:200` broken relative link (missing contrib/DEBUGGING.md)

### [PASS] Miner entrypoint (`miner_entrypoint`, structure)
Entrypoint evidence found for miner at neurons/miner.py (neurons).
- `neurons/miner.py:169` miner entrypoint __main__ guard (neurons)
- `neurons/miner.py:46` reachable code references dendrite, metagraph, protocol

### [PASS] Validator entrypoint (`validator_entrypoint`, structure)
Entrypoint evidence found for validator at neurons/validator.py (neurons).
- `neurons/validator.py:64` validator entrypoint __main__ guard (neurons)
- `template/base/validator.py:62` used imported module references axon, dendrite, metagraph, reward, wallet

### [FAIL] Protocol (`protocol`, structure)
Only the official template's example protocol was found: a number that the miner doubles. Replace it with the subnet's own before a launch.
- `template/protocol.py:43` the template's example protocol

### [FAIL] Reward logic (`reward_logic`, structure)
Only the official template's example reward was found: it pays for a doubled number. Replace it with the subnet's own scoring before a launch.
- `template/validator/reward.py:35` the template's example reward

### [PASS] Tests (`tests`, tests_ci)
Found 6 test(s) with assertion/validation evidence.
- `tests/test_mock.py:11` test test_mock_subtensor

### [WARN] CI (`ci`, tests_ci)
CI exists but a supported test command was not identified.
- `.circleci/config.yml:1` CI file without an executed test command

### [WARN] Mechanism docs (`mechanism_docs`, docs)
Mechanism is mentioned without a full explanation.
- `README.md:28` documentation mention

### [FAIL] Anti-gaming (`anti_gaming`, security)
No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.
- `.` No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.

### [PASS] set_weights (`set_weights`, security)
Validator calls set_weights.
- `template/base/validator.py:272` set_weights call

### [PASS] Deployment NetUID (`deployment_netuid`, structure)
Deployment configuration names a NetUID value or environment variable.
- `docs/running_on_mainnet.md:135` NetUID 1

### [PASS] No hardcoded keys (`no_hardcoded_keys`, security)
No matches in scanned text.
- `.` 53 text files scanned, 0 skipped in inventory

### [FAIL] .gitignore wallet/hotkey (`gitignore_wallet`, security)
.gitignore does not ignore wallets or hotkeys.
- `.gitignore:1` no wallet or hotkey pattern

### [WARN] Activity hint (`activity_hint`, activity)
Git HEAD is 169 days old (shallow clone; commit count is not meaningful). Unscored local hint; no network lookup.
- `.` git HEAD age 169 days (shallow clone)

> Static readiness only; a high score is not a launch guarantee.
