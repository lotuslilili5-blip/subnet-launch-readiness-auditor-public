# The rules of a subnet, and who hears when they change

What does a place cost, how long is a newcomer safe, whose scores count, who gets the new alpha? A subnet has more than 40
such settings, and its owner can change most of them, most of these once in two payouts. The chain writes the new value down and
sends nobody a message: there is no commit and no release. A miner notices when the pay is gone, a validator when its
scores are refused.

```bash
subnet-auditor rules 12              # 42 rules of a subnet in plain words, and what changed in the last 30 days
subnet-auditor rules 12 --days 90    # up to 90 days back; --days 0 for the rules alone
subnet-auditor rules 12 --json       # for a program
```

It asks a public node, needs no key, and takes about 20 seconds. The [public page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.html) shows 90 days of changes. You can filter by miner, validator or holder. It has an [Atom feed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.xml) too.

## How often does that happen?

In the 90 days up to 28 December 2026 rules were changed 540 times, on 108 of the 142 subnets that the page shows. 30 of
these changes no owner can make directly: 17 times the network decided whether it adds TAO to a pool, and 13 times the
most validators allowed changed by itself, in the block in which the owner switched whose scores decide. These most of all:

| Rule | Changes | On so many subnets |
|---|---|---|
| Who gets the new alpha | 133 | 57 |
| Lowest price of a place | 64 | 37 |
| Its alpha can be turned into gamma | 42 | 42 |
| Owner | 31 | 25 |
| Started | 31 | 31 |
| The price halves within | 28 | 15 |
| Scores are | 26 | 20 |
| Each sale multiplies the price by | 19 | 15 |

That is counted from [the changes that the page brings along](../web/rules.json.gz), each with its block.

## An example

Subnet 3 on 20 December 2026, from the report of `subnet-auditor rules 3`:

```text
- 2026-12-20 21:56 UTC, block 9,766,611: **Places**: 256 → **2,500**
- 2026-12-20 21:55 UTC, block 9,766,608: **Whose scores decide the pay**: all validators together → **the validator with the most stake**
- 2026-12-20 21:55 UTC, block 9,766,608: **Validators, at most**: 64 → **1**, which the chain did with the owner's change of "Whose scores decide the pay"
- 2026-12-20 21:06 UTC, block 9,766,360: **Who gets the new alpha**: burned 94.6 % → **84.6 %**, miners 0 % → **10 %**
- 2026-12-20 20:20 UTC, block 9,766,132: **A miner can publish its address again after**: 250 blocks (50 minutes) → **0 blocks (0 seconds)**
- 2026-12-20 17:32 UTC, block 9,765,293: **The price halves within**: 720 blocks (2 hours) → **1 block (12 seconds)**
- 2026-12-20 17:32 UTC, block 9,765,290: **Scores are**: sealed at first → **open at once**
- 2026-12-20 17:14 UTC, block 9,765,200: **Lowest price of a place**: 0.05 TAO → **0 TAO**
- 2026-12-20 17:13 UTC, block 9,765,197: **Who gets the new alpha**: burned 0 % → **94.6 %**, owner 18 % → **0 %**, validators 36 % → **5.4 %**, miners 36 % → **0 %**, gamma of other subnets 10 % → **0 %**
```

Within five hours places became free of charge and nearly ten times as many, and the miners' part went from 36 % to nothing
and back to 10 %. A validator that had scored there until 21:55 has no say in the pay since then, unless it has the most
stake. None of that is a mistake. But whoever had a program running there had to find out alone.

## For whoever launches a subnet

Every new subnet starts with the chain's own values, and nobody says which of them others have found worth changing. So
the report puts each rule beside the value that is most frequent, and ends its line with the chain's own name, which the
owner needs to change it:

```text
| Rule                                 | Here                        | Most frequent on 145 subnets              |
| A newcomer cannot be pushed out for  | 4,096 blocks (14 hours)     | 5,000 blocks (17 hours) (83 of 145)       |
| Lowest price of a place              | 0.0005 TAO                  | the same (70 of 145)                      |
```

Another value than the most frequent one is no mistake: every subnet needs rules of its own. It is a place to look whether a
value was chosen, or never thought about. On the page, a click on a rule shows every value that is in use, and by which
subnets.

**What did others change first?** 31 subnets were started in the 90 days up to 28 December 2026. By two weeks after the start,
so many of them had changed:

| Rule | Of 31 new subnets |
|---|---|
| Lowest price of a place | 24 |
| Who gets the new alpha | 11 |
| Scores are | 9 |
| Each sale multiplies the price by | 7 |

A new subnet starts with a lowest price of 0.0005 TAO. 12 of the 24 had set 0.99 TAO or more. Only one of the 31 had changed
nothing at all.

## Is it right?

A node can be asked for its own list of most of these settings, which its own program puts together.
[`tools/check_rules.py`](../tools/check_rules.py) compares that with what this tool reads, for every subnet and
[every day](../.github/workflows/early-warning.yml). [On 28 December 2026](../demo-reports/rule-check.json) 4,495 of 4,495 values were the
same: 31 rules on each of 145 subnets. The other 11 are not in the node's list. For them, and for all the others, the same
check looks into the catalogue that the chain itself carries: 42 of 42 have the name, the key and the default that stand
there. (A wrong name would show nothing but a default, for ever.) What each rule means is said after
[the chain's handbook](https://docs.bittensor.com) and its code.

Each change has its block, so everybody can look it up: the value in the block before is the old one, and in the block
itself the new one.

## What it does not do

- **It does not say why, or who asked for it.** Many changes are planned and announced somewhere, just not on the chain.
- **What came and went between two readings is not seen.** One block of each day is compared with the next, and every
  difference is followed to its block.
- **What an update of the whole network wrote is left out**, as no owner did it.
- **It does not judge.** Burning, closing the registration or letting one validator decide are all legitimate designs.
- **An owner is not the only one who sets rules.** The network itself can set every rule, and some it alone can set; the
  report marks those. A change is listed whoever made it.
- **42 rules are not all.** Left out are how hard the proof of work is, what it costs to publish data on the chain, how
  steep liquid alpha is, and which other subnets' gamma gets a share.
