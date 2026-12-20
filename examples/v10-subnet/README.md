# Example bittensor 10 subnet (for the migration demo)

A small subnet written for bittensor 10.5.0, made up for this repository so
the migration demo has something real to migrate: validators send random
text and miners send it back reversed.

- `reverse_subnet/protocol.py`: the `Reverse` Synapse (`text` in, `reversed_text` out)
- `neurons/miner.py`: an axon with forward, blacklist and priority functions,
  and a metagraph synced every 100 blocks
- `neurons/validator.py`: a dendrite query, scores, and `set_weights` on an
  `AsyncSubtensor`
- `requirements.txt`: `bittensor==10.5.0`

It uses what most bittensor 10 subnets use (`bt.Config` and `add_args`,
`bt.logging`, Synapse, axon, dendrite, metagraph arrays, `set_weights`), so
each kind of migration task appears at least once. It has never run on a
chain and is not meant to: it is input for
[`examples/v10-subnet-demo`](../v10-subnet-demo/README.md), which migrates
it to bittensor 11.1.0.
