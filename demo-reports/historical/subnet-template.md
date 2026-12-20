> **HISTORICAL — not a current result.** Generated on 2026-12-16 by an earlier development revision of the auditor, at threshold 70, against a target checkout whose commit was not recorded. Not re-run or re-verified with the current auditor. See [README.md](README.md).

# Subnet Launch Readiness: 58.40/100

- Archive status: unknown (not supplied; an offline audit cannot detect it — pass `--archived` when the host marks the repository archived)
- Static gate: below threshold 70.00 (exit 1) — 58.40/100
- Runtime not verified: target code was not executed, and SDK compatibility, network interaction, and live miner/validator behaviour were not checked. A passing static gate only means the scored evidence was found in this snapshot.
- Target: `demo-repos/subnet-template`
- Points: 52.56/90.00 scored points; 58.40/100 = 52.56/90.00 x 100 (Docs 25 + Structure 25 + Tests/CI 20 + Security 20; activity unscored)
- Pass/Warn/Fail: 12/3/5

## Category subscores

| Category | Score | Max |
|---|---|---|
| Docs | 19.64 | 25 |
| Structure | 22.92 | 25 |
| Tests/CI | 0.00 | 20 |
| Security | 10.00 | 20 |
| Activity | hint only | 10 |

## Checks

### [PASS] README description (`readme_description`, docs)
README has a project description.
- `README.md:3` description paragraph

### [PASS] README setup (`readme_setup`, docs)
Setup instructions are documented.
- `README.md:60` section Setup Instructions

### [PASS] README miner (`readme_miner`, docs)
README documents how to run the miner.
- `README.md:142` BT_NO_PARSE_CLI_ARGS=0 python miner.py --wallet.name WALLET_NAME --wallet.hotkey HOTKEY --netuid NETUID --axon.port 8901 --subtensor.network NETWORK

### [PASS] README validator (`readme_validator`, docs)
README documents how to run the validator.
- `README.md:157` BT_NO_PARSE_CLI_ARGS=0 python validator.py --wallet.name WALLET_NAME --wallet.hotkey HOTKEY --netuid NETUID --subtensor.network NETWORK

### [PASS] Dependencies versioned (`deps_versioned`, structure)
All 1 declared requirements carry a version specifier.
- `requirements.txt:1` versioned requirement bittensor

### [FAIL] LICENSE (`license`, docs)
LICENSE file is missing.
- `.` LICENSE file is missing.

### [WARN] Links (`links`, docs)
At least one documentation link is a placeholder or points at a relative target missing on disk. External links were not fetched.
- `README.md:237` broken relative link (missing LICENSE): LICENSE

### [PASS] Miner entrypoint (`miner_entrypoint`, structure)
Entrypoint evidence found for miner at miner.py (root).
- `miner.py:165` miner entrypoint __main__ guard (root)
- `miner.py:16` reachable code references axon, dendrite, metagraph, wallet

### [PASS] Validator entrypoint (`validator_entrypoint`, structure)
Entrypoint evidence found for validator at validator.py (root).
- `validator.py:220` validator entrypoint __main__ guard (root)
- `validator.py:18` reachable code references axon, dendrite, metagraph, wallet

### [PASS] Protocol (`protocol`, structure)
Protocol surface found (Synapse, HTTP/API, schema, btauth, or wire-format definitions in a protocol module).
- `protocol.py:2` imports Synapse

### [WARN] Reward logic (`reward_logic`, structure)
Reward logic is described in docs but no scoring function was found.
- `README.md:206` documentation mention

### [FAIL] Tests (`tests`, tests_ci)
No test files found.
- `.` No test files found.

### [FAIL] CI (`ci`, tests_ci)
No CI configuration found.
- `.` No CI configuration found.

### [PASS] Mechanism docs (`mechanism_docs`, docs)
Mechanism or incentive section explains the scoring design.
- `README.md:206` mechanism section

### [FAIL] Anti-gaming (`anti_gaming`, security)
No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.
- `.` No sybil, weight-copy, commit-reveal, or similar anti-gaming control found.

### [PASS] set_weights (`set_weights`, security)
Validator calls set_weights.
- `validator.py:188` set_weights call

### [PASS] Deployment NetUID (`deployment_netuid`, structure)
Deployment configuration names a NetUID value or environment variable.
- `README.md:122` btcli s register --wallet.name mywallet --wallet.hotkey miner_hotkey --subtensor.network NETWORK --netuid NETUID

### [PASS] No hardcoded keys (`no_hardcoded_keys`, security)
No hardcoded private key, mnemonic, or dev secret URI found.
- `.` scanned 6 files; secrets masked by omission

### [FAIL] .gitignore wallet/hotkey (`gitignore_wallet`, security)
.gitignore does not ignore wallets or hotkeys.
- `.gitignore:1` no wallet or hotkey pattern

### [WARN] Activity hint (`activity_hint`, activity)
Git HEAD is 208 days old (shallow clone; commit count is not meaningful). Unscored local hint; no network lookup.
- `.` git HEAD age 208 days (shallow clone)

> Static readiness only; a high score is not a launch guarantee.
