# Why did a miner's pay change?

A miner gets its part of what all miners get. So when the pay changes, one of two things moved, or both:

- **what all miners get**: the network makes more or less alpha for the subnet, or the owner changed who gets it;
- **this miner's part of it**: the validators' scores changed.

They call for different answers. In the first case every miner is hit alike, and nothing in the miner's program would
have helped. In the second it is worth asking whose scores moved.

```bash
subnet-auditor why 105 237               # subnet 105, the miner with UID 237: now and a day ago
subnet-auditor why 105 5CX9vabb...       # the same by the address of its hotkey, which stays when the UID changes
subnet-auditor why 105 237 --days 7      # 1 to 30 days
subnet-auditor why 105 237 --from 9839882 --to 9847082   # the last payouts up to these blocks
subnet-auditor why 105 237 --json        # for a program
```

Without installing anything: the [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html) asks the same. AI coding tools ask with
[`explain_miner_pay`](integrations.md). Nobody needs a key, and the chain is only read.

## An example

From 31 December 2026 to 1 January 2027 a miner of subnet 105 began to earn:

> **Miner 237 of subnet 105 gets 9.7 times as much as before: 2.3 → 22.2 alpha a day.**
>
> | | Then | Now | What that did to the pay, in alpha a day |
> |---|---:|---:|---:|
> | All miners together, alpha a day | 2,950 | 2,950 | 0 |
> | This miner's part of it | 0.0778 % | 0.753 % | +19.9 |
> | **This miner, alpha a day** | 2.3 | 22.2 | **+19.9** |
> | An alpha is worth, in TAO | 0.00285 | 0.00277 | |
> | This miner, in TAO a day | 0.00655 | 0.0615 | |
>
> | Account | Its scoring power | Of its scores, this miner gets | Had it scored as then, the miner's part would be |
> |---|---:|---|---:|
> | The subnet's owner | 89.9 % | 0.0778 % → 0.762 % | 0.0788 % |
> | Kraken | 7.16 % | 0.0767 % → 0.612 % | 0.719 % |
> | 5GnXT4…dEJj | 2.07 % | 0.0778 % → 0.762 % | 0.741 % |

What all miners get did not move. All three accounts scored the miner higher, but only the owner's new scores decided it: with
those of the day before, the miner would still be at 0.0788 %. Look it up again with
`subnet-auditor why 105 237 --from 9839882 --to 9847082`.

## How it is found out

**The amounts are what was paid.** At each payout the chain writes down what each miner gets (the event
`IncentiveAlphaEmittedToMiners`). The report reads that record for both payouts, and divides by the blocks since the payout
before. It takes only a whole event of the chain's own work at the start of that block, whose amounts go to exactly those who
have a share; if none fits, or two do, it stops and says so. The change is split into the two sources without a rest: each
counts with the mean of the other. That is done only if the miner held one and the same place both times, and if miners got
anything both times. Otherwise both payouts are shown, and no source is named.

**Whose scores moved it** is worked out. The chain's rule for turning scores into pay is known: a score counts only as far as
validators with half of the power back it. The tool pays once more by that rule, each time with the earlier scores of one
account and everything else as it is now. How far the miner's part then moves is what this account's new scores did.
Because of that rule the effects do not add up: two validators together can do what neither does alone. Then the report says
so. With `--json` the recorded amounts stand there for each mechanism, with the hash of the block, apart from what is worked out.

Before it names anybody, the tool works out both payouts in full and holds them against what the chain has written down. If
they differ by more than 1 %, it says so and names nobody.
([How well that works on all subnets](validators.md#is-it-right))

**Rules that were changed in between** are listed with their block, by the same reading as [`rules`](rules.md). If the owner
changed the miners' part of the new alpha, the report names that as the reason why all miners get more or less: on
1 January 2027 it said of subnet 111 "the owner changed the miners' part of the new alpha from 33 % to 30.4 %".

## What it cannot say

- Why a validator scores as it does. The miner can have become worse, others better, or the validator's program changed. For
  the last one, look at the repository: [`update`](updates.md) tells what a new version changes.
- Which change of a rule caused what. They are listed because they came in between, no more.
- What reached the wallet. A subnet can lock a part of the pay as a deposit, and what the owner's own places are given is burned
  or recycled.
- Anything about a place that was lost in between. Whoever comes back begins anew, and scores from before do not count.

The web page asks the public node that keeps the past. It takes about a hundred questions in a minute from one address, and one
comparison needs fifty to seventy. So the second one in a row may have to wait a minute, and the page says so.
