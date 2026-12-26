# bittensor 11, for AI coding tools

Most models learned bittensor 10 and write calls that bittensor 11 does not have. Copy what is below the line into the
instructions file of your repository (`AGENTS.md`, `CLAUDE.md`, `.cursor/rules` or the like). A test of this repository
holds every name and every piece of code in it against the official packages, 10.5.0 and 11.3.16.

---

## bittensor in this repository

This repository uses bittensor 11.3. Do not write bittensor's API from memory: most of what you remember is bittensor 10.

- Not sure of a name? `subnet-auditor migrate lookup NAME`. An error? `subnet-auditor migrate lookup "THE ERROR MESSAGE"`. It says what the
  name is in 10 and in 11, with its arguments. (`uv tool install git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public`)
- After a change: `subnet-auditor migrate scan .` lists by file and line what bittensor 11 does not have.
- If the code has `import bittensor_v10 as bt`, that file answers with bittensor 10's names on bittensor 11. In such a file
  write bittensor 10's API, do not edit `bittensor_v10.py`, and do not mix in names of 11, except on `subtensor.v11`.

In a file that has `import bittensor`:

```python
import bittensor

wallet = bittensor.Wallet(name="validator", hotkey="default")
subtensor = bittensor.Subtensor("finney")

metagraph = subtensor.subnets.metagraph(1)
stakes = {neuron.hotkey: neuron.total_stake for neuron in metagraph.neurons}
settings = subtensor.subnets.subnet_hyperparameters(1)

intent = bittensor.SetWeights(netuid=1, uids=[0, 1], weights=[0.4, 0.6], version_key=0)
result = subtensor.execute(intent, wallet)
result.raise_for_failure()
```

| bittensor 10 | bittensor 11 |
|---|---|
| `bittensor.AsyncSubtensor` | `async with bittensor.Subtensor(network) as client:`, then `await` its calls |
| `bittensor.Subtensor.get_current_block` | `bittensor.Subtensor.block`, a property |
| `bittensor.Subtensor.metagraph` | `bittensor.Subtensor.subnets.metagraph`; `S`, `uids`, `axons` are fields of its `neurons` |
| `bittensor.Subtensor.set_weights` | the intent `bittensor.SetWeights`, run with `bittensor.Subtensor.execute` |
| `bittensor.Subtensor.transfer` | the intent `bittensor.Transfer` |
| `bittensor.Subtensor.add_stake` | the intent `bittensor.AddStake` |
| `bittensor.Subtensor.unstake` | the intent `bittensor.RemoveStake` |
| `bittensor.Subtensor.serve_axon` | the intent `bittensor.ServeAxon` |
| `bittensor.logging` | Python's own `logging` |
| `bittensor.Config` | `argparse`, or your own settings |
| `bittensor.Axon`, `bittensor.Dendrite`, `bittensor.Synapse` | your own HTTP server and client; `bittensor.http_auth` signs and verifies requests |

Four that fail without an error, or cost money:

- **`version_key`.** Bittensor 10 sent its own version, 10005000, with the weights; 11 sends 0. Where the subnet sets a weights version, pass
  that number. With commit-reveal the commit succeeds and the weights are dropped later.
- **`bittensor.UnstakeAll` is not bittensor 10's `unstake_all`.** It sells on every subnet, with no price limit. For one subnet:
  `bittensor.RemoveStake(hotkey_ss58=hotkey, netuid=1, amount_alpha="all", rate_tolerance=0.005)`.
- **Price limits.** Staking and unstaking tolerate 5 % by default; bittensor 10 used 0.5 % where it was asked for a limit.
- **Failure is a result.** `execute` returns an object; check `.success` or call `.raise_for_failure()`.

Never write code that signs or sends a transaction on the main network in a test.
