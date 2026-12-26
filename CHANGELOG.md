# Changelog

## Unreleased

**Code and chain together.** `subnet-auditor --netuid 13` holds a subnet's code against its live settings and says GO, LOOK
FIRST or NO-GO: above all whether the chain will count the weights that its validator sends. Also on the web page, in the
GitHub Action (`netuid`) and for AI coding tools (`check_launch`). Held against the official local chain it was right in
16 of 16 cases (`demo-reports/launch-board.md`).

**One pass mark.** The audit passes at 80 wherever it is started. Until version 0.8.0 the command line and the
server for AI coding tools passed at 70 unless told otherwise, and the GitHub Action, the commit hook and the web page at 80.
A pipeline that relies on the old mark gets it with `--threshold 70`.

**The audit is stricter where a pass meant little**

- The official template's example protocol and reward are no subnet: while they are all there is, the audit is a hard fail.
- A scoring function that nothing in the repository uses is a warning.
- A program that imports a file of its own repository which is not there is a warning.

**And milder where it was wrong**

- A published development key (`//Alice` and the like) in code that runs is a warning. It is no leak: everybody has it.

**The migration scan sees more**

- Calls on a client that a file is handed without importing bittensor, and calls on clients under other names. In 30 public
  subnet repositories 53 of 165 calls of the client were missed before, none now.
- Packages that are installed from git are named as not read, and `verify` says so beside its result.
- `UnstakeAll` and `UnstakeAllAlpha` get a note: they sell on every subnet, without a price limit.
- `set_reveal_commitment` names its nearest successor in bittensor 11.

**On the web page**, the list of places fits a phone.

## 0.8.0

The version of the first public snapshot. What it could do is in the README of that commit.
