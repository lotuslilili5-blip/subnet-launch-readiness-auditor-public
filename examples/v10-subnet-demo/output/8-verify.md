# Bittensor 11 migration: verification

`work` · baseline `before` · bittensor 10.5.0 -> 11.3.16 · 7 Python files scanned

**Result: PASSED** — no bittensor 10 usage left, and the migration introduced no finding and broke no file.

> Static check: the code was scanned and compiled, never imported or run, so a pass says the code matches bittensor 11.3's API as written, not that the program works.

## Scaffold checks (3)

Files `migrate apply --scaffold` generated. Each server route must read the raw body and verify its signature before anything else; each client must send exactly the bytes it signed, bound to the receiving hotkey.

- `reverse_subnet/protocol_v11.py` (models): passed
- `reverse_subnet/protocol_v11_client.py` (client): passed
- `reverse_subnet/protocol_v11_server.py` (server): passed

## Logging

- `reverse_subnet/options.py:71` logging.basicConfig() configures logging

## Also check

No finding, and not counted: this code runs under 11.3, but a value may differ from what 10.x gave, a package it needs may no longer be installed or was not read, or a test may replace a name that the code no longer uses.

- `neurons/validator.py:58`
  No version_key, so 11.3 sends 0; bittensor 10.5.0 sent 10005000 by default. A subnet that sets WeightsVersionKey refuses weights with a lower key; where weights are committed first, the commit still reports success and they are dropped when they are revealed. Pass the key your subnet asks for: version_key=subtensor.query(bittensor.storage.SubtensorModule.WeightsVersionKey, [netuid]).
