# Subnet Launch Readiness Auditor: pitch

Move a bittensor 10 subnet to bittensor 11 with one command, keep the code, and
check on a chain that it still gets the same answers.

## Problem and why now

bittensor 11 is a breaking release. The Axon, the Dendrite, the Synapse and
`bt.logging` are gone and the chain client is another one, so code written for
bittensor 10 no longer runs. Most subnets have not moved: of the 30 public
repositories that top subnets name on the chain, 26 declare a bittensor version,
and 22 of those still shut out version 11 (our count of their requirement and
lock files, 2026-12-22).

Moving is work, and it is a risk. Miners and validators belong to different
people, and bittensor 11 signs requests in a format that a bittensor 10 neuron
does not know, so a subnet would have to switch on one day. A list of what
breaks, however long, solves neither.

## What it does

`subnet-auditor migrate apply PATH --adapter --write` changes import lines and
requirements and adds an adapter to the repository: one or two plain Python files
that carry bittensor 10's API over to 11.3. The tool itself installs with one line.

- **The code stays.** No rewrite, no new package to depend on, no lock-in.
- **No flag day.** Requests and weights keep bittensor 10's format, so migrated
  and unmigrated neurons work together. The adapter runs on bittensor 10 too:
  change the imports first and the version later.
- **`migrate prove`** asks a chain the same questions through both SDKs, for the
  team's own subnet, and compares every answer. It reads only and needs no wallet.

Teams that want bittensor 11's own API get it step by step: `scan` lists what
breaks by file and line, `apply --scaffold` makes the safe rewrites and generates a
server that checks every signature and a client that signs, `tasks` turns the rest
into a list for a person or an AI coding tool (`ai` can work through it), and
`verify` accepts only changes that add no problem.

The same tool audits launch readiness: 20 static checks and a score with file and
line for each piece of evidence, tried on 30 public subnet repositories. Audit, scan and task list run as a GitHub Action.

## Proof

- **Same answers.** 3,575 comparisons between bittensor 10.5.0 and the adapter on
  11.3 on the official local chain: reads, every metagraph field, weights,
  commitments, signed messages and a subnet with old and new neurons. None differs
  but for 11 known cases, each explained in the report. On the main network 1,239
  questions about one subnet gave the same answers, but for 3 known cases.
- **Real code.** On nine public subnet repositories at pinned commits the adapter
  settled 2,218 of 2,294 (96.7%) findings and changed 220 lines, all imports or
  requirements. The way to bittensor 11's own API settled 1,706 of 2,294 (74.4%);
  1,705 of the 1,706 are logging calls. Neither added a finding or a file that no
  longer compiles.
- **Anyone can check it.** A script makes the adapter again from the official
  bittensor 10.5.0 wheel and shows that nothing else is in it but a list of edits
  and our own part. One command repeats the chain proof, one the measurement, one
  the example subnet. CI repeats the chain proof every week with the newest 11.3.
- **More than 1000 unit tests** run on every push, on Linux, macOS and Windows.

## Who it is for

- Teams that run a bittensor 10 subnet, and new teams that start from the archived
  bittensor 10 template.
- Reviewers and validators who want evidence, not a promise, about a subnet's
  readiness and its migration.

## Go-to-market

- **Channels**: the Bittensor developer community, and subnet teams' repositories,
  where we open a report or a pull request once the maintainers agree.
- **Funnel**: a scan in one line, a dry run on the team's own code, `prove` on its
  own subnet, then one small pull request.
- **Partners**: the first subnet teams to migrate, and the SDK maintainers.
- **Metrics**: repositories scanned, migration pull requests merged, Action installs.

## Sustainability

- Each SDK release is checked against the adapter by CI; the index of its API and
  the adapter are made by generators in the repository.
- MIT licensed, Python standard library only: nothing to host, nothing to pay for.
- We will seek a subnet or ecosystem grant to keep it current.

## Status and honest limits

- No outside team has used it yet. A "Migration report" issue template invites the
  first ones.
- The adapter leaves out calls that move funds, such as staking and transfers. They
  raise an error that names bittensor 11's call.
- Writes were compared on a local chain only, the main network was only read, and
  no migrated subnet but the example has run.
- The adapter is a bridge of about 10,900 lines, most of them bittensor 10.5.0's
  own code. It can go file by file, as a team moves to bittensor 11's API.
