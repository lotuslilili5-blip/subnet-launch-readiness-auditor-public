# Rehearsal: a subnet's own tests, before and after

```bash
python3 examples/rehearsal/run.py
```

[`tests/`](tests/test_subnet.py) holds seven tests as a team would write them for bittensor 10. Four are about scoring,
the texts, the protocol and amounts. Three start the [example subnet's](../v10-subnet) miner on this computer
and send it signed requests: a validator gets its answer, a stranger and a validator without a permit are refused.
Not one line of them knows of the migration.

`run.py` puts them into a copy of the example subnet and runs `migrate rehearse` twice:

1. as it is with bittensor 10, and migrated with the newest bittensor 11.3: all seven pass on both;
2. as it is on both versions: with 11.3 the tests do not even load. This is the check that the comparison
   notices a break.

It installs both official SDKs from PyPI into a temporary folder and takes about two minutes. It asks no chain and
needs no wallet: the tests make their own. bittensor's wallet has no package for Windows, so it runs on Linux and macOS.
[CI](../../.github/workflows/rehearsal.yml) repeats it when the adapter changes and every week.
