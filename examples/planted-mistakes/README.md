# Planted mistakes

A check that finds nothing says little, unless it is known to find something when there is something. So [`run.py`](run.py)
plants small mistakes in the adapter, one at a time and at random places, and runs the published checks on each until one of
them notices: first the questions that need no chain, then messages between miners and validators, then the whole
[chain proof](../chain-proof/README.md) on a fresh local chain.

The result is [demo-reports/planted-mistakes.md](../../demo-reports/planted-mistakes.md): how many were noticed, by which
check, and every one that was not, with the reason.

We did it twice. After [the first run](../../demo-reports/planted-mistakes-first.md) we read what had gone unnoticed and
added questions of those kinds. The second run plants other mistakes, drawn anew after the questions were written, so its
result is not one that we had practised for.

```bash
python3 examples/planted-mistakes/run.py --no-chain --count 10    # a few minutes, without Docker
python3 examples/planted-mistakes/run.py --part 1/20 --out 1.json # a twentieth of the 200, with the chain: an hour or so
```

It needs Linux, Python 3.11 or newer and, for the chain, Docker. [CI](../../.github/workflows/planted-mistakes.yml) does all
200 on 20 machines. In the second run one of them was lost on the way, with a mistake that made a loop without an end; its
ten were done again, now with a limit of memory for each program. The mistakes are drawn by chance from a fixed seed, so everybody gets the same ones; another `--seed`
gives others. Each machine also runs all checks on a copy without a mistake, where none may raise an alarm.

[`notes.json`](notes.json) holds what we found when we read the ones that nobody noticed.
