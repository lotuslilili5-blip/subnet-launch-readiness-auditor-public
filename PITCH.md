# Subnet Launch Readiness Auditor: pitch

Move a bittensor 10 subnet to bittensor 11 with evidence: find the code that
must change, rewrite what is safe, generate the signed HTTP layer, hand the
rest to a person or an AI coding tool as tasks, and check the result
statically against the 11.1 API.

## Problem and why now

bittensor 11 is a breaking major release. The Axon, the Dendrite and the
Synapse are gone: a miner serves its own HTTP endpoint, and every request is
signed with `bittensor.http_auth`. The Subtensor API changed as well: chain
writes such as setting weights become intents (`SetWeights`) that a client
executes. A bittensor 10 subnet must move its networking, chain calls,
command line and logging; the archived subnet template is bittensor 10 code
too.

Most v11 tools stop at a list of findings. A list says what is wrong, but it
neither changes the code nor checks the team's changes against the new API.

## What it does

`python3 -m auditor migrate` has five subcommands, in the Python standard
library:

- `scan`: each bittensor 10 usage it finds, by file and line, tiered as
  automatic, task with an exact 11.1.0 target, structural, or uncertain.
  Each finding is checked against committed indexes of the 10.5.0 and 11.1.0
  public API.
- `apply`: the automatic tier as a reviewable diff, by default written only
  to a clean git tree. `--scaffold` generates, for each Synapse, pydantic
  request and response models, a FastAPI router that checks the signature
  and the caller before it calls the handler, and a client that signs what it
  sends.
- `tasks`: what is left, as a list for a person or an AI coding tool; each
  task gives its place, the 11.1.0 target and signature, and the command
  that accepts the result.
- `verify`: compares the migrated tree with the code before it, statically:
  no bittensor 10 usage left or added, no changed file that stops compiling,
  and the generated network layer intact.
- `ai` (optional): works through the task list with a model the user
  chooses and keeps only the changes `verify` accepts.

It also audits launch readiness: 20 static checks, a 0-100 score with file
and line evidence, and exit codes for CI. The audit, the scan and the task
list run as a GitHub Action.

## Proof

- **Nine public subnet repositories** at pinned commits: the subnet template
  and Subnets 1, 4, 12, 13, 22, 34, 56 and 62. The scan found 2,309 bittensor
  10 usages. `apply` rewrote 1,706 of 2,309 automatically (73.9%);
  1,705 of the 1,706 are `bt.logging` calls moved to Python's `logging`. It
  generated 6 network-layer files, and `verify` found no new finding and no
  changed file that stops compiling. `examples/real-subnets/measure.py`
  reproduces the table. Nearly all automatic rewrites are in three
  repositories; in five others the findings become the task list, and in one
  the scan finds nothing.
- **An example subnet migrated end to end**: scan, apply, tasks, a recorded
  AI step (Claude Code working through the list) and verify, replayed offline
  in one command. Under the real bittensor 11.1.0, with no chain, the
  migrated validator queries the migrated miner, gets the right answer and
  scores it, while unregistered and permit-less callers are refused: 7 of 7
  runtime checks.
- **The generated network layer against bad requests**: under bittensor
  11.1.0 with test wallets, all 15 cases behaved as expected: a valid request
  was answered, and unsigned, altered, replayed, wrongly addressed,
  unregistered and permit-less requests were refused.
- **More than 480 unit tests** run in CI on every push, along with a
  self-test of the GitHub Action; another repository's workflow has run it
  too.

## Who it is for

- Teams running bittensor 10 subnets, and new teams starting from the
  archived template.
- Reviewers and validators who want an evidence-backed read of a subnet's
  launch readiness and migration progress.

## Go-to-market

- **Channels**: the Bittensor developer community, and subnet teams'
  repositories, where we open a migration report or pull request once the
  maintainers agree.
- **Funnel**: a zero-install scan, an `apply` dry run on the team's code, the
  GitHub Action in CI, then the task list for their AI coding tool.
- **Partners**: subnet teams willing to be the first migrations, and the SDK
  maintainers, to keep the rules in step with each release.
- **Metrics**: repositories scanned, automatic rewrites accepted, migration
  pull requests merged, and Action installs.

## Sustainability

- Each SDK release means a new index, built by the generator in the
  repository, and a check of the generated code against it; every rule is
  checked against both indexes.
- MIT licensed, standard library only: nothing to host and nothing to pay
  for.
- We will seek a subnet or ecosystem grant to keep the indexes current.

## Status and honest limits

- No outside team has tried it yet. A "Migration report" issue template
  invites the first ones.
- Verification is static, plus a limited runtime check of the example: no
  migrated subnet has run on a chain here.
- It targets bittensor 11.1. Under 11.3.16, the latest release, the
  generated server refuses every signed request, because 11.3 requires the
  server to say which signature scheme to trust for each sender. `apply`
  therefore pins `>=11.1,<11.2`; 11.3 support is the next step.
- How much is automatic depends on the code: in six of the nine
  repositories, at most one finding was rewritten automatically.
