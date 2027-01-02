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

A UID means the miner that has the place now. If that one came after the last payout, the report says until when it is protected,
and names the address of the one who had the place at the payout.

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

## Is its place in danger?

On a full subnet whoever comes takes the place of somebody else. Whose place that is, the chain settles by a rule, so nobody
has to guess it. Of those whose protection has ended, the one with the lowest pay goes, and of equals the one that came
first. What a place is paid as a miner and as a validator counts together, as the last payout left it. The chain passes over
two kinds of places: what it keeps for the subnet's owner, which is one place on most subnets, and the last ten unprotected
ones. Which ten these are can change with each payout. If no others are left, the protected ones have to go.

So there is a line, and the report says where the miner stands in it. On 2 January 2027 it said of a miner of subnet 102:

> 20 others have to go before it. As the line stands now, whoever comes next gets UID 229.
>
> None of these got anything with the last payout, and neither did this miner: of those without pay, the one that came first goes first.
>
> In the 24 hours before, 78 places got somebody new. Those who lost them had stood at the positions 1 to 78 of the line then, and this miner at position 100.

On the [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html) the line is drawn, then and now, with all places in
it that got somebody new in between.

**Is it right?** [`tools/check_line.py`](../tools/check_line.py) reads the line as it stood one block before a place was
taken, and compares it with whose place it was. For the last four blocks with a newcomer on each subnet
([2 January 2027](../demo-reports/line-check.json)) 478 of 478 places on 120 subnets were those that the line began with. Left
out are 2 places that were taken in a block with a payout: that comes first and changes the line, and the chain wipes what
the one who went had got. Each day the check looks again at the newest newcomer of each subnet. On a quiet subnet that can be
long ago: the oldest of these newcomers came in block 7,047,284.

How much does that prove? The check also leaves out one part of the rule at a time and counts how often the tool would then
have named somebody else: without who came first 440 times, without the protection 34, without the owner's place 72, and
without the last ten 0. And 0 of those who went were protected. So two parts of the rule were not put to the test in these
places: that the last ten stay, and that the protected ones go if no others are left. Those two stand on
[the chain's source](https://github.com/RaoFoundation/subtensor) alone. So does the order further back, as the check sees
only the beginning of the line.

**How far ahead does it see?** Only to the next payout, or until the protection of a place ends: both can change the order.
So "After that" in the report always says what it takes for granted: nobody came before, and all were paid as now. The same
check counted what the line of the day before was worth. In the 24 hours up to block 9,855,528, 574 places that were taken
got somebody new, on 42 subnets. 437 of these had stood in the line at the beginning. On 28 of the 42 subnets they were
exactly the first of it. On the others the line had changed by then, with a payout or because the protection of some had
ended. 134 had still been under protection, of 750 places that were, and 3 had been among the last ten or the owner's. So a
place that is protected today is not safe tomorrow.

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

**To see it without a network**, run the [offline example](../examples/why-offline) in a copy of this repository.
It gives the same command recorded answers of the chain and blocks every connection. The first case is the example above. In
the second a place had changed hands between two payouts, and the report names no account. With `--ask-the-chain` it asks the
public archive for each recorded answer again and compares.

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
comparison needs forty-five to seventy-five. So the second one in a row may have to wait a minute, and the page says so.
