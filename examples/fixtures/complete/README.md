# Demo Subnet Fixture

A demo subnet that scores miner responses, shipped as an offline audit
fixture with no credentials and no network use.

## Installation
pip install -r requirements.txt

## Miner
Run the miner: python neurons/miner.py --netuid 1

## Validator
Run the validator: python neurons/validator.py --netuid 1

## Mechanism
The incentive mechanism scoring rewards correct responses. Scoring is
documented here and in docs/mechanism.md. Anti-gaming: sybil and
collusion checks, duplicate detection. Validators call set_weights.
Deployment: testnet netuid 1, mainnet netuid 2.
Docs: [mechanism](docs/mechanism.md)
