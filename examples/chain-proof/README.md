# Chain proof: does a migrated subnet behave the same?

`migrate apply --adapter` puts two adapter files into a repository, so code
written for bittensor 10 runs on bittensor 11.3 with only its import lines
changed. This folder checks that claim against a real chain: everything is done
twice, once with the official bittensor 10.5.0 and once with the adapter on
11.3.16, and the results are compared.

The report of the last run in CI: [`demo-reports/chain-proof.md`](../../demo-reports/chain-proof.md)
([all comparisons by name](../../demo-reports/chain-proof.json)).

## Run it

It needs Linux, Docker, Python 3.11 or newer and about ten minutes. It needs no
wallet, no key and no account:

```bash
python3 examples/chain-proof/run.py --docker
```

Both official SDKs are installed from PyPI into folders of their own
(`~/.cache/slra`), and the official local chain is started in Docker (the image
is pinned by its hash). The report is written to `chain-proof/`. Exit code 0:
everything was compared and is the same, apart from the known differences that
the report lists. Exit code 1: something is not.

One thing comes from outside. Weights that are locked until a certain time are opened by the
chain itself, with public random numbers that its nodes get from the servers of
[drand](https://drand.love). A server that does not answer at the start is left out. If the
numbers still come too late for the chain, the report says "not compared" and why, and the exit
code is 1. `--no-random-numbers` accepts just that, for a computer without internet.

The same check runs on GitHub whenever the adapter or this folder changes, and every week,
with 11.3.16 and with the newest release of 11.3:
[`chain-proof.yml`](../../.github/workflows/chain-proof.yml).
Every day it runs on the chain's newest builds for the development, the test and the
main network ([`early-warning.yml`](../../.github/workflows/early-warning.yml);
`--docker --build testnet` does that by hand).
On 2026-12-25 that was 11.3.17, with the same result. To try a release yourself, install
it with what the adapter needs into an environment and name it with
`--v11-python PATH`.

## What is compared

| Part | Script | What |
|---|---|---|
| Reads | `auditor migrate prove` | every read that the adapter offers, through both clients, at one block; every field of the metagraph; amounts, keys, wallets, logging and helper functions |
| Raw reads | [`raw.py`](raw.py) | every storage item and every constant that the chain has, read by name; whole blocks; and, as a small chain does not hold every kind of value, 8 random values of every type that it can store, hand out or take in a call |
| Writes | [`writes.py`](writes.py) | weights (shares, whole numbers, arrays, bad input, a second mechanism), weights that are committed and revealed, addresses and commitments: what the call returns, and what the chain holds after it |
| Payments | [`payments.py`](payments.py) | transfers, registrations, and calls that a subnet builds, signs and sends itself, good ones and refused ones: what comes back, where the money went, and what every account holds after it, to the last unit |
| Subnet | [`subnet.py`](subnet.py) | the [example subnet](../v10-subnet) with a miner and a validator on each SDK, all four in one subnet: the scores, the weights on the chain, and who answered whom |
| Messages | [`interop.py`](interop.py) | good and bad requests in all four pairs of old and new validator and miner: what each side sees |

An answer counts only if there is one. Where bittensor 10 itself ran out of time or lost the
connection, the report says "not compared", also when the adapter did just the same.

`raw.py` and `interop.py` need no wallet, so each also runs on its own. `raw.py` can
ask any chain, the main network too:

```bash
python3 examples/chain-proof/raw.py --network finney --entries 2
```

[`chain.py`](chain.py) fills the fresh chain first, with bittensor 10.5.0: four
subnets, ten neurons in the first one, with stakes, weights, identities,
addresses, child keys and commitments. For the payments each SDK gets accounts
of its own, and all begin with the same money. All keys there are public
development keys.

## What it does not show

- It is a small test chain. `migrate prove --netuid N` asks the same questions
  about your own subnet on the main network, read only.
- Only the example's code runs here, never the code of another repository. A
  green run says that the calls above behave the same, not that your subnet does.
- Calls that the adapter leaves out (staking, crowdloans and proxies, among
  others) raise an error that names the bittensor 11 call to use. They are not
  compared.
