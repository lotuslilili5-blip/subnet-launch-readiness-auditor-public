# The launch board, held against a real chain

**The board was right in 16 of 16 cases.** In 3 of them the weights were lost although the validator had been told that they were sent.

> Made by `python3 examples/launch-board/run.py --docker` on the official local chain (runtime 601) with bittensor 10.5.0 and 11.3.16, small validators and worthless keys. It shows what the chain does with a version key. It says nothing about any subnet on the main network.

The board read each validator's code and the chain before anything was sent. Then the validator ran, and the chain's storage was read.

| The subnet asks for | takes weights | Validator | The board said | The validator was told | Its weights |
|---|---|---|---|---|---|
| 1024 | as they are | bittensor 10, sends its version 1023 | **not counted** | an error | **lost** |
| 1024 | as they are | bittensor 10, names no key | accepted | success | counted |
| 1024 | as they are | bittensor 11, names no key | **not counted** | an error | **lost** |
| 1024 | as they are | bittensor 11, sends the key that the chain asks for | accepted | success | counted |
| 1024 | commit and reveal | bittensor 10, sends its version 1023 | **not counted** | success | **lost** |
| 1024 | commit and reveal | bittensor 10, names no key | accepted | success | counted |
| 1024 | commit and reveal | bittensor 11, names no key | **not counted** | success | **lost** |
| 1024 | commit and reveal | bittensor 11, sends the key that the chain asks for | accepted | success | counted |
| 1023 | as they are | bittensor 10, sends its version 1023 | accepted | success | counted |
| 1023 | as they are | bittensor 10, names no key | accepted | success | counted |
| 1023 | as they are | bittensor 11, names no key | **not counted** | an error | **lost** |
| 1023 | as they are | bittensor 11, sends the key that the chain asks for | accepted | success | counted |
| 1023 | commit and reveal | bittensor 10, sends its version 1023 | accepted | success | counted |
| 1023 | commit and reveal | bittensor 10, names no key | accepted | success | counted |
| 1023 | commit and reveal | bittensor 11, names no key | **not counted** | success | **lost** |
| 1023 | commit and reveal | bittensor 11, sends the key that the chain asks for | accepted | success | counted |

What the validators were told in words:

- `Subtensor returned `SubstrateRequestException(Invalid Transaction)` error. This means: `Custom error: 255 | Please consult https://docs.bittensor.com/errors/custom`.`
- `The node rejected the extrinsic as a bad request (unclassified validity failure).`

Chain: `ghcr.io/raofoundation/subtensor-localnet@sha256:4615833058d65418e1cd36bab562669a6d59766c0fc35c7794e40e334d69caaf`
