# subnet-auditor

**It holds a Bittensor subnet's code against the live chain: before a launch, at every update, and through the move to
bittensor 11.** The code alone can look fine while the chain counts nobody's weights, or pays no miner. The static checks read the repository without executing it. Public chain queries need no wallet or key.
`migrate prove` installs SDKs. Only run `migrate rehearse` on trusted projects. It installs dependencies and runs the project's tests.

```bash
# which subnets hold back their miners' rewards now
uvx subnet-auditor watch
```

or, to keep it:

```bash
pipx install subnet-auditor

# before a launch: GO, LOOK FIRST or NO-GO
subnet-auditor path/to/subnet --netuid N
# before an update: what it changes for you
subnet-auditor update path/to/subnet --days 7 --netuid N
# when a subnet's rewards changed, and the commits before
subnet-auditor timeline N
# before you mine there: what a place costs, and how many of the last ones earned that back
subnet-auditor join N
# who decides what its miners are paid, which rules its owner changed, and what becomes of new miners
subnet-auditor validators N
subnet-auditor rules N
subnet-auditor why N UID
subnet-auditor newcomers N
# what bittensor 11 breaks, and the move to it with your code
subnet-auditor migrate scan path/to/subnet
subnet-auditor migrate apply path/to/subnet --adapter --write
```

A subnet can also be the address of a public GitHub repository. Python 3.11 or newer and git are all it needs: it brings
no other package.

| When | What you get | How it was checked |
|---|---|---|
| Launch | GO, LOOK FIRST or NO-GO, with the line to change | [right in 16 of 16 cases](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/demo-reports/launch-board.md) on a local chain |
| Update | the authors' words, the code and the chain side by side | [blind exams, with their misses](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/demo-reports/update-exam.md) |
| bittensor 11 | one command, one adapter file, your code kept | [3,915 comparisons of 10 and 11](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/demo-reports/chain-proof.md) on the official local chain |

It is a tool for a careful look, not a promise: it reads the code by names, and what it could not check it lists as not
checked.

- [Without installing](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/): type a subnet's
  number, or look at [the rewards that are held back](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/bulletin.html),
  or [who decides the pay](https://lotuslilili5-blip.github.io/subnet-launch-readiness-auditor-public/validators.html).
- [The README](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/README.md), with the
  limits, and every report
- [Updates](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/docs/updates.md),
  [the move to bittensor 11](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/docs/migration.md),
  [GitHub Action, commit hook and AI coding tools](https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/blob/main/docs/integrations.md)
  (`subnet-auditor-mcp` is the server for the last)
