# The official subnet template, migrated, on one chain with bittensor 10 and 11

[`RaoFoundation/bittensor-subnet-template`](https://github.com/RaoFoundation/bittensor-subnet-template) at `539b77c30d60dea236ab1c48a3bde7f495caf516`, migrated with one command. Its own miner and validator ran on bittensor 10.5.0 (Python 3.12.16) and on bittensor 11.3.16 (Python 3.12.16), all four in one subnet of the official local chain (runtime 601).

**Result: THE SAME.**

> This is a trial that we ran on a small local chain with worthless keys. It is not a subnet that somebody operates, and the template's miner only doubles a number. It says nothing about the main network, about load, or about any other subnet's code.

| What | Expected | On bittensor 10 | On bittensor 11 | |
|---|---|---|---|---|
| validators that the miner answered | `["val10", "val11"]` | `["val10", "val11"]` | `["val10", "val11"]` | same |
| first scores of the validator | `[{"miner10": 0.1, "miner11": 0.1, "silent": 0.0}, {"miner10": 0.19, "miner11": 0.19, "silent": 0.0}, {"miner10": 0.271, "miner11": 0.271, "silent": 0.0}]` | `[{"miner10": 0.1, "miner11": 0.1, "silent": 0.0}, {"miner10": 0.19, "miner11": 0.19, "silent": 0.0}, {"miner10": 0.271, "miner11": 0.271, "silent": 0.0}]` | `[{"miner10": 0.1, "miner11": 0.1, "silent": 0.0}, {"miner10": 0.19, "miner11": 0.19, "silent": 0.0}, {"miner10": 0.271, "miner11": 0.271, "silent": 0.0}]` | same |
| the validator says that it set its weights | `true` | `true` | `true` | same |
| weights of the validator on the chain | `{"miner10": 65535, "miner11": 65535}` | `{"miner10": 65535, "miner11": 65535}` | `{"miner10": 65535, "miner11": 65535}` | same |
| address of the miner on the chain | `{"ip": 2130706434, "ip_type": 4, "protocol": 4, "version": 10005000}` | `{"ip": 2130706434, "ip_type": 4, "protocol": 4, "version": 10005000}` | `{"ip": 2130706434, "ip_type": 4, "protocol": 4, "version": 10005000}` | same |
| neurons that still run at the end | `2` | `2` | `2` | same |
| errors that the template wrote into its log | `[]` | `[]` | `[]` | same |

The third miner, `silent`, never answers, so its score has to stay 0.

The template does not start on bittensor 10.5.0 as it is: it uses names that bittensor 9 still had (`AttributeError: module 'bittensor' has no attribute 'metagraph'. Did you mean: 'Metagraph'?`). So the migrated files ran on both sides. On bittensor 10 the adapter only hands out the names of the installed SDK.

## What the command changed

`python3 -m auditor migrate apply DIR --adapter --write`: 262 findings before, 17 after, 21 files changed. No line was changed by hand. Besides the added adapter files:

```diff
# docs/stream_tutorial/client.py
- import bittensor as bt
+ import bittensor_v10 as bt
# docs/stream_tutorial/config.py
- import bittensor as bt
+ import bittensor_v10 as bt
# docs/stream_tutorial/miner.py
- import bittensor as bt
+ import bittensor_v10 as bt
# docs/stream_tutorial/protocol.py
- import bittensor as bt
+ import bittensor_v10 as bt
# neurons/miner.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# neurons/validator.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/api/dummy.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/api/get_query_axons.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/base/miner.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/base/neuron.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/base/utils/weight_utils.py
- import bittensor
+ from template import bittensor_v10 as bittensor
# template/base/validator.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/mock.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/protocol.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/utils/config.py
- import bittensor as bt
+ from .. import bittensor_v10 as bt
# template/utils/uids.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/validator/forward.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# template/validator/reward.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# tests/helpers.py
+ from template.bittensor_v10 import Balance, NeuronInfo, AxonInfo, PrometheusInfo
+ from bittensor import __ss58_format__
- from bittensor import (
-     Balance,
-     NeuronInfo,
-     AxonInfo,
-     PrometheusInfo,
-     __ss58_format__,
- )
# tests/test_mock.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
# tests/test_template_validator.py
- import bittensor as bt
+ from template import bittensor_v10 as bt
```

Left for a person, and nothing that this miner and validator needed:

- `docs/stream_tutorial/config.py:12 B-UNKNOWN`
- `docs/stream_tutorial/config.py:13 B-UNKNOWN`
- `template/api/dummy.py:23 B-UNKNOWN`
- `template/api/dummy.py:26 B-UNKNOWN`
- `template/base/neuron.py:83 B-UNKNOWN`
- `tests/helpers.py:20 B-UNKNOWN`
- `tests/helpers.py:21 B-UNKNOWN`
- `tests/helpers.py:22 B-UNKNOWN`
- `tests/helpers.py:23 B-UNKNOWN`
- `tests/helpers.py:24 B-UNKNOWN`
- `tests/helpers.py:25 B-UNKNOWN`
- `tests/helpers.py:31 B-UNKNOWN`
- `tests/helpers.py:34 B-UNKNOWN`
- `tests/helpers.py:115 B-UNKNOWN`
- `tests/helpers.py:123 B-UNKNOWN`
- `tests/helpers.py:124 B-UNKNOWN`
- `tests/test_mock.py:10 B-UNKNOWN`

## What ran

- chain: `ghcr.io/raofoundation/subtensor-localnet@sha256:4615833058d65418e1cd36bab562669a6d59766c0fc35c7794e40e334d69caaf`
- `bittensor_v10.py`: SHA-256 `e2105ea68fb050d9459beab1ce7ec08e66775508861f126add72b11c70ade6e6`
- `bittensor_v10_net.py`: SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`
