# Bittensor 11 migration: automatic rewrite

`adapter` · bittensor 10.5.0 -> 11.3.16 · written

| Findings before | Findings after | Files changed | Files added |
|---:|---:|---:|---:|
| 40 | 0 | 4 | 2 |

## Adapter

`bittensor_v10.py` becomes part of this repository. It keeps bittensor 10's names, arguments and results, on bittensor 10 and on 11.3, so the code that uses them stays as it is.

- `reverse_subnet/bittensor_v10.py`: new, 11,029 lines, SHA-256 `b498592730eebc908d6b386d2899eeff6b80ae09e101ee1c65da7c4e3bc2f4a8`
- `reverse_subnet/bittensor_v10_net.py`: new, 1,812 lines, SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`

An image or a package that lists its files one by one has to list these too.

## Rewritten

### `neurons/miner.py` (1)

- L7 `import bittensor as bt` -> `from reverse_subnet import bittensor_v10 as bt`
- found there because it imports reverse_subnet.protocol on line 9

### `neurons/validator.py` (1)

- L8 `import bittensor as bt` -> `from reverse_subnet import bittensor_v10 as bt`
- found there because it imports reverse_subnet.protocol on line 10

### `requirements.txt` (5)

- L1 `bittensor==10.5.0` -> `bittensor>=11.3.16,<11.4`
- L1 added `aiohttp>=3.13.4,<4.0` (neurons/miner.py:17 needs aiohttp, which bittensor 10 installed and 11.3 does not)
- L1 added `fastapi>=0.110.1` (neurons/miner.py:17 needs fastapi, which bittensor 10 installed and 11.3 does not)
- L1 added `numpy>=2.0.1,<3.0.0` (neurons/miner.py:7 needs numpy, which bittensor 10 installed and 11.3 does not)
- L1 added `uvicorn>=0.20.0` (neurons/miner.py:17 needs uvicorn, which bittensor 10 installed and 11.3 does not)

### `reverse_subnet/protocol.py` (1)

- L5 `import bittensor as bt` -> `from reverse_subnet import bittensor_v10 as bt`
- found there because neurons/miner.py imports it on line 9

## Diff

The adapter's own files are not shown, and lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact patch.

```diff
--- a/neurons/miner.py
+++ b/neurons/miner.py
@@ -4,7 +4,7 @@
 import time
 import typing
 
-import bittensor as bt
+from reverse_subnet import bittensor_v10 as bt
 
 from reverse_subnet.protocol import Reverse
 
--- a/neurons/validator.py
+++ b/neurons/validator.py
@@ -5,7 +5,7 @@
 import random
 import string
 
-import bittensor as bt
+from reverse_subnet import bittensor_v10 as bt
 
 from reverse_subnet.protocol import Reverse
 
--- a/requirements.txt
+++ b/requirements.txt
@@ -1 +1,5 @@
-bittensor==10.5.0
+bittensor>=11.3.16,<11.4
+aiohttp>=3.13.4,<4.0
+fastapi>=0.110.1
+numpy>=2.0.1,<3.0.0
+uvicorn>=0.20.0
--- a/reverse_subnet/protocol.py
+++ b/reverse_subnet/protocol.py
@@ -2,7 +2,7 @@
 
 import typing
 
-import bittensor as bt
+from reverse_subnet import bittensor_v10 as bt
 
 
 class Reverse(bt.Synapse):
```
