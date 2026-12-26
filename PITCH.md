# Subnet Launch Readiness Auditor: pitch

Can this subnet launch today? Give its number and get GO, LOOK FIRST or NO-GO, with the
line to change. If bittensor 11 stands in the way, one command moves the subnet there and keeps its code.

## Problem and why now

bittensor 11 is a breaking release. The Axon, the Dendrite, the Synapse and
`bt.logging` are gone and the chain client is another one, so code written for
bittensor 10 does not run on it. A pin to 10 still works, but 10.5.0 was
the [last of its line](https://pypi.org/project/bittensor/#history), 11 has had 16 stable releases since July, and
the chain has begun to refuse calls that only 10.5.0 still makes. Most subnets have not moved. We read
every public repository that a subnet names on the chain: 107 use bittensor, and in 78 of them
version 11 breaks something ([census](demo-reports/census.md), 2026-12-26).

Miners and validators belong to different people, and bittensor 11 signs requests in
a format that a bittensor 10 neuron does not know: a subnet would have to switch on one day.

## What it does

**1. May it launch?** `subnet-auditor PATH --netuid N` holds the code against the subnet's live
settings. A validator that sends too low a version key loses its weights,
and with commit and reveal the chain still answers "success". Behind the board stand 20
static checks with file and line, tried on 30 public repositories. It also runs as a [web page](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/), a GitHub Action
and a server for AI coding tools.

**2. Move it.** `subnet-auditor migrate apply PATH --adapter --write` changes import lines (in tests
also patched paths) and requirements and adds an adapter: one or two plain Python files
that carry bittensor 10's API to 11.3.

- **The code stays.** No rewrite, no new package. One requirement line can replace the files.
- **No flag day.** Requests and weights keep bittensor 10's format, so migrated
  and unmigrated neurons work together. The adapter runs on bittensor 10 too:
  change the imports first and the version later.
- **`migrate prove`** asks a chain the same questions through both SDKs, for the
  team's own subnet, and compares every answer. It reads only and needs no wallet.
- **`migrate rehearse`** runs the repository's own tests on both versions and names what broke.

Teams that want bittensor 11's own API get it step by step: `apply --scaffold` makes the
safe rewrites and generates a signing client and a server that checks every signature, `tasks`
lists the rest for a person or an AI coding tool, and `verify` accepts only changes that add no problem.

## Proof

- **Same answers.** 3,915 comparisons between bittensor 10.5.0 and the adapter on
  11.3 on the official local chain: reads, weights, payments,
  signed messages and a subnet with old and new neurons. None differs
  but for 11 known cases, explained in the report. On the main network 1,349
  questions about one subnet gave the same answers, but for 3 known cases.
- **The board is right.** On the local chain it foretold in 16 of 16 cases whose weights are
  counted; 3 of the lost ones had been told "success".
- **Real code.** On nine public subnet repositories at pinned commits the adapter
  settled 2,233 of 2,293 (97.4%) findings, 528 of 588 without logging calls, and changed 241 lines: imports,
  requirements and the paths that tests patch. The way to bittensor 11's own API
  settled 1,707 of 2,293 (74.4%); 1,705 of the 1,707 are logging calls. Neither
  added a finding or broke a file.
- **Their own tests.** Four public subnets' tests ran before and after: 5,586 pass on both,
  12 fail after, all about bittensor 10 itself or its absence.
- **Anyone can check it.** A script makes the adapter again from the official
  bittensor 10.5.0 wheel. CI repeats the chain proof every day with the newest 11.3 on the chain's newest builds.
- **We checked the checks.** Of 200 mistakes planted in the adapter they noticed 157; each miss is
  listed with its reason.
- **It runs.** The official template's own miner and validator, migrated with one
  command, set the expected weights on a local chain, on bittensor 10 and 11.
- **More than 1000 unit tests** run on three systems.

## Who it is for

- Teams that run a bittensor 10 subnet or start from the official template.
- Reviewers of a subnet's readiness.

## Go-to-market

- **Channels**: Bittensor developers, and subnet teams' repositories,
  where we open a pull request once the maintainers agree.
- **Funnel**: a one-line scan, a dry run, `prove`, then one small pull request.
- **Metrics**: repositories scanned, migration pull requests merged, Action installs.

## Sustainability

- Each SDK release is checked against the adapter by CI; its API index and the
  adapter are generated.
- MIT licensed, standard library only, nothing to host.
- We will seek an ecosystem grant.

## Status and honest limits

- No outside team has used it yet. A "Migration report" issue template invites the
  first.
- The adapter leaves out staking and other calls that hardly any published subnet
  makes. They raise an error that names bittensor 11's call.
- Writes were compared on a local chain only, the main network was only read, and
  no team has operated a migrated subnet yet.
- The adapter is a bridge of about 12,800 lines, most of them bittensor 10.5.0's
  own code.
