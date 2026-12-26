# Bittensor 11 migration: automatic rewrite

`adapter` · bittensor 10.5.0 -> 11.3.16 · written

| Findings before | Findings after | Files changed | Files added |
|---:|---:|---:|---:|
| 263 | 17 | 21 | 4 |

## Adapter

`bittensor_v10.py` becomes part of this repository. It keeps bittensor 10's names, arguments and results, on bittensor 10 and on 11.3, so the code that uses them stays as it is.

- `docs/stream_tutorial/bittensor_v10.py`: new, 11,010 lines, SHA-256 `e2105ea68fb050d9459beab1ce7ec08e66775508861f126add72b11c70ade6e6`
- `docs/stream_tutorial/bittensor_v10_net.py`: new, 1,812 lines, SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`
- `template/bittensor_v10.py`: new, 11,010 lines, SHA-256 `e2105ea68fb050d9459beab1ce7ec08e66775508861f126add72b11c70ade6e6`
- `template/bittensor_v10_net.py`: new, 1,812 lines, SHA-256 `d05413c0a596ad9ea730e1e319069421a976a1e868e75b4d410cf6437b468ea9`

An image or a package that lists its files one by one has to list these too.

Start these once before you rely on them. That they find the adapter rests on weaker signs:

- `template/api/get_query_axons.py`: template/api/dummy.py, beside it, imports template.protocol on line 22
- `tests/helpers.py`: tests/test_template_validator.py, beside it, imports template.base.validator on line 26
- `tests/test_mock.py`: tests/test_template_validator.py, beside it, imports template.base.validator on line 26

Not changed, though they use names that the adapter has:

- `verify/generate.py`: no finding says that it breaks, and a copy of the adapter would be needed for it alone

## Rewritten

### `docs/stream_tutorial/client.py` (1)

- L3 `import bittensor as bt` -> `import bittensor_v10 as bt`
- found there because it imports protocol on line 5

### `docs/stream_tutorial/config.py` (1)

- L1 `import bittensor as bt` -> `import bittensor_v10 as bt`
- found there because docs/stream_tutorial/miner.py imports it on line 16

### `docs/stream_tutorial/miner.py` (1)

- L11 `import bittensor as bt` -> `import bittensor_v10 as bt`
- found there because it imports protocol on line 15

### `docs/stream_tutorial/protocol.py` (1)

- L2 `import bittensor as bt` -> `import bittensor_v10 as bt`
- found there because docs/stream_tutorial/client.py imports it on line 5

### `neurons/miner.py` (1)

- L22 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template on line 25

### `neurons/validator.py` (1)

- L24 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.base.validator on line 27

### `template/api/dummy.py` (1)

- L20 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.protocol on line 22

### `template/api/get_query_axons.py` (1)

- L21 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because template/api/dummy.py, beside it, imports template.protocol on line 22

### `template/base/miner.py` (1)

- L24 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.base.neuron on line 26

### `template/base/neuron.py` (1)

- L21 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.utils.config on line 26

### `template/base/utils/weight_utils.py` (1)

- L3 `import bittensor` -> `from template import bittensor_v10 as bittensor`
- found there because template/base/validator.py imports it on line 32

### `template/base/validator.py` (1)

- L26 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.base.neuron on line 31

### `template/mock.py` (1)

- L5 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because template/base/neuron.py imports it on line 29

### `template/protocol.py` (1)

- L21 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because template/__init__.py imports it on line 31

### `template/utils/config.py` (1)

- L22 `import bittensor as bt` -> `from .. import bittensor_v10 as bt`
- found there because template/base/miner.py imports it on line 27

### `template/utils/uids.py` (1)

- L2 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because template/utils/__init__.py imports it on line 3

### `template/validator/forward.py` (1)

- L21 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports template.protocol on line 23

### `template/validator/reward.py` (1)

- L21 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because template/validator/__init__.py imports it on line 2

### `tests/helpers.py` (1)

- L19 `from bittensor import ( Balance, NeuronInfo, AxonInfo, PrometheusInfo, __ss58_format__, )` -> `from template.bittensor_v10 import Balance, NeuronInfo, AxonInfo, PrometheusInfo from bittensor import __ss58_format__`
- found there because tests/test_template_validator.py, beside it, imports template.base.validator on line 26

### `tests/test_mock.py` (1)

- L3 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because tests/test_template_validator.py, beside it, imports template.base.validator on line 26

### `tests/test_template_validator.py` (1)

- L22 `import bittensor as bt` -> `from template import bittensor_v10 as bt`
- found there because it imports neurons.validator on line 25, and through it template.base.validator

## Left for hand work

### B-UNKNOWN — bittensor name that 11.3 does not define (17)

Find the 11.3 replacement for this name, unless a later 11.3 release added it.

- `docs/stream_tutorial/config.py:12` `config.wallet.get("name", bt.defaults.wallet.name),`
  bittensor.defaults is not in bittensor 11.3.16, and not in 10.5.0 either.
- `docs/stream_tutorial/config.py:13` `config.wallet.get("hotkey", bt.defaults.wallet.hotkey),`
- `template/api/dummy.py:23` `from bittensor.subnets import SubnetsAPI`
  bittensor.subnets is not in bittensor 11.3.16, and not in 10.5.0 either.
- `template/api/dummy.py:26` `class DummyAPI(SubnetsAPI):`
- `template/base/neuron.py:83` `self.wallet = bt.MockWallet(config=self.config)`
  bittensor.MockWallet is not in bittensor 11.3.16, and not in 10.5.0 either.
- `tests/helpers.py:20` `from bittensor import __ss58_format__` (test file)
  bittensor.__ss58_format__ is not in bittensor 11.3.16, and not in 10.5.0 either.
- `tests/helpers.py:21` `from bittensor.mock.wallet_mock import MockWallet as _MockWallet` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
  bittensor.mock is not in bittensor 11.3.16, and 10.5.0 has no bittensor.mock.wallet_mock.
- `tests/helpers.py:22` `from bittensor.mock.wallet_mock import get_mock_coldkey as _get_mock_coldkey` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:23` `from bittensor.mock.wallet_mock import get_mock_hotkey as _get_mock_hotkey` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- `tests/helpers.py:24` `from bittensor.mock.wallet_mock import get_mock_keypair as _get_mock_keypair` → `11.3 has no mock chain or mock wallet. Test against a local node, bittensor.Subtensor("local"), or put a unittest.mock.MagicMock() with the answers you need in the client's place (not spec=bittensor.Subtensor: only an instance has the groups such as .neurons).` (test file)
- … and 7 more (see --json)

## Also check

No finding, and not counted: this code runs under 11.3, but a value may differ from what 10.x gave, a package it needs may no longer be installed or was not read, or a test may replace a name that the code no longer uses.

- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed aiohttp; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.
- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed fastapi; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.
- `docs/stream_tutorial/client.py:40`
  Installing bittensor 10 also installed uvicorn; installing 11.3 does not, and no dependency file here declares it. Add it to your requirements, unless another package you install brings it.

## Diff

The adapter's own files are not shown, and lines that look like keys or seed phrases are shown as <redacted>; --diff FILE writes the exact patch.

```diff
--- a/docs/stream_tutorial/client.py
+++ b/docs/stream_tutorial/client.py
@@ -1,6 +1,6 @@
 import argparse
 import asyncio
-import bittensor as bt
+import bittensor_v10 as bt
 
 from protocol import StreamPrompting
 
--- a/docs/stream_tutorial/config.py
+++ b/docs/stream_tutorial/config.py
@@ -1,4 +1,4 @@
-import bittensor as bt
+import bittensor_v10 as bt
 import argparse
 import os
 
--- a/docs/stream_tutorial/miner.py
+++ b/docs/stream_tutorial/miner.py
@@ -8,7 +8,7 @@
 from functools import partial
 from starlette.types import Send
 
-import bittensor as bt
+import bittensor_v10 as bt
 from transformers import GPT2Tokenizer
 from typing import List, Dict, Tuple, Union, Callable, Awaitable
 
--- a/docs/stream_tutorial/protocol.py
+++ b/docs/stream_tutorial/protocol.py
@@ -1,5 +1,5 @@
 import pydantic
-import bittensor as bt
+import bittensor_v10 as bt
 
 from abc import ABC, abstractmethod
 from typing import List, Union, Callable, Awaitable
--- a/neurons/miner.py
+++ b/neurons/miner.py
@@ -19,7 +19,7 @@
 
 import time
 import typing
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 # Bittensor Miner Template:
 import template
--- a/neurons/validator.py
+++ b/neurons/validator.py
@@ -21,7 +21,7 @@
 import time
 
 # Bittensor
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 # import base validator class which takes care of most of the boilerplate
 from template.base.validator import BaseValidatorNeuron
--- a/template/api/dummy.py
+++ b/template/api/dummy.py
@@ -17,7 +17,7 @@
 # OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER
 # DEALINGS IN THE SOFTWARE.
 
-import bittensor as bt
+from template import bittensor_v10 as bt
 from typing import List, Optional, Union, Any, Dict
 from template.protocol import Dummy
 from bittensor.subnets import SubnetsAPI
--- a/template/api/get_query_axons.py
+++ b/template/api/get_query_axons.py
@@ -18,7 +18,7 @@
 # DEALINGS IN THE SOFTWARE.
 import numpy as np
 import random
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 
 async def ping_uids(dendrite, metagraph, uids, timeout=3):
--- a/template/base/miner.py
+++ b/template/base/miner.py
@@ -21,7 +21,7 @@
 import argparse
 import traceback
 
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 from template.base.neuron import BaseNeuron
 from template.utils.config import add_miner_args
--- a/template/base/neuron.py
+++ b/template/base/neuron.py
@@ -18,7 +18,7 @@
 import copy
 import typing
 
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 from abc import ABC, abstractmethod
 
--- a/template/base/utils/weight_utils.py
+++ b/template/base/utils/weight_utils.py
@@ -1,6 +1,6 @@
 import numpy as np
 from typing import Tuple, List, Union, Any
-import bittensor
+from template import bittensor_v10 as bittensor
 from numpy import ndarray, dtype, floating, complexfloating
 
 U32_MAX = 4294967295
--- a/template/base/validator.py
+++ b/template/base/validator.py
@@ -23,7 +23,7 @@
 import asyncio
 import argparse
 import threading
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 from typing import List, Union
 from traceback import print_exception
--- a/template/mock.py
+++ b/template/mock.py
@@ -2,7 +2,7 @@
 
 import asyncio
 import random
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 from typing import List
 
--- a/template/protocol.py
+++ b/template/protocol.py
@@ -18,7 +18,7 @@
 # DEALINGS IN THE SOFTWARE.
 
 import typing
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 # TODO(developer): Rewrite with your protocol definition.
 
--- a/template/utils/config.py
+++ b/template/utils/config.py
@@ -19,7 +19,7 @@
 import os
 import subprocess
 import argparse
-import bittensor as bt
+from .. import bittensor_v10 as bt
 from .logging import setup_events_logger
 
 
--- a/template/utils/uids.py
+++ b/template/utils/uids.py
@@ -1,5 +1,5 @@
 import random
-import bittensor as bt
+from template import bittensor_v10 as bt
 import numpy as np
 from typing import List
 
--- a/template/validator/forward.py
+++ b/template/validator/forward.py
@@ -18,7 +18,7 @@
 # DEALINGS IN THE SOFTWARE.
 
 import time
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 from template.protocol import Dummy
 from template.validator.reward import get_rewards
--- a/template/validator/reward.py
+++ b/template/validator/reward.py
@@ -18,7 +18,7 @@
 # DEALINGS IN THE SOFTWARE.
 import numpy as np
 from typing import List
-import bittensor as bt
+from template import bittensor_v10 as bt
 
 
 def reward(query: int, response: int) -> float:
--- a/tests/helpers.py
+++ b/tests/helpers.py
@@ -16,13 +16,8 @@
 # DEALINGS IN THE SOFTWARE.
 
 from typing import Union
-from bittensor import (
-    Balance,
-    NeuronInfo,
-    AxonInfo,
-    PrometheusInfo,
-    __ss58_format__,
-)
+from template.bittensor_v10 import Balance, NeuronInfo, AxonInfo, PrometheusInfo
+from bittensor import __ss58_format__
 from bittensor.mock.wallet_mock import MockWallet as _MockWallet
 from bittensor.mock.wallet_mock import get_mock_coldkey as _get_mock_coldkey
 from bittensor.mock.wallet_mock import get_mock_hotkey as _get_mock_hotkey
--- a/tests/test_mock.py
+++ b/tests/test_mock.py
@@ -1,6 +1,6 @@
 import pytest
 import asyncio
-import bittensor as bt
+from template import bittensor_v10 as bt
 from prompting.mock import MockDendrite, MockMetagraph, MockSubtensor
 from prompting.protocol import PromptingSynapse
 
--- a/tests/test_template_validator.py
+++ b/tests/test_template_validator.py
@@ -19,7 +19,7 @@
 import sys
 import unittest
 
-import bittensor as bt
+from template import bittensor_v10 as bt
 import torch
 
 from neurons.validator import Validator
```
