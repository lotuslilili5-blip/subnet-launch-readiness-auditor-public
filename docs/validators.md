# Who decides what the miners are paid

Validators score the miners, and the chain turns the scores into pay. Its rule protects against a validator that scores
wrongly, but only while no account has half of the scoring power: whoever has that decides alone, whatever the others
say. The scores, the power and the result all stand on the chain. `validators` puts them side by side:

```bash
subnet-auditor validators 105              # one subnet: the last payout, and the week before
subnet-auditor validators 105 --days 30    # up to 90 days back; --days 0 for the last payout only
subnet-auditor validators 105 --json       # for a program
```

It asks a public node, needs no key, and takes about ten seconds. The [public page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html)
shows the same for every subnet, day by day, with a [feed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.xml) of the changes that last.

## An example

Subnet 105 on 28 December 2026, shortened:

```text
One account decides alone: the subnet's owner, with 90 % of the scoring power. Without it, the other 5 accounts
would pay 12 % of the miners' pay to other neurons.

The last payout, at block 9,821,522, worked out again from the validators' scores: within 1 % of the recorded distribution.

Account                      Scoring power   Of it lent by others    To its own neurons   Counted by the chain
5G3ic2…aCCX (the owner)      90 %            86 %, by 45 validators  20 %, held back      100 %
Kraken                       7 %             nothing                 0 %                  87 %
5GnXT4…dEJj                  2 %             100 %, by 6 validators  0 %                  100 %

If the subnet's owner gives no new scores, its scores stop counting 16 hours from now. Then Kraken decides alone, with
70 % of the power that is left.

The 7 days before: The same account decided alone on 7 of 7 days. The others would have paid at least 10 % differently
on 4 of them.
```

- **The second opinion.** The last payout is worked out once more, without the account that decides. Where the others
  would pay the same, its power changed nothing. Where they would not, a miner or an owner knows where to look and whom
  to ask. It is no proof that anybody is wrong.
- **What is lent.** Power can come from others who delegated it, and who can take it back. On a new subnet the owner's
  validator gets it from the large root validators by itself, unless they have opted out.
- **To its own neurons.** The chain lets nobody score his own neuron, but an account can hold several. What the owner
  gives to its own neurons is held back; for anybody else it is pay.
- **What if it stops.** A validator that falls silent counts for some hours longer. Then the next one decides.
- **What somebody new would need** to decide alone: so much of the subnet's own coin, what that would cost in its pool
  right now, or so much TAO on root. On a young subnet that can be little.

## Who could take over the subnet

A year after its registration, a subnet can get another owner without the old one's doing. Holders of its alpha can lock
it for a hotkey, and the longer it is locked, the more of it counts: the chain calls that conviction. With each payout the
chain looks for the hotkey with the most. If it has more than 18 % of the subnet's alpha and belongs to another account
than the owner's, that account is the owner from then on, with the owner's part of the rewards and with all rules in its
hands. `validators` says who has how much, and when it would happen if nobody changed anything:

```text
5GvKuq…UBeP becomes the owner around 22 January 2027, if nothing else changes. It has the most conviction, 6.5 %, with
32.9 % of the subnet's alpha locked; the owner has 0.2 %.
```

The other way is a move: the owner's whole account goes to another key, and the subnet with it. That can be the same
people with a new key, or a sale; the chain does not say which. Such a move can be announced first, and then the chain
lets five days pass. `validators` tells that too.

On 28 December 2026 somebody had locked alpha on 122 of 145 subnets, somebody else than the owner on 25, and on one of them
it is enough to become the owner once it has been locked for long enough. The [public page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html) puts such a subnet first, and its feed announces it once, up to 90 days
ahead. For an owner it is time to lock more; for miners, to ask who comes.

**Would it have announced the real ones?** In the 90 days up to 28 December 2026 the owner changed 31 times, on 25 of 142
subnets. We asked the tool again as of the block before each of these changes ([list](../demo-reports/owner-changes.json)).
Once the locks had called for it, and the tool names the account that became the owner. The other 30 were moves: 23 of them
had been announced on the chain, and 7 had not, as an owner may also move at once. So it tells of 24 of 31 beforehand.

For the one by locks we went back further. 60 days before, nothing was locked. From 45 days before, the tool names the right
account. The day it gives is 12 to 14 days too early at first, as the locks still changed, and within 4 days in the last two
weeks.

A new owner can be another account of the same people. The chain does not show that, nor why somebody locks.

## Before a launch

The [launch board](audit.md#code-and-chain-together) has the same answer in one line. On a fresh subnet another account
than the owner's can decide what the miners are paid, simply because the owner's validator does not score yet. The board
says so, and whether the owner's validator would decide once it scores.

## Who can do what, and what shows it

| Who | What they can do to a miner's pay | What shows it |
|---|---|---|
| the subnet's owner | burn a part of it, or give the validators or himself more | [`watch`, `timeline`](updates.md#what-the-chain-says-of-every-subnet), the bulletin |
| whoever writes the code | change what is rewarded, in an update that says "refactor" | [`update`](updates.md) |
| the subnet's owner | change more than 40 rules, from the price of a place to whose scores count | [`rules`](rules.md) |
| the strongest validator | score as it likes, if it has half of the power | `validators` |
| validators that agree | together the same; how many it takes is in the first line | `validators` |
| somebody with money | buy or borrow half of the power | "What somebody new would need" |
| somebody who locks alpha | become the subnet's owner, and set all rules | "Who could take over the subnet" |
| a miner | hold many neurons; how the pay is spread over accounts is told, not whether that is fair | `validators` |

## Is it right?

The chain writes down what each miner got. [`tools/check_scores.py`](../tools/check_scores.py) works out the last payout of
every subnet from the validators' scores and compares. [On 28 December 2026](../demo-reports/score-check.json) 152 of 152 mechanisms on 145 subnets passed the 1 % tolerance check.
The largest allocation gap was 0.322 percentage points at block 9,821,641. The comparison uses total variation distance between the two payout distributions. The check runs [every day](../.github/workflows/early-warning.yml), so that a change of the
chain's rule would be seen. And each report says for its own payout whether it agrees.

Who could take a subnet over is checked in another way: the node has its own program for that, and
[`tools/check_owners.py`](../tools/check_owners.py) asks it every day. [On 28 December 2026](../demo-reports/owner-check.json) both named the
same hotkey with the same conviction on 145 of 145 subnets.

The rule, as [the chain's code](https://github.com/RaoFoundation/subtensor) has it: for each miner, the highest score that half of
the power gives or exceeds (`Kappa`); what anybody gave beyond it is cut off; what is left, times the power, is the pay.
Scores of a neuron for itself do not count, except the owner's, nor those older than the subnet's cutoff, nor those for a
neuron that was registered after them. An owner can also switch the vote off: then the scores of the strongest validator
are the pay. On subnets with several mechanisms each one is worked out by itself.

## What it does not do

- **It does not say why.** A program that differs, a judgement, an old version and bad will look the same on the chain.
- **An account is a coldkey, not a person.** One person can have several, and one account can stand for many people.
  Accounts with the same scores may simply run the same program.
- **It shows one payout, and one of each day before.** What came and went in between is not seen. Where a subnet pays
  the winner of a round, a difference on a single day often only means that not all had renewed their scores yet.
- **A date for a new owner is a calculation, not a forecast.** It holds only if nobody locks, lets go, buys or burns any more.
- **It cannot see what the scores are based on.** A miner's answers are not on the chain.
