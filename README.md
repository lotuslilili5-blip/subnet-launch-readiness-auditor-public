# Subnet Launch Readiness Auditor

[中文说明](README.zh.md)

[![Tests on three systems](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/actions/workflows/readiness.yml/badge.svg?branch=main)](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/actions/workflows/readiness.yml)
[![Checked against the chain every day](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/actions/workflows/early-warning.yml/badge.svg?branch=main)](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/actions/workflows/early-warning.yml)
[![On PyPI](https://img.shields.io/pypi/v/subnet-auditor)](https://pypi.org/project/subnet-auditor/)

**It holds a Bittensor subnet's code against the live chain: before a launch, at every update, and through the move to
bittensor 11.** The code alone can look fine while the chain counts nobody's weights, or pays no miner. The static checks read the repository without executing it. Public chain queries need no wallet or key.
`migrate prove` installs SDKs. Only run `migrate rehearse` on trusted projects. It installs dependencies and runs the project's tests.

## Try it in one minute

1. **Review an update.** Trace [SN50’s move from 0% to 21.76% held back](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/#sn50) from the commit to the chain. In the [SN50 case report](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/1251751ea6a8557e4c6299ddd84f0b20aaf9e4d1/docs/updates.md), compare the release notes with the reward change. The [rolling chart](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html?subnets=50) covers recent readings and may no longer include the event.
2. **Check a launch.** [Open SN13](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?repo=https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e&netuid=13) to compare a fixed code revision with the latest available chain settings.
3. **Inspect a migration.** [Check the same code against bittensor 11](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?repo=https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) and inspect the proposed patch in your browser.

## Run locally

```bash
pipx install subnet-auditor
subnet-auditor path/to/subnet --netuid N                       # before a launch: GO, LOOK FIRST or NO-GO
subnet-auditor update path/to/subnet --days 7 --netuid N       # before an update: what it changes for you
subnet-auditor watch                                           # every day: who holds back the miners' rewards
subnet-auditor validators N                                    # every day: who decides what the miners are paid
subnet-auditor rules N                                         # every day: which rules its owner changed
subnet-auditor join N --cost TAO                               # before you mine: did the last ones earn their place back?
subnet-auditor newcomers N                                     # who came last, was paid, or was pushed out
subnet-auditor why N UID                                       # your pay changed: why, by whose scores, and is your place in danger?
subnet-auditor migrate apply path/to/subnet --adapter --write  # to bittensor 11, with your code
```

Without installing anything, browse [rewards held back](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html), [who decides the pay](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html),
[which rules changed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.html), [what becomes of new miners](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.html) and
[whether a place pays](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/join.html) with a machine of your cost.
Or ask [why a miner's pay changed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html).
[Check a launch](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/) or [watch the migration demo](https://youtu.be/4z9DBwQQQ78).

| When | What goes wrong quietly | What you get | How it was checked |
|---|---|---|---|
| [Launch](#before-a-launch-your-code-against-the-live-subnet) | weights are dropped, and the chain answers "success" | GO, LOOK FIRST or NO-GO, with the line to change | [right in 16 of 16 cases](demo-reports/launch-board.md) on a local chain |
| [Update](#at-every-update-three-witnesses) | the rules or the pay change, and the message says "refactor" | the authors' words, the code and the chain side by side | [blind exams](demo-reports/update-exam.md): 1 of 32 important changes missed, but a wrong statement in 12 of 36 leaflets |
| [Every day](#every-day-who-decides-what-the-miners-are-paid) | the miners' pay is burned, one account decides who gets it, a rule is changed, new miners are pushed out unpaid, or the subnet gets another owner | five public dashboards, made anew several times a day, and a page that explains one miner's pay | against the chain's own books, [again every day](#how-it-was-checked): 152 of 152 mechanisms within 1 % tolerance |
| [bittensor 11](#to-bittensor-11-with-your-code) | code for bittensor 10 stops working | one command; `migrate prove` compares both on your subnet | [3,915 comparisons](demo-reports/chain-proof.md), 97.4% of what breaks in [nine public subnets](demo-reports/real-subnets.md) settled |

## At every update: three witnesses

Miners and validators run code that somebody else changes, often many times a week, and many install it by a timer.
`update` puts three witnesses side by side: what the authors say, what the code does, and what the chain showed.

```text
What the authors say    burn 22% of miner emission (#341)
What the code does      new: `OWNER_BURN` = `0.22` (`synth/validator/forward.py:87`)
What the chain showed   A day later 22 % of the miners' rewards were held back. On the 14 days before it was 0 %.
```

Here all three agree ([the whole example](docs/updates.md#an-example)). Where the authors
do not name a change of rewards or powers, the page says so. One line in front of an updater lets harmless changes
through and [holds the others](docs/updates.md#in-front-of-an-automatic-update) for a look:

```bash
subnet-auditor update . --from HEAD --to origin/main && git merge --ff-only origin/main
```

**Why the chain is a witness.** Which part of the miners' rewards no miner gets can change without any commit. In
[90 days](demo-reports/held-back.md) we counted 104 steps up by a fifth or more; of the 49 subnets with such a step whose
public history could be read, 19 had one without a commit on the main branch in the week before. 9 steps came with a call
of the subnet's owner, which no repository shows.
`watch` finds the newest for all subnets in seconds, with the block. [`timeline 50`](docs/updates.md#one-subnet-over-months)
puts the last 90 days of one subnet beside its commits. The [bulletin](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html) shows both without an
installation, and has a [feed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.xml) to subscribe to.

It judges by names and does not find malice; no verdict says "safe" ([limits](docs/updates.md#what-it-does-not-do)).

## Before a launch: your code against the live subnet

The code alone looks fine, and so do the chain's settings. Only together do they show this trap: a subnet can ask
validators for a version key. If yours sends a lower one, the chain does not count its weights, and where weights are
taken by commit and reveal **it still answers "success"**. bittensor 10 sends 10005000 when the code names no key;
bittensor 11 sends 0. From the board for our example subnet:

```text
LOOK FIRST: On bittensor 11 this validator's weights would be refused   neurons/validator.py:53
  The call names no version_key. bittensor 10 fills in its own version (10,005,000), bittensor 11
  sends 0, and the subnet asks for 21,706 or higher.
  Next: Pass version_key=21706, or read it from the chain, before you change the package.
```

It also looks at mechanisms, registration, the start, the [20 audit checks](docs/audit.md) and what bittensor 11
breaks. Still on the test network? Add `--network test`, or choose it on the
[web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/). Held against the official local chain, [it was right in 16 of 16 cases](demo-reports/launch-board.md) about
whose weights are counted; in 3 of them the validator had been told that all was well.

## Every day: who decides what the miners are paid

The chain protects miners from a validator that scores wrongly, but only while no account has half of the scoring power.
Whoever has it decides alone. On 28 December 2026 that was so on 98 of 145 subnets: on 63 it was the owner, on 35 another
account. On 11 more, the owner had switched the vote off. From `subnet-auditor validators 105`:

```text
One account decides alone: the subnet's owner, with 90 % of the scoring power. Without it, the other 5 accounts
would pay 12 % of the miners' pay to other neurons.
The last payout, at block 9,821,522, worked out again from the validators' scores: the same as the chain wrote down.
```

It is a second opinion, not an accusation: it works out the last payout once more without the account that decides. It also
says whose power is lent, what happens if that validator falls silent, and what somebody new would need to decide alone.
The launch board warns when another account than the owner's decides on a fresh subnet.

**And who owns it next?** A year after its registration, the chain gives a subnet to whoever has locked enough of its alpha
for long enough, and the owner need not agree. `validators N` says who is how close, and when it would happen. Of
[31 real changes of owner](docs/validators.md#who-could-take-over-the-subnet) in 90 days it would have told 24 beforehand.

The [page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html) shows it
for every subnet, day by day, with a [feed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.xml) of changes ([more](docs/validators.md)).

## Every day: which rules did the owner change?

What a place costs, how long a newcomer is safe, whose scores count, who gets the new alpha: a subnet has more than 40 such
settings, and its owner can change most of them. The chain sends nobody a message. In the 90 days up to
28 December 2026 rules changed 540 times, on 108 of 142 subnets; 30 of these changes no owner can make directly. Some of what subnet 3 did within five hours, from
`subnet-auditor rules 3`:

```text
- 2026-12-20 21:56 UTC, block 9,766,611: **Places**: 256 → **2,500**
- 2026-12-20 21:55 UTC, block 9,766,608: **Whose scores decide the pay**: all validators together → **the validator with the most stake**
- 2026-12-20 21:06 UTC, block 9,766,360: **Who gets the new alpha**: burned 94.6 % → **84.6 %**, miners 0 % → **10 %**
- 2026-12-20 17:14 UTC, block 9,765,200: **Lowest price of a place**: 0.05 TAO → **0 TAO**
```

It says each of 42 rules in plain words, beside what is most frequent on the other subnets: for miners who wonder what happened, and for whoever
launches a subnet and has never heard of half of the settings. See the [rules guide](docs/rules.md) for the dashboard and feed.

## Every day: what becomes of new miners?

A miner pays for a place before earning anything, and has some hours to be paid before somebody else can take it. In the
30 days up to 1 January 2027 miners took 32,126 places: 52 % were paid at least once, 10 % were paid at the last sample, and 23 % were replaced without observed pay.
On 18 of the 91 subnets where ten or more came, no newcomer pay was observed. 6 of these had not been started yet.

`subnet-auditor newcomers N` says it for one subnet: how many came, how soon pay first appeared in 12-hour samples, and how that compares with today's protection period. For miners before they pay, and for owners who wonder whether the protection of
newcomers is long enough. See the [sampling method](docs/newcomers.md).

## Before you mine: does a place pay?

Miners took 23,985 places between 2 and 22 December 2026. By 1 January 7,992 of them (33 %) had earned back what they had
cost, and 5,755 of these (72 %) had lost the place again. For 11,614 (48 %) no pay was observed. On 19 of the 86 subnets with
ten or more such places nobody had earned it back.

`subnet-auditor join N --cost TAO` says it for one subnet and a machine that costs you so much a day, with what the
places get today, who decides it, and which rules were changed. The [public
page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/join.html) shows all subnets side by
side, and your number stays in your browser. Against the chain's own record of every payout on fourteen subnets, 2,715
of 2,848 newcomers (95 %) were judged alike; where not, the samples mostly missed pay. It is no advice and no forecast
([method, check and limits](docs/join.md)).

## When your pay changes: why?

A miner gets its part of what all miners get. So either all of them get less, and nothing in your program would have helped, or
your part went down, and then somebody scored you lower. `subnet-auditor why N UID`, or the
[web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html), compares two payouts by the chain's own record of both and says how much came from which. For your part
it pays once more by the chain's rule, each time with the earlier scores of one account, and so names whose new scores did it.

On 1 January 2027 `subnet-auditor why 105 237` said, among other things:

> **Miner 237 of subnet 105 gets 9.7 times as much as before: 2.3 → 22.2 alpha a day.**
>
> | | Then | Now | What that did to the pay, in alpha a day |
> |---|---:|---:|---:|
> | All miners together, alpha a day | 2,950 | 2,950 | 0 |
> | This miner's part of it | 0.0778 % | 0.753 % | +19.9 |
>
> | Account | Its scoring power | Of its scores, this miner gets | Had it scored as then, the miner's part would be |
> |---|---:|---|---:|
> | The subnet's owner | 89.9 % | 0.0778 % → 0.762 % | 0.0788 % |

Where that rule does not give what the chain has written down, it names nobody. See [how it is found out](docs/why.md).
In a copy of this repository `python3 examples/why-offline/run.py` works this answer out again in about a second, without a
network, from [what the chain answered](examples/why-offline). A second case shows where it stops. With `--ask-the-chain` it
holds the recording against the public archive.

The same answer says [whether the miner's place is in danger](docs/why.md#is-its-place-in-danger): how many others have to go
before it when somebody takes a place, how many of these get nothing, and how far it has moved up in the line since yesterday.

## To bittensor 11, with your code

bittensor 11 has no Axon, no Dendrite, no Synapse and no `bt.logging`, and its
`Subtensor` is another one, so code written for bittensor 10 does not run on it. A pin to 10 still
works, but [10.5.0 of June 2026](https://pypi.org/project/bittensor/10.5.0/) is the last release of that line, and
the chain moves on: `announce_coldkey_swap`, which 10.5.0 still offers, is always refused by its current runtime.
On 2026-12-26 we read every public repository that a subnet of the main network names on the chain: 107 use
bittensor, and version 11 breaks something in 78 of them ([census](demo-reports/census.md), in totals, without names).

`migrate apply --adapter` changes import lines and requirements, and in tests the paths
they patch (`patch("bittensor.logging.info")`): nothing else in your files. It adds
the *adapter* to your repository, one file or two, which carries bittensor 10's API
over to bittensor 11.3:

```diff
-import bittensor as bt
+from my_subnet import bittensor_v10 as bt
```

- **The same answers.** 3,915 comparisons with bittensor 10.5.0 on the official
  local chain: reads, every metagraph field, weights, transfers and registrations to
  the last unit of money, signed messages and a whole subnet. Nothing differs but the
  11 known cases that the [report](demo-reports/chain-proof.md) explains
  ([how it works](examples/chain-proof/README.md)).
- **No flag day.** Requests and weights keep bittensor 10's format, so migrated
  and unmigrated miners and validators work together in one subnet.
- **Your files stay yours.** The adapter is plain Python under the MIT licence, with no new service or
  package behind it. It runs on bittensor 10 too: change the imports today, the version later.
- **Check it on your own subnet**, read only and without a wallet:
  `subnet-auditor migrate prove path/to/subnet --netuid N` asks the chain the same
  questions through both versions and compares every answer.

Measured on nine public subnet repositories at pinned commits
([table and method](demo-reports/real-subnets.md)):

| Nine repositories | Keep the code: `--adapter` | To the API of 11: `--scaffold` |
|---|---:|---:|
| Places that bittensor 11 breaks (`migrate scan`) | 2,293 | 2,293 |
| Settled by the command | 2,233 of 2,293 (97.4%) | 1,707 of 2,293 (74.4%) |
| The same without `bt.logging` calls | 528 of 588 (90%) | 2 of 588 |
| Left as tasks for a person or an AI coding tool | 60 | 641 |
| New findings / changed files that no longer compile | 0 / 0 | 0 / 0 |

[What is left, and what it costs](docs/migration.md#what-is-left-and-what-it-costs), in lines and files, and
[the other way](docs/migration.md#two-ways), to bittensor 11's own API, are described there. A subnet team that made the move by hand
changed 90 files; from the same commit, the command changes 40 lines in 35 of them and adds the adapter
([side by side](demo-reports/hand-made-migration.md), and why that is no contest).

## Try it

The tool is static: it reads a repository, never imports or runs its code, starts no
program that the repository's own git settings name, and needs only Python's standard library. The one exception carries its own name:
`migrate rehearse` runs your own tests, before and after, and compares them.

It needs git and Python 3.11 or newer. With [uv](https://docs.astral.sh/uv/), one
line shows what bittensor 11 breaks in a public repository and leaves nothing
installed:

```bash
uvx subnet-auditor migrate scan https://github.com/RaoFoundation/bittensor-subnet-template
```

For your own subnet install the command, with `pipx install subnet-auditor` or `uv tool install subnet-auditor`. The newest
state between two releases is at `git+https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public`.

```bash
subnet-auditor migrate scan path/to/subnet               # what bittensor 11 breaks, line by line
subnet-auditor migrate apply path/to/subnet --adapter    # dry run: prints the diff, writes nothing
```

Then, in a clean git work tree:

```bash
cp -r path/to/subnet /tmp/before                                     # to compare with
subnet-auditor migrate apply path/to/subnet --adapter --write        # review with git diff
subnet-auditor migrate verify path/to/subnet --baseline /tmp/before  # nothing left, nothing added, all compiles
subnet-auditor migrate prove path/to/subnet --netuid N               # the same answers for your subnet
subnet-auditor migrate rehearse /tmp/before                          # your own tests, on 10 and migrated on 11
```

With `--adapter --package` no file is added: [one requirement line](docs/migration.md#apply---adapter-keep-the-code)
installs the adapter.

These last two install something: `prove` the two official SDKs, into a cache folder of its
own, and `rehearse` your requirements. `rehearse` also runs your tests, on two copies, so it is for your
own repository; it names each test that passed before and not after.

A clone needs no installation: `python3 -m auditor` is the same command there. It
also has an example subnet, which this script migrates in both ways, offline:

```bash
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
cd auditor-tool
python3 examples/v10-subnet-demo/run_demo.py
```

The board, the check and the patch also come as a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/): it runs in the
browser tab, for a [subnet's number](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?netuid=13), a public repository's address or a folder on your computer, and sends your files nowhere
([how it works](web/README.md)).

![The web page with the official subnet template: each file that breaks is a strip, each place a mark](web/preview.png)

**Tried it?** [Tell us](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/issues/new?template=first-try.md)
what was right and what was wrong, in a line or two.

## Where to look, by judging criterion

| Criterion | Look at |
|---|---|
| Relevance | whoever mines or validates runs code that others change: in 90 days, [104 steps](demo-reports/held-back.md) up in what no miner gets; on [98 of 145 subnets](#every-day-who-decides-what-the-miners-are-paid) one account alone decides who is paid; a launch fails quietly where [code and chain disagree](#before-a-launch-your-code-against-the-live-subnet); bittensor 11 breaks [78 of 107](demo-reports/census.md) public repositories |
| Practical value | Public [rewards](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html) and [validator](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html) dashboards, [rule changes](docs/rules.md), [newcomer outcomes](docs/newcomers.md) and [what a place brought](docs/join.md) for a machine of your cost, [one line](docs/updates.md#in-front-of-an-automatic-update) in front of an updater; [GO or NO-GO](#before-a-launch-your-code-against-the-live-subnet) for a subnet's number; [one command](#try-it) to bittensor 11 |
| Technical execution | [three blind exams](demo-reports/update-exam.md), with what it failed; [3,915 comparisons on a chain](demo-reports/chain-proof.md); [the table of checks](#how-it-was-checked); [the limits](#what-it-does-not-do) |
| Originality | an update's authors, its code and the chain held against each other; a board that holds code against the live chain; the same payout once more without the account that decides it; an adapter that lets old and new neurons share a subnet |
| Developer experience | one line to install, no key, a dry run by default, pages that need nothing installed, reports that name file and line |
| Interoperability | [AI coding tools, GitHub Action, code scanning, pre-commit](docs/integrations.md), a feed, JSON for the rest; no dependency but Python |

## How it was checked

| What | Result |
|---|---|
| [The update leaflet, in three blind exams](demo-reports/update-exam.md) on 200 real updates, with AI readers and judges | of the 32 most important changes in 75 updates it told 23, named the place of 8 and missed 1; before a rebuild it had missed 44%. Then 12 of 36 leaflets held a wrong statement, more than our bar: the page claims less now, and has not been examined again |
| [Rewards held back](demo-reports/held-back.md): every subnet, every twelve hours of 90 days | a script counts them again in less than a minute, from [published readings](docs/updates.md#where-the-readings-come-from) that anybody can check |
| What is said to be burned or recycled, against [the chain's own books](docs/updates.md#checked-against-the-chains-own-books) | on 135 of 135 subnets the same, to 1 % of all rewards; checked again every day |
| What each miner is paid, worked out from the validators' scores, against [what the chain wrote down](docs/validators.md#is-it-right) | 152 of 152 mechanisms on 145 subnets passed the 1 % tolerance check. The largest allocation gap was 0.322 percentage points at [block 9,821,641](demo-reports/score-check.json) |
| Each rule of a subnet, against [the node's own list of them](docs/rules.md#is-it-right) | 4,495 of 4,495 values on 145 subnets the same; checked again every day |
| When each place was taken, by whom, and what it is paid, against [the node's own list](docs/newcomers.md#is-it-right) | 36,256 of 36,256 places on 146 subnets the same, and 5,438 of 5,438 miners got what the tool says; checked again every day |
| Who has to go when somebody takes a place, against [whose place it was](docs/why.md#is-its-place-in-danger) | 478 of 478 places on 120 subnets went as the tool says one block before; the newest one of each subnet is checked every day |
| [Chain proof](demo-reports/chain-proof.md): everything twice on the official local chain, with bittensor 10.5.0 and with the adapter on 11.3 | 3,915 comparisons: 3,888 the same, 16 the same error in other words, 11 with a known difference, 0 different, 0 not compared |
| The main network, read only: subnet 1 at block 9,807,205 (2026-12-26), blocking and async client | 1,349 questions, the same answers, 3 of them with a known difference; all 244 metagraph fields the same with each client |
| The example subnet with old and new neurons in one subnet | one miner and one validator on each SDK: the same scores, the same weights on the chain, every miner answers every validator |
| [The official template's own miner and validator](demo-reports/template-trial.md), migrated with one command and started on that local chain | on bittensor 10 and on 11, all in one subnet: the scores, the weights on the chain and the miner's address are as expected on both. No line was changed by hand. As it is, the template does not start on 10.5.0 either: it uses names that only older releases have |
| [The launch board](demo-reports/launch-board.md) on that local chain: four validators, two subnets, two version keys | right in 16 of 16 cases about whose weights are counted |
| The board's own reading of the main network, against bittensor 11.3.16's | 3,358 values of 145 subnets at one block, [0 different](demo-reports/board-check.json) |
| [Rehearsal](examples/rehearsal): the example subnet's own tests, before and after | the same 7 pass, among them real requests between a miner and a validator; without the migration all 7 fail on 11.3 |
| [Real subnets' own tests](demo-reports/real-rehearsals.md), before and after, on throwaway machines | four public repositories: 5,586 tests pass on both; 12 fail after it, all tests of bittensor 10 itself or of its absence, at places that the tool had named. A fifth's tests never load bittensor and show nothing. No team has operated a migrated subnet |
| [Would these checks notice a wrong adapter?](demo-reports/planted-mistakes.md) 200 small mistakes planted at random, one at a time | they noticed 157 of 200; the others are listed with the reason. In [the first run](demo-reports/planted-mistakes-first.md) it was 120 of 200. We added questions, which also found two real mistakes, now fixed, and drew 200 new ones |
| The adapter on Python 3.10, 3.11, 3.12, 3.13 and 3.14: the questions that need no chain | the same answers on each |
| The generated server and client (`--scaffold`) under bittensor 11.3 | 15 of 15 cases as expected: valid requests are answered; unsigned, altered, replayed, wrongly addressed, unregistered and permit-less ones are refused |
| Nine public repositories, both ways | [the table above](demo-reports/real-subnets.md); `examples/real-subnets/measure.py` reproduces it |
| This repository, on every push | on Linux, macOS and Windows: more than 1000 unit tests, the example subnet migrated in both ways, and the installed command, which does the same as a clone (Windows skips the 43 tests that need bittensor's wallet) |

[CI](.github/workflows/chain-proof.yml) repeats the chain proof whenever the adapter
changes and every week, with 11.3.16 and with the newest release of 11.3, because
`pip` installs that one, and asks the main network again with 11.3.16.

An [early warning](.github/workflows/early-warning.yml) repeats it every day with the newest 11.3, on the chain's
newest builds for the development, the test and the main network, and opens an issue when something differs
twice in a row or when a bittensor comes out that the adapter has not been tried with. A change of the chain usually
passes these three in turn, but it can do so within hours: a warning, not a guarantee.

Most of the adapter is bittensor 10.5.0's own code.
`python3 tools/adapter/build.py WHEEL --check` makes it again from the official
wheel and passes only if nothing else is in it but the edits and the part of our
own that stand in [`tools/adapter`](tools/adapter).

## What it does not do

- **A leaflet judges by names, not by meaning.** It does not say whether a change is good, and it does not find malice.
  A receipt shows that two things came together, not that one did the other.
- **The adapter leaves out calls that hardly any published subnet makes**: staking,
  creating a subnet, crowdloans, proxies and coldkey swaps. Of 107 public subnet repositories, 5 make such a call outside
  their tests, [12 calls in all](demo-reports/left-out-calls.json). They raise an error that names
  bittensor 11's call, and `migrate scan` keeps listing them.
  Weights, commitments, transfers and registrations are in it.
- **It is not bittensor 10 in every detail.** All known differences are
  [listed](docs/migration.md#what-is-different-with-the-adapter).
- **A green result is not a running subnet.** `scan`, `apply` and `verify` read
  code; `prove` and the chain proof compare the SDKs, not your program; `rehearse`
  knows only what your tests check. Test on a test network before you switch.
- **No outside team has used it yet.** Your
  [report](.github/ISSUE_TEMPLATE/migration-report.md) would be the first.

## In your AI coding tool

A model that learned bittensor 10 writes calls that bittensor 11 does not have. The installation
above brings a local server for the Model Context Protocol, with which the coding tool looks names up in both
official packages, checks what it wrote and does the migration step by step:

```bash
claude mcp add bittensor-11 -- subnet-auditor-mcp     # Claude Code; others: docs/integrations.md
```

[Setup for other tools, and what the server answers](docs/integrations.md#ai-coding-tools). Without a
server, `subnet-auditor migrate lookup bt.Axon` says the same on the command line.

## In CI

### With the GitHub Action

```yaml
jobs:
  readiness:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7
      - uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@9fb09be4b22714d937e455797d41b00eb3ee3813
        with:
          command: migrate-scan   # or audit, migrate-tasks
          fail: "false"           # report without failing the job
```

It writes a report to the job's summary, marks the first findings at their lines, and has
[inputs and outputs](docs/integrations.md#github-action) for a gate, for GitHub's
[code scanning](docs/integrations.md#code-scanning) and for a list of tasks. It is tested on Linux
runners, here and in [another repository](demo-reports/ci-crossrepo-check.md). There is a
[pre-commit hook](docs/integrations.md#pre-commit) as well, which keeps old calls from coming back.

## Launch readiness audit

```bash
subnet-auditor path/to/subnet --threshold 80
```

20 static checks, a score from 0 to 100 with the file and line of each piece of
evidence, and exit codes for CI: 0 passed, 1 below the threshold, 2 a hard fail,
3 a tool or input error. A missing miner or validator entrypoint, or a hardcoded
key, is a hard fail at any score. What each check looks for, and the limits:
[`docs/audit.md`](docs/audit.md).

[Three public subnets](docs/audit.md#on-real-repositories), checked by hand against the code, score 81 to 97.

> Static readiness only; a high score is not a launch guarantee.

## Judge quick reproduction (pinned)

Auditor: `9fb09be4b22714d937e455797d41b00eb3ee3813` in this repository. Public case:
`RaoFoundation/bittensor-subnet-template` at
`539b77c30d60dea236ab1c48a3bde7f495caf516`. Python 3.11 or newer and git; checked
with 3.11.18 and 3.13.18. Nothing is installed, no login is needed, and no code of
the public case is run.

```bash
mkdir slra-judge && cd slra-judge          # two sibling directories
git clone https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public auditor-tool
git -C auditor-tool checkout 9fb09be4b22714d937e455797d41b00eb3ee3813
git clone https://github.com/RaoFoundation/bittensor-subnet-template target
git -C target checkout 539b77c30d60dea236ab1c48a3bde7f495caf516
cd auditor-tool
python3 -m unittest discover               # more than 1000 tests, two to three minutes; ends with: OK

# 1. bittensor 11 migration
python3 examples/v10-subnet-demo/run_demo.py
# 9 steps; ends with: All 9 steps as expected.
python3 examples/v10-subnet-demo/run_demo.py --target ../target --report-dir ../rao-migration
# 5 steps; ends with: All 5 steps as expected. (../target itself is not changed)

# 2. launch readiness audit
python3 -m auditor examples/fixtures/complete --threshold 80 --json; echo "exit=$?"
# 97.22, exit=0, hard_fail=false
python3 -m auditor examples/fixtures/below --threshold 80 --json; echo "exit=$?"
# 75.00, exit=1, hard_fail=false
python3 -m auditor examples/fixtures/missing-validator --threshold 80 --json; echo "exit=$?"
# 85.51, exit=2, hard_fail=true (validator entrypoint missing)
python3 -m auditor ../target --threshold 80 --archived --json; echo "exit=$?"
# 70.11, exit=2, hard_fail=true (its protocol is only an example; the archived flag adds a banner, not points)
```

With a few more minutes, these two install the official SDKs from PyPI into
`~/.cache/slra`. The second needs Linux and Docker:

```bash
python3 -m auditor migrate prove --netuid 1        # reads the main network through both versions
python3 examples/chain-proof/run.py --docker       # the whole chain proof, about ten minutes
```

The reports of the public case are in [`demo-reports/`](demo-reports/README.md).
The Checkpoint 2 prototype is commit `db313f33597e89c271ee66e3d1ffeb721f207efe`.

## Hackathon disclosure

Built for the **2026 Bittensor Global Hackathon** (Track 2: Developer Tools &
Infrastructure), as a new project: its history starts on 2026-12-16. This public
repository is a snapshot of the development repository. Third-party material:

- the adapter ([`auditor/migrate/adapter`](auditor/migrate/adapter)): most of it
  comes from bittensor 10.5.0 (MIT, © The Opentensor Foundation, Yuma Rao), whose
  licence text it carries;
- the API indexes of bittensor 10.5.0 (MIT) and 11.3.16 (Apache-2.0): names,
  signatures and hints read from the official wheels;
- lines of the MIT-licensed subnet template that the demo reports quote.

## Tests and licence

```bash
python3 -m unittest discover -v
```

CI also runs a self-audit that must fail for the right reasons (this repository
is no subnet), the fixtures' gates and the action itself. MIT licensed, see
[`LICENSE`](LICENSE).
