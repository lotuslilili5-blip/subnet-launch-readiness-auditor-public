# Launch board: is it right?

`subnet-auditor PATH --netuid N` reads a subnet's code and its live settings and says before a
launch what the chain will do. This folder holds that against a real chain.

A subnet's owner can ask validators for a version key. Weights that come with a lower one are not
counted. Where weights are taken by commit and reveal, the commit succeeds all the same, so the
validator is told that all is well while its weights are lost.

[`run.py`](run.py) starts the official local chain, with one subnet that takes weights as they are
and one that takes them by commit and reveal. Four small validators set weights on both:

| Validator | SDK | Version key |
|---|---|---|
| [`named-key`](named-key/validator.py) | bittensor 10.5.0 | its own version, as the official template does |
| [`left-out-10`](left-out-10/validator.py) | bittensor 10.5.0 | none named, so the package sends its own: 10005000 |
| [`left-out-11`](left-out-11/validator.py) | bittensor 11.3 | none named, so the package sends 0 |
| [`asks-the-chain`](asks-the-chain/validator.py) | bittensor 11.3 | the one that the subnet asks for |

First the subnets ask for a key that is one too high for the first validator, then for exactly
its key. The board speaks before each round. Afterwards the chain's own storage says whose weights
are there. The board is right only if it said "accepted" and they are, or "not counted" and they
are not. A commit has to be accepted in each case, so that one refused for another reason counts for nothing. [The report](../../demo-reports/launch-board.md) has all 16 cases.

```bash
python3 examples/launch-board/run.py --docker    # Linux, Docker, Python 3.11 or newer; about four minutes
```

It installs the two official SDKs into a cache folder of its own. All keys are worthless ones that
everybody knows. Exit code 0: the board was right each time. Exit code 1: it was not.
[`launch-board.yml`](../../.github/workflows/launch-board.yml) runs it every week, and reads every
subnet of the main network twice at one block, with the board's own reader and with bittensor 11
([`tools/check_board.py`](../../tools/check_board.py)).

## What it does not show

It is a small local chain. It shows what the chain does with a version key, not whether any
subnet on the main network is configured well.
