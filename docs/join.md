# Before you join a subnet

A miner pays for a place on a subnet, a UID, before earning anything, and the chain does not say whether that is worth it.
`join` answers what can be known before: what a place costs, how many of the last ones who came have earned that back and how
many still have the place, what the places get today, who decides it, and whether the owner changes the rules.

```bash
subnet-auditor join 67                   # what it cost others, and what it brought them
subnet-auditor join 67 --cost 0.033      # the same with a machine that costs 0.033 TAO a day
subnet-auditor join 67 --json            # for a program
```

It takes about a minute: the public node that keeps the past answers only so much at a time. Nobody needs a key, and the
chain is only read. The [public page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/join.html)
shows all subnets side by side. Type there what your machine costs, in dollars a day, and what a TAO is worth: the bars and
the sentences follow. Both numbers stay in the tab of your browser. AI coding tools ask with
[`check_before_joining`](integrations.md).

## An example

`subnet-auditor join 67 --cost 0.033`, read on 1 January 2027 at block 9,849,366. From the answer, which has more:

> A place (UID) costs 0.0005 TAO now; that is not given back, and the price moves with every place that is taken. The
> place is protected for 14,400 blocks (2 days). All 256 places are taken: whoever comes pushes out one that is no
> longer protected and is paid least.
>
> Miners took 893 places here 10 to 30 days ago, for 70 accounts. **752 of them (84 %), of 50 accounts, have earned
> back what the place had cost**, half of these within 35 hours. 13 (1 %) were paid, but less than the place had cost.
> **For 128 (14 %) no pay was observed.**
>
> **885 of these 893 (99 %) have lost the place since**, half of these within 4.1 days. Who wants to go on has to pay
> for a new one. The 8 that are still there were all paid at the last sample.
>
> Of the 256 taken places **111 are paid as miners now**, those of 20 accounts. By the last payout alone the middle one
> of these gets 0.033 TAO a day, the best one 1.3. The account that gets most has 42 % of it.
>
> **With a machine that costs 0.033 TAO a day, 116 of these 893 (13 %) would have earned more than place and machine
> cost, for the days that they had the place.**
>
> One account decides alone: the subnet's owner, with 76 % of the scoring power. Without it, the other 6 accounts would
> pay the same.

So the place was cheap and mostly came back, but hardly anybody kept it: who wants to go on there pays for a new place every
few days. And with a machine of that price it paid for one in eight, for the days that they were there. All of that is true,
and only all of it together answers the question that a miner has.

## All subnets together

Of the places that miners took in the 30 days up to 1 January 2027, 23,985 had had at least 10 days by then, on the 143
subnets that the page shows. 7,992 of them (33 %) had earned back what they had cost. 4,361 (18 %) were paid, but less than
that, and for 11,614 (48 %) no pay was observed. For 18 the price is not known. To earn the price back is not to stay: 5,755
of the 7,992 (72 %) had lost the place again by then. The subnets are very different:

| Of these newcomers had earned the place back | On so many of the 86 subnets with ten or more |
|---|---|
| nine of ten or more | 3 |
| half or more | 14 |
| from a tenth up to half | 30 |
| fewer than a tenth | 20 |
| nobody | 19, of which 3 have not been started yet |

On the middle one of these subnets, half of those who earned it back had done so within 52 hours. A machine changes the
picture: after the price of the place, 1,805 had earned more than 0.03 TAO for each day they were there, and 397 more than 0.3.
([The numbers](../demo-reports/join.json))

## How it is counted

- **Who counts.** Everybody who took a place in the last 30 days and has had at least 10 days since. The owner's own places
  are left out, and so is who may validate and was never paid as a miner.
- **What the place had cost.** The chain moves the price by a rule: it halves within a number of blocks while nobody
  comes (360 is usual), and each sale multiplies it (by 1.26). One block of every 12 hours is read. From the price in
  it, the rule, and the blocks in which the next ones came, the price that each of them paid is worked out, and all of
  them together are held against the chain's counter of what was paid for places. Where the owner has changed the rule
  by the next reading, every block in between is tried for the change: with the right one the sum agrees with the
  counter, and the price at the end with the one that was read. Who came and was gone again before the next reading has
  paid, too: that falls on the others. On some subnets a part of the price is not burned but locked, as a pledge that is
  set free as the miner earns. That part is in it.
- **What it brought.** What the chain [pays a miner](newcomers.md#is-it-right) with each payout, read at the same blocks.
  Between two readings the middle of both is taken, for as many payouts as fit in between, in TAO at the price of the
  subnet's alpha at the later one. An owner can change how often the subnet pays: then each of the two is taken for the
  interval of its own day, and the 12 hours in which that changed are the least certain. Who lost the place is counted with
  the pay of the last reading up to the block in which another took it: the chain says when whoever has it now came.
- **No pay was observed** is not the same as none. The chain keeps the shares of the miners' part in steps of 1/65,535, and
  less than one step reads as 0. And a pay can have come and gone between two readings.
- **Earned back** is who has got as much as the place had cost, or more. Prices move, so the report also says for how many
  that is true at the price of today. For the first ones on a new subnet there is no reading before them, so what they paid
  is not known: who of them was paid is counted apart, and as neither.
- **Lost the place** is who was not there any more at a later reading: on a full subnet whoever comes takes the place of a
  miner who is paid least. How long the place was held is known to the block, but for the few subnets that took places away.
- **With your machine.** From what a newcomer got the price of the place is taken off. What is left is divided by the days
  it was there, half a day at least, and compared with what your machine costs a day. A machine that stands idle before or
  after that, or waits for the next place, is not in it.
- **What places get today** is what the last payout alone gave each of them, made into a day. Where the pay moves from one
  miner to another with each round, the next payout can look different.

## Is it right?

The chain writes down what each miner gets with every payout, and its counter says right before and right after a place
is taken what was paid for it. [`tools/check_payback.py`](../tools/check_payback.py) reads all of that for 30 days and
judges the newcomers once more, with nothing sampled. On fourteen subnets 2,715 of 2,848 newcomers (95 %) were judged
alike. By the samples 998 had earned the place back, by the record 1,097. ([The
numbers](../demo-reports/payback-check.json), 1 January 2027) The price of the place was right within 1 % for 2,807 of
the 2,843 whose price the tool could tell.

| Subnet | Newcomers compared | Judged alike | Earned back, by the samples | by the record |
|---|---|---|---|---|
| 1 | 94 of 94 | 79 | 20 | 35 |
| 3 | 250 of 1,613 | 227 | 10 | 33 |
| 7 | 250 of 578 | 239 | 62 | 61 |
| 12 | 14 of 14 | 13 | 1 | 2 |
| 24 | 250 of 1,117 | 250 | 129 | 129 |
| 56 | 37 of 37 | 29 | 17 | 25 |
| 67 | 250 of 893 | 249 | 217 | 216 |
| 97 | 203 of 203 | 177 | 46 | 72 |
| 101 | 250 of 1,203 | 245 | 133 | 138 |
| 102 | 250 of 1,170 | 250 | 29 | 29 |
| 105 | 250 of 487 | 248 | 83 | 83 |
| 116 | 250 of 591 | 243 | 13 | 20 |
| 120 | 250 of 714 | 244 | 105 | 103 |
| 132 | 250 of 566 | 222 | 133 | 151 |

The 36 prices that were not right are all from one half day on subnet 3. Its owner changed two parts of the rule in it,
253 of its 266 places were taken, and others came and were gone again. So no single change explains the counter, and
these newcomers were given 0.0027 TAO each where the price was 0.

A second program was written apart from the tool and shares with it only how the chain is read:
[`tools/recheck_join.py`](../tools/recheck_join.py). 169 newcomers on five subnets were drawn for it, and 12 more from two
half days in which the owner of subnet 3 changed the rule for the price, all before their prices and pay were read. Of their
181 prices 174 were right within 0.1 %; the other 7 are of the half day above. For 35 it followed the first three days payout
by payout, and by samples too: 13 earned the place back in them, 8 got less, 14 nothing, and both ways said the same of each.
([Its numbers](../demo-reports/join-recheck.json), 1 January 2027) By the rule written down before the run one of the 35
differs: a place that had cost nothing and brought nothing counts there as earned back.

The weak spot are subnets where a miner is paid for a short time only, but enough to bring the place back: what is paid
between two readings and gone at the next is not seen. The report says so by itself where at least 10 newcomers earned
the place back and 30 % or more of them were seen paid at one reading only. Of the subnets that the page shows these are
five today, and all of them were compared: 1, 3, 56, 97 and 116. There the samples found 106 of the 185 who had earned
the place back by the record, and on the other nine 875 of 912; 23 of the 37 missed there are of subnet 132. The other
way round, 17 of all who had earned it back by the samples had not by the record.

Of the 1,431 for whom no pay was observed 92 had earned the place back by the record, and 233 had got less than it had cost,
185 of them not more than a hundredth of it.

The comparison also showed three faults of the tool itself, before it was published. What a miner got between the last
reading and the block in which somebody else took the place was left out. All who came within the same 12 hours were
given the same price, which was often far off. And where the owner changed the rule for the price between two readings,
the old one was used for the whole time. All are repaired, and all subnets in the table were compared again.

## What it does not do

- **It is no advice and no forecast.** What others got in these weeks is no promise of what you will get. Who earned most may
  have had a better program, better hardware or an earlier start, and the chain shows none of it.
- **It does not know your costs**, but for the one number that you give. Electricity, work and the time until the program
  runs are not in it.
- **Alpha is counted, not sold.** Selling it costs a fee and moves its price: the more on a small subnet.
- **It is a sample.** Who came and was gone within 12 hours can be missing. A pay that came and went between two readings is not seen.
- **Several places can belong to one account.** The [report on newcomers](newcomers.md) says how many accounts there were.
