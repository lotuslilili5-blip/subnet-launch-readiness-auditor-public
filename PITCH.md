# Subnet Launch Readiness Auditor: pitch

A validator can report success while the chain ignores its weights. This auditor checks Bittensor code against chain data before a launch, update or SDK migration.

## One-minute demo

Open [SN50](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/#sn50). About 34 minutes after a commit, the share held back rose from 0% to 21.76%. It reached 22% by the next morning. Read the [SN50 case report](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/1251751ea6a8557e4c6299ddd84f0b20aaf9e4d1/docs/updates.md) and compare what the authors announced with the reward change.
Then open [SN13](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?repo=https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e&netuid=13) for a launch check and [the same code](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/?repo=https://github.com/macrocosm-os/data-universe/tree/45adf5a142a19194b30f438f26bb050812911a3e) for the bittensor 11 patch.


## Problem and why now

Automatic updates can change payouts before operators read the code.

In 90 days we counted 104 steps up in the part of the miners' rewards that no miner gets. Of the 49
subnets with such a step whose public history could be read, 19 had one without a commit in the week before
([study](demo-reports/held-back.md), in totals).

Our [census](demo-reports/census.md) found that bittensor 11 breaks 78 of 107 public subnet repositories using the SDK.

## What it does

**1. Before an update.** `subnet-auditor update` compares release notes, code and on-chain observations. It flags changes the authors omitted and can pause an automatic updater for review.

**2. Daily monitoring.** Four public pages track [rewards held back](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html), [who decides payouts](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html),
[which of its 42 rules a subnet changed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/rules.html) and [what becomes of new miners](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/newcomers.html).
A fifth says [why a miner's pay changed](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/why.html): all miners' pay, or only this one's, and whose new scores did it.
A sixth says [whether a place pays](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/join.html) with a machine of your cost: of 23,985 places, 33 % earned their price back.
In 12-hour samples, of 32,126 places taken in 30 days, 10 % were paid at the last sample.

**3. Before a launch.** `subnet-auditor PATH --netuid N` answers GO, LOOK FIRST or NO-GO, with the line to change.
Behind it stand 20 static checks, tried on 30 public repositories.

**4. To bittensor 11.** `migrate apply --adapter` changes import lines, requirements and paths that tests patch, and
adds a file that carries bittensor 10's API. The code stays, and old and new neurons work together, so there is no
flag day. `migrate prove` asks the chain the same questions through both versions, on the team's own subnet.

Static checks read the code without running it. Public chain reads need no key or wallet.
`migrate prove` installs SDKs. `migrate rehearse` installs dependencies and runs project tests, so use it only with trusted code.
The tool is also an
MCP server for AI coding tools, a GitHub Action and a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/).

## Proof

- **Blind exams for the leaflet.** AI readers wrote down what matters in 75 real updates before they saw the tool's
  page. It missed 1 of the 32 most important changes, and named only the place of 8. Its sentences: 12 of 36
  leaflets [held a wrong statement](demo-reports/update-exam.md), so the page now claims less.
- **Checked against the chain's own books, daily.** At [block 9,821,641](demo-reports/score-check.json),
  152 of 152 mechanisms on 145 subnets passed the 1 % tolerance check. The largest allocation gap was 0.322 percentage points.
  The rule check matched 4,495 of 4,495 values.
- **The board is right.** On the official local chain it foretold in 16 of 16 cases whose weights are counted.
- **Same answers after the move.** 3,915 comparisons between bittensor 10.5.0 and the adapter on 11.3: reads, weights,
  payments, signed messages. None differs but for [11 known cases](demo-reports/chain-proof.md).
- **Real code.** On nine public subnet repositories the adapter settled 2,233 of 2,293 (97.4%) findings. The
  way to bittensor 11's own API settled 1,707 of 2,293 (74.4%); 1,705 of the 1,707 are logging calls. Neither added a
  finding or broke a file.
- **Their own tests.** Of four public subnets' tests, 5,586 pass before and after; 12 fail after.
- **We checked the checks.** Of 200 mistakes planted in the adapter they noticed 157; each miss is listed.
- **More than 1000 unit tests** run on Linux, macOS and Windows, and CI repeats the chain proof daily with the newest
  bittensor and chain.

## Who it is for

- **Miners and validators**: what changed, before it is installed, and which subnets pay newcomers.
- **Subnet teams**: what their pull request forgets to say, a launch without the quiet traps, a cheap way to bittensor 11.
- **Reviewers and tool makers**: JSON, SARIF, a feed and an MCP server.

## Go-to-market

- **The pages** bring miners: they answer everyday questions.
- From there to the command before their updater, and to teams' pull requests.
- **Metrics**: feed subscribers, updaters with the gate, Action installs, migrations merged.

## Sustainability

- The pages are static, made anew every day by a free public workflow: nothing to host or pay.
- MIT licensed, standard library only. Each SDK release is checked by CI. We will seek an ecosystem grant.

## Status and honest limits

- No outside team has used it yet.
- The leaflet judges by names. It does not find malice, nor say whether a change is good.
- The chain shows what is held back and who decides, not why: often design.
- Writes were compared on a local chain only; the main network was only read.
- The adapter is a bridge of about 12,800 lines, most of them bittensor 10.5.0's own code. It leaves out staking and
  other calls that hardly any published subnet makes.
