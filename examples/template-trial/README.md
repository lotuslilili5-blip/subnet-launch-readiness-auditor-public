# Template trial: the official subnet template, migrated and running

[`examples/chain-proof`](../chain-proof) runs our own example subnet. This folder
runs somebody else's code: the miner and the validator of the official
[`bittensor-subnet-template`](https://github.com/RaoFoundation/bittensor-subnet-template),
at commit `539b77c30d60dea236ab1c48a3bde7f495caf516`.

A copy is migrated with one command, `migrate apply --adapter --write`, and no line is
changed by hand. One miner and one validator then run on bittensor 10.5.0 and one of
each on 11.3, all four in one subnet of the official local chain, beside a third miner
that never answers. Each side has to come to fixed results: who was answered, the first
three scores, the weights on the chain, the miner's address on the chain, and no error in
the template's log. Two sides that fail alike do not count as the same.

The same migrated files run on both sides, because the template does not start on
bittensor 10.5.0 as it is: it uses names such as `bt.metagraph` that bittensor 9 still had.
The trial checks that too. On bittensor 10 the adapter only hands out the installed SDK's
own names.

The template's requirements name neither bittensor nor the packages that the adapter needs
beside bittensor 11 (`aiohttp`, `fastapi`, `uvicorn` and others). The workflow installs them
by name, and `migrate apply` lists the missing ones.

## What it does not show

It is a trial on a small local chain with worthless keys. It is not a subnet that somebody
operates, and the template's miner only doubles a number. It says nothing about the main
network, about load, or about any other subnet's code.

## Run it

**It runs the template's code, so use a machine that you can throw away.** The workflow
[`template-trial.yml`](../../.github/workflows/template-trial.yml) does it on one that
GitHub deletes afterwards, in a job without permissions or secrets. It needs Linux, Docker,
Python 3.12, and an environment for each SDK that also has the template's requirements:

```bash
python3 examples/template-trial/run.py TEMPLATE --docker --v10-python PYTHON --v11-python PYTHON
```

Exit code 0: everything came out as expected. Exit code 1: something did not, and the report
in `template-trial/` has both sides and the end of every log.

## Options instead of changes

The template's code stays as it is. The trial sets these on its command line:

- `--axon.external_ip 127.0.0.2`: the chain refuses 127.0.0.1 as an address.
- `--neuron.axon_off` for the validators, so that they do not ask each other.
- `--neuron.epoch_length 10` for the validators, so that they set weights within the first
  minute. The default is 100 blocks.
- `--neuron.epoch_length 1000000` for the miners: a miner of the template never sets weights,
  so past that number of blocks it would read the whole subnet again and again without a pause.
- `--logging.trace`: only there does the log say who was answered.
