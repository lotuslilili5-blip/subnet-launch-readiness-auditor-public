# Updates: what changes for whoever runs the code

Miners and validators run code that somebody else changes, often many times a week, and many install each change by a
timer. `subnet-auditor update` answers three questions about a change before it is installed, or about one that went
wrong:

1. **What do the authors say?** The commit messages between the two versions, the names of new tests, new lines of the
   changelog.
2. **What does the code do?** Numbers and settings with their old and their new value, new addresses, programs, keys
   and packages, and by name every function that changed.
3. **What did the chain show?** With `--netuid`, the subnet's rewards on the day after, against the fourteen before.

Where the first two do not agree, it says so: **the authors do not name it**. That is often an oversight. It is
still what you would want to know.

Nothing is run, installed or checked out, and no key or wallet is needed. It needs git and Python 3.11.

## An example

In October 2026 the validator of subnet 50 got two commits:

```bash
subnet-auditor update https://github.com/mode-network/synth-subnet --netuid 50 \
  --from dda9b34cae0c76b8eed76538c5749b24266943e6 --to c337e20495e659b5c278823a69a7daf183261c04
```

```text
# Update leaflet: LOOK FIRST

**Going by names, 3 changes may touch rewards or give the program new powers.**

## What the authors say
- burn 22% of miner emission (#341)
- Scope the cycle's asset rotation to its own asset list (#339)
- Their new tests promise: add owner burn; add owner burn owner scored as miner; get latest asset ignores assets outside the list.

## What the code does
### Rewards: names that speak of scores, weights or pay, and code that sets weights
- the code of `Validator.forward_score()` changed (`neurons/validator.py:300`).
- new: `OWNER_BURN` = `0.22` (`synth/validator/forward.py:87`).
- new: `add_owner_burn()` (`synth/validator/forward.py:90`).
...
## Receipt: the rewards of subnet 50 once it was out
Committed 2026-10-19 20:29 UTC, after block 9,319,928.
**A day later 22 % of the miners' rewards were held back. On the 14 days before it was 0 %.**
```

The authors announced 22 % and the code sets `OWNER_BURN` to 0.22. About 34 minutes later, the
share held back moved from 0 % to **21.76 %** at block 9,320,097. The next morning's sample was 22 %.
The timeline below rounds to whole percentages. This sequence cannot establish when anyone deployed the code.

The [historical extract](../web/sn50.json) contains the step and 31 independent observations from the
[archived bulletin](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/ac4178fcacb6fd518c8ec65df6ef9f6eea7261d3/web/past.json.gz).
All 28 observations in the preceding 14 days were zero. Bulletin samples and the daily receipt use different
sampling times.

## The command

```bash
subnet-auditor update path/to/repo --from v1.4 --to v1.5         # two versions: tags, branches or commits
subnet-auditor update path/to/repo --days 7                      # what the last week brought
subnet-auditor update https://github.com/owner/repo --days 7     # without a clone of your own
```

| Option | Meaning |
|---|---|
| `--from OLD` or `--days N` | the version you run, or the newest one of N days ago |
| `--to NEW` | the version that is offered; without it, the newest one |
| `--netuid N` | add the receipt for subnet N |
| `--hold code`, `look`, `stop` | [where to stop an updater](#in-front-of-an-automatic-update) |
| `--all` | every line, however long the page gets |
| `--json` | for programs |

When a launch script changes, the report can show a different miner or validator target if it resolves
one program for that role in each revision. Other script behavior still needs review. This comparison
cannot establish what operators actually deployed.

The receipt compares the share held back independently of the default mechanism's UID distribution.
In JSON, `incentive_samples` distinguishes missing, all-zero and positive vectors from the commit onward.
If a daily reading is absent, `partial_withheld` lists pairs of day offset and share. Day 0 is the commit
and `null` means unavailable. For complete histories the original numeric arrays are unchanged.
At the limits, 0 % and 100 % refer to recorded precision. Older rounded samples cannot recover smaller differences.

The receipt uses up to 14 readings strictly before the commit as its baseline. A separate row
shows the reading at the commit. Days +1 through +3 are sampled every 7,200 blocks (about 24 hours).
A move from 20 % to 50 % is +30 percentage points. A missing reading leaves a gap, and a missing
commit reading leaves every change blank.

In JSON, `receipt.withheld_window` gives the prior count (`observed` out of `expected`), `low`,
`median`, `high`, `missing_before` day offsets and `at_commit`. Each `following` entry contains
`[day, share, change_in_percentage_points]`. Shares are fractions from 0 to 1.

The code comparison gives one verdict.

| Verdict | Meaning | Exit code |
|---|---|---:|
| `NO CODE CHANGED` | only documents, tests, remarks or labels: nothing that this tool reads does or needs anything else | 0 |
| `CODE CHANGED` | code changed, and this tool cannot judge what that does | 0, with `--hold code` 1 |
| `LOOK FIRST` | a name that speaks of rewards or rules, a new power, a needed setting or another package | 1, with `--hold stop` 0 |
| `STOP` | a changed file reads the coldkey and talks to a new address | 2 |

Exit code 3 means a requested source could not be read. If only the chain request fails, the report
keeps the code verdict and evidence, with a warning above them. JSON keeps the same comparison and
adds `"receipt": null`, `receipt_error` (subnet number and message) and `"exit_code": 3`.
Even `--hold stop` blocks the next command in this case. No verdict guarantees safety.

## In front of an automatic update

Whoever updates by a timer can let harmless changes through and hold the others for a look:

```bash
git fetch origin
subnet-auditor update . --from HEAD --to origin/main && git merge --ff-only origin/main && ./restart-my-miner.sh
```

`&&` goes on only after exit code 0. With `--hold stop` only the clearest case holds; with `--hold code` every change
of code does. Holding has a price: a validator that stays behind can lose weight, so have the page sent to you.

## What the chain says of every subnet

There are two ways in which miners' rewards reach no miner, and both are read:

- **By the weights.** A subnet can send them to neurons of its own owner. The chain burns what arrives there, or recycles
  it where the subnet is set to that, and notes how large the part was.
- **By the split.** Since 19 October 2026 the owner can set how all rewards of the subnet are divided, and have a part
  burned or recycled before anybody gets one. That is a call on the chain, and no repository shows it.

"Held back" is what both take, as a part of all that neither the validators nor the owner get. Beside it stands what
becomes of all rewards, because a subnet can also give its validators or its owner more. Many subnets do these things by
design. For a miner they decide what the work is worth, and they can change within an hour, with or without a commit.
What is burned is gone; what is recycled can be paid out again later.

```bash
subnet-auditor watch                          # where it changed in the last week, and since which block
subnet-auditor watch --netuid 50 --netuid 11  # yours; exit code 1 if what is held back or the split changed there
```

It looks at every twelfth hour of the last four weeks.
"Changed" means that the middle of the last day is outside of everything seen in the two weeks that ended a week ago, by
ten points of a hundred or more. The step is then located to the block.

An owner can also give the miners less and burn nothing, by giving the validators or himself more. Nothing is held back
then, so every other split of all rewards in the last week is told as well, with each part before and after.

[A study of 90 days](../demo-reports/held-back.md) counted 104 steps up by a fifth of the rewards or more. Of the 49 subnets
with such a step whose public history could be read, **19 had one without a commit on the main branch in the week before**:
whoever follows only the code misses it. 9 of the steps came with another split, one that burns or recycles more.

The [bulletin](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html) shows both for more than 140 subnets, made anew every day: the rewards held back over
four weeks, and what the public code changed. It comes with a
[feed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.xml), and `?subnets=11,50` shows only yours.

### Checked against the chain's own books

The chain also books how much of each subnet's own coin was burned so far, and how much recycled.
[`tools/check_ledger.py`](../tools/check_ledger.py) compares both with what this tool says, over 1,440 blocks: four
payouts. [On 27 December 2026](../demo-reports/ledger-check.json) they were the same on 135 of 135 subnets, to 1 % of all rewards.
Two things in the books are no rewards that are held back, and are taken apart:

- The chain recycles a small tax on each subnet's trading pool, with every block, and notes how much.
- Anybody can burn coins of his own by a call, to pay for a service for example. Where that made a difference, the blocks
  of a payout were read alone. This tool does not count it either: a miner can be paid first and burn it then.

Left out are subnets that pay nobody or less often, are too young, or got another split in these hours; the report counts
them.

**A correction.** Until that day only the first way was read, and for about ten subnets the bulletin said that nothing was
held back, although their owner's split burned or recycled a part. A reader found it. With the old reading, the comparison
fails on more than twenty subnets; it runs [every day](../.github/workflows/early-warning.yml), so that one more way to burn or recycle rewards would be seen.

## One subnet over months

`timeline` puts what one subnet held back beside the commits of its repository:

```bash
subnet-auditor timeline 50             # the last 90 days; --days 14 to 365
subnet-auditor timeline 50 --repository path/to/subnet   # beside another history than the one that the chain names
```

```text
held back                       ▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂▂
commits           o.  o    .    o o.    ..       ..                 o
steps                           1                                     2
           2026-09-28                                                                      2026-12-27

1. From 0 % to 22 %: the miners get less
   At block 9,320,097, 2026-10-19 21:03 UTC.
   34 minutes before: "burn 22% of miner emission (#341)"
```

(One character is a day; `o` is a commit whose message or files speak of scores, weights or pay. The page is shortened here.)

The first line says what is held back at the last block, and since when. Each step is a fifth of the rewards or more and
held for most of the next three days; where it is younger than that, the page says so. For each one it names the block,
what the chain said right before it and at it, the commits of the week before, the first commit after it, and the `update`
command that explains what that week changed. Of a busy week it lists the newest commit and those whose words or files
speak of burning, scores, weights or pay, and says how many it left out.

- **It shows an order, not a cause.** Where a team commits every day, some commit always came shortly before; the page
  therefore says on how many days there was one.
- **It reads the main branch only**, or of a folder the branch that is checked out, and takes the time that a commit
  carries. It may have been pushed later.
- **It asks for every twelfth hour.** What came and went in between is not seen, and of two steps in the same direction
  within three days only the larger one gets a number.
- The chain keeps this note since June 2026; a longer time than that is cut, and the page says so.

Below the steps it lists every change of the owner's split of all rewards, also those that moved less than a fifth.

On the bulletin, [the page of one subnet](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html?subnets=50) draws the same.

## Where the readings come from

Ninety days of the chain are some two hundred questions. The public node that keeps its history answers about ninety to
one address, and then about four a minute. So the bulletin publishes [what it read](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/past.json), and
`watch` and `timeline` start from that copy: the first run takes about ten seconds and not half an hour.

A copy is not the chain. Each run therefore picks some of the readings that it borrowed at random, asks the chain for them
again, and stops if one is different; the page says how many came from the copy and how many were asked again. With
`--fresh` no copy is used. What your own computer read is kept in `~/.cache/slra` and not asked twice.

## In other places

- [Who decides what the miners are paid](validators.md) is the other half: not how much of the pay is held back, but whose
  scores give out the rest.
- [An AI coding tool](integrations.md#ai-coding-tools) asks with `explain_update`, `check_miner_rewards` and
  `show_subnet_timeline`.
- [The GitHub Action](integrations.md#github-action) puts the leaflet on a pull request, so that authors see before the
  merge which change their words leave out.

## How well it does

[We set it three exams](../demo-reports/update-exam.md) on real updates that it had never been tried on. AI readers wrote down what
an operator should know before they saw a leaflet. In the first exam it missed 44 % of the most important changes and failed.
After the rebuild it missed 1 of 32 in new updates. But in the third exam 12 of 36 leaflets held a wrong statement, most of
them in the sentences that sum a page up. Those now say only what can be checked word for word; how often they are still
wrong, nobody has measured.

## What it does not do

- **It judges by names.** `PAID_RANKS: 3 -> 2` is put under rewards because of its name. A rule in a function with an
  innocent name is only listed under "Other code that changed, not judged".
- **It does not say what a change is worth**, whether it is good, or whether the authors mean it. A receipt shows that two
  things came together, not that one did the other.
- **It does not find malice.** Somebody who wants to hide something from it can. The `STOP` line catches one clumsy pattern.
- **It sees one repository.** Private code, a downloaded model, an image whose content is elsewhere and what a team says in
  its chat are not read; other images and what cannot be read are named.
- **The receipt needs a day**, and a node that keeps the history.
