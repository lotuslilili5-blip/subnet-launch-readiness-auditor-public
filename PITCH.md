# Subnet Launch Readiness Auditor: pitch

Code can look fine while the chain counts nobody's weights, or pays no miner. This tool holds a Bittensor subnet's
code against the live chain at the three moments when that hurts: a launch, an update, and the move to bittensor 11.

## Problem and why now

Miners and validators run code that somebody else changes, often many times a week, and many install it by a timer.
What a change does to them is spread over three places that nobody puts together: the authors' words, the code, and
the chain. In 90 days we counted 104 steps up in the part of the miners' rewards that no miner gets. Of the 49
subnets with such a step whose public history could be read, 19 had one without a commit in the week before
([study](demo-reports/held-back.md), in totals).

A launch fails as quietly: a validator that sends too low a version key loses its weights, and the chain still answers
"success". And bittensor 11 is a breaking release: of 107 public subnet repositories that use bittensor, it breaks
something in 78 ([census](demo-reports/census.md)).

## What it does

**1. At every update: three witnesses.** `subnet-auditor update` puts what the authors say, what the code does and what
the chain showed on one page, and says where they do not agree: "the authors do not name it". In front of an
automatic updater, one line lets harmless changes through and holds the others for a look.

**2. Every day, for everybody.** Two public pages with feeds, for more than 140 subnets: [which part of the miners' rewards
is held back](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html), since when, and what the code changed; and [who decides what the miners are paid](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html). On 98 of 145
subnets one account decides alone. The page adds what the others would have paid, and who could take the subnet over.

**3. Before a launch.** `subnet-auditor PATH --netuid N` answers GO, LOOK FIRST or NO-GO, with the line to change.
Behind it stand 20 static checks, tried on 30 public repositories.

**4. To bittensor 11.** `migrate apply --adapter` changes import lines, requirements and paths that tests patch, and
adds a file that carries bittensor 10's API. The code stays, and old and new neurons work together, so there is no
flag day. `migrate prove` asks the chain the same questions through both versions, on the team's own subnet.

All of it reads and never runs the repository, and needs no key, no wallet and no package but Python. It is also an
MCP server for AI coding tools, a GitHub Action and a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/).

## Proof

- **Blind exams for the leaflet.** AI readers wrote down what matters in 75 real updates before they saw the tool's
  page. It missed 1 of the 32 most important changes, and named only the place of 8. Its sentences: 12 of 36
  leaflets [held a wrong statement](demo-reports/update-exam.md), so the page now claims less.
- **Checked against the chain's own books, daily.** Who is paid, worked out from the validators' scores: the same for 152 of
  152 mechanisms.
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

- **Miners and validators**: what changed, before it is installed, and which subnets pay.
- **Subnet teams**: what their pull request forgets to say, a launch without the quiet traps, a cheap way to bittensor 11.
- **Reviewers and tool makers**: JSON, SARIF, a feed and an MCP server.

## Go-to-market

- **The pages** bring miners by themselves: they answer a question of every day.
- From there to the command in front of their updater, and to the teams' pull requests.
- **Metrics**: feed subscribers, updaters with the gate, Action installs, migrations merged.

## Sustainability

- The pages are static, made anew every day by a free public workflow: nothing to host, nothing to pay.
- MIT licensed, standard library only. Each SDK release is checked by CI. We will seek an ecosystem grant.

## Status and honest limits

- No outside team has used it yet.
- The leaflet judges by names. It does not find malice, nor say whether a change is good.
- The chain shows what is held back and who decides, not why: often design.
- Writes were compared on a local chain only; the main network was only read.
- The adapter is a bridge of about 12,800 lines, most of them bittensor 10.5.0's own code. It leaves out staking and
  other calls that hardly any published subnet makes.
