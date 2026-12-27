# Rewards that are held back

How often does a subnet begin to hold back its miners' rewards, and could the public code have told? [`study.py`](study.py)
counts it over 90 days for every subnet of the main network, in totals:

1. From the chain: every twelve hours, which part of the miners' rewards each subnet held back, by its weights
   (`MinerBurned`) and by its owner's split of all rewards (`SubnetEmissionWeights`).
2. A step counts when the middle of three days and the middle of the next three differ by a fifth of the rewards or more.
3. For each step up: did the main branch of the repository that the subnet names on the chain have a commit in the week
   before? Only the history is fetched, without a single file. The block of a step is not looked up here, so a commit up
   to twelve hours after a step counts as one before it: the number of steps without a commit is rather too low.

The result is [demo-reports/held-back.md](../../demo-reports/held-back.md). It names no subnet, and the script prints no names.

```bash
python3 examples/held-back/study.py            # less than a minute
python3 examples/held-back/study.py --update   # and writes the report
```

It needs git and the network, no key and no bittensor. The numbers move with the chain. For the subnets themselves, with
names, ask [`subnet-auditor watch`](../../docs/updates.md#what-the-chain-says-of-every-subnet).
