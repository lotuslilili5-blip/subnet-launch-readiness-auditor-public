# Beside a migration made by hand

In November 2026 the team of a large public subnet, taoshidev/vanta-network (SN8), opened a pull request that
moves it from bittensor 10 to 11: [#987](https://github.com/taoshidev/vanta-network/pull/987). We ran our command on
the commit that it starts from, `00465980367fd985eacdd668b99e5a6f5c31a826`, and put the two changes side by side
(2026-12-25; the pull request was open, at `6fe0e9c964e5362c5d12020a0ef8724156f3a35e`).

| | The team, by hand | `migrate apply --adapter` |
|---|---:|---:|
| Files changed | 90 | 35 |
| Lines added / removed in them | 2,305 / 6,021 | 40 / 38 |
| Files added by the tool | | the adapter's two files, in two places |
| Findings of `migrate scan` before | 141 | 141 |
| Left after it | | 2: the pins of `bittensor-wallet` and `bittensor-cli` |

All 35 files are among the 90 that the team changed.

**This is no contest.** The team did more than migrate: it moved to signed HTTP requests of its own, took
dead code out and went to a newer Python. Its code has no bittensor 10 left in it, ours would carry the adapter. Its
change is made by people who know the subnet; ours was compiled and scanned, and nobody has run it. What the table does
show is the size of the work, and that a subnet can take the step to bittensor 11 first and the rest in its own time.

## Again

```bash
git init vanta && cd vanta
git fetch --depth 60 https://github.com/taoshidev/vanta-network pull/987/head
git diff --shortstat 00465980367fd985eacdd668b99e5a6f5c31a826 FETCH_HEAD    # the team's change
git checkout 00465980367fd985eacdd668b99e5a6f5c31a826
subnet-auditor migrate apply . --adapter --write
git status --short && git diff --shortstat
```

We are not connected with the team, and it has not reviewed this page.
