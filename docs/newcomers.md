# What becomes of new miners

A miner pays for a place on a subnet before earning anything. The place is called a UID, and taking it registration. If all
places are taken, whoever comes pushes out somebody else: the one that is paid least among those whose protection, the
immunity period, has ended. So a newcomer has some hours to be scored and paid. How did that go for those who came last?

```bash
subnet-auditor newcomers 12              # who came in the last 30 days, and what became of them
subnet-auditor newcomers 12 --days 7     # 1 to 90 days
subnet-auditor newcomers 12 --json       # for a program
```

It asks a public node and needs no key. The [public page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.html)
shows the sampled subnets, and AI coding tools ask with [`show_newcomers`](integrations.md).

Samples are 3,600 blocks apart, about 12 hours. Payments between samples may be missed.
In JSON, `time` estimates the last sample time and `terms_time` records when the current settings and prices were read.
`first_pay_within_blocks` is the median upper bound on time to the first observed payment.
`first_pay_after_protection` counts intervals whose lower bound already exceeds the current protection period.
The dashboard uses the same comparison. The rules at registration may have differed.

For one subnet on 1 January 2027, `subnet-auditor newcomers 67` said:

> In the last 30 days miners took 1,296 places, for 87 accounts.
>
> - **1,034 (80 %) have been paid at least once.** Median time to first observed pay was 28 hours. **At the last sample, 111 (9 %) were
>   paid.**
> - **161 (12 %) were replaced with no pay observed.**
> - **101 (8 %) are still there, with no pay observed.**
>
> A place (UID) costs 0.0005 TAO now; that is not given back, and the price moves with every place that is taken. The
> place is protected for 14,400 blocks (2 days). All 256 places are taken: whoever comes pushes out one that is no longer
> protected and is paid least.
>
> The middle one of the 111 newcomers that are paid gets 17 alpha a day, worth 0.033 TAO. A place costs less than one day
> of that.
>
> For 127 newcomers the first pay was seen only after a time longer than today's protection. In between, when all places
> are taken, one without pay is among the first to be pushed out. The protection may have been another one when they came,
> and the owner can set a longer one.

## All subnets together

In the 30 days up to 1 January 2027 miners took 32,126 places, on 132 of the 143 subnets that the page shows.
52 % of these newcomers were paid at least once, but only 10 % were paid at the last reading. 23 % were replaced with no pay observed. The remaining places were still occupied with no pay observed. The subnets are very different:

| Of the newcomers were paid at least once | On so many of the 91 subnets where ten or more came |
|---|---|
| nine of ten or more | 13 |
| half or more | 17 |
| fewer than half | 43 |
| nobody | 18, of which 6 have not been started yet |

On the middle one of these subnets, half of those who were paid had their first observed pay within 27 hours. For 10 % of all who
were paid, on 61 subnets, even the lower bound exceeded the protection period at query time. ([The numbers](../demo-reports/newcomers.json))

## For miners

[`join N`](join.md) goes on from here: what the place had cost, and how many earned that back.

Before you pay, which is not given back (on a few subnets a part of it is locked instead, and set free as you earn): how many of the last newcomers were ever paid, how long did it take them, and how
many are paid now? On 22 subnets some were paid and none of them is any more. If nobody was paid, the reason may be your
chance or your loss, and the chain does not know it. [`rules N`](rules.md) says what a place costs at least and at
most, and how fast the price falls; [`validators N`](validators.md) whose scores decide the pay.

## For whoever owns a subnet

If the first pay comes later than the protection ends, a good miner can be pushed out before it was ever scored. The report
compares the observed intervals with today's protection period. The protection is one of [the rules](rules.md) that an owner
can change: most have 5,000 blocks, about 17 hours.

## Is it right?

A node can be asked for its own list of a subnet's places, which its own program puts together.
[`tools/check_newcomers.py`](../tools/check_newcomers.py) compares it with what this tool reads, place by place, for every
subnet and [every day](../.github/workflows/early-warning.yml): when each place was taken, by whose account, whether it may
validate, and what it is paid as a miner. [On 1 January 2027](../demo-reports/newcomer-check.json) 36,256 of 36,256 places
were the same.

What a miner is paid is no single number on the chain: the tool works it out from the stored shares and sums. So the check also
reads the chain's own record of the last payouts, in which every miner has its amount. In 109 payouts 5,438 of 5,438 miners got
what the tool says, to 1 % or to two of the steps of 1/65,535 in which the chain keeps a share.

## What it does not do

- **Who came and was gone within 12 hours can be missing.** One block of every 12 hours is read, the same ones for
  everybody. Two miners who took the same place one after the other in between count as one.
- **Paid means observed in a sample.** The chain keeps the shares of the miners' part in steps of 1/65,535: who gets less
  than that reads as not paid. The daily estimate uses the median among newcomers with pay at the last sample, valued at the price when current rules were read.
- **It is no forecast.** What newcomers got in these days is no promise of what the next one gets, and the value in TAO is
  that of the subnet's alpha at the moment.
- **It does not say why somebody is not paid**: a program that does not run, others that are better, or a
  subnet that pays only the best few.
- **Not counted** are the owner's own places, and who may validate and was never paid as a miner. An account can hold many
  places; the report says how many accounts there were.
