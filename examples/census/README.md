# Census

How far are the subnets of the main network from bittensor 11? The chain itself holds the list: a subnet's owner can write the
address of a repository there. [`census.py`](census.py) reads every subnet at one block, clones each public repository into a
folder that is deleted again, and lets this tool do its work:

1. `migrate scan` counts what bittensor 11 breaks.
2. `migrate apply --adapter` migrates a copy, and `migrate verify --baseline` looks at it again: is anything left, or new?
3. The launch board (`--netuid`) says whether the chain accepts the version key that the code sends.

The result is [demo-reports/census.md](../../demo-reports/census.md). It holds totals only. Nobody asked these teams, so none is
named, and the script prints no names either.

```bash
python3 examples/census/census.py                # every subnet, about half an hour
python3 examples/census/census.py --only 1 2 3   # some
```

It needs git and the network, no key and no bittensor. Nothing from a repository is installed, imported or run. The numbers
move with the chain and with the repositories, so a later run gives others. The exit code is 1 when this tool failed on a
repository: that is a fault of the tool.
