# Miners' rewards that are held back: 90 days, in totals

Read on 2026-12-27 up to block 9,812,111, every twelve hours, without names on purpose.

A subnet can send miners' rewards to neurons of its own owner. The chain destroys or recycles that part, so no miner
gets it, and notes how large it was. Many subnets do so by design.

| What | Number |
|---|---:|
| Subnets that are read | 144 |
| ... that hold back nothing now | 90 |
| ... that hold back half or more | 46 |
| ... that hold back everything | 27 |
| Steps up in 90 days, by a fifth of the rewards or more, that held for most of the next three days | 96, on 59 subnets |
| Steps down | 100, on 64 subnets |
| Of the steps up: on a subnet with a public repository whose history reaches back to the week before | 74, on 44 subnets |
| ... **of these subnets, had at least one step without a commit on the main branch in the week before** | **17 of 44** |
| ... of these steps, had no commit in that week | 25 of 74 |
| Not known: on a subnet that names no public repository on GitHub | 11 |
| ... the repository is younger, or cannot be read | 11 |

One subnet that went to and fro makes 7 of the 25: the count of subnets says more.

So whoever follows only the code misses a part of these steps, and whoever follows only the chain learns of them once
they are there. That is why this tool shows both.

A step is known to twelve hours here, and a commit within these hours counts as one before the step, so "without a
commit" is rather counted too low. The time is the one that a commit carries; it may have been pushed later.

What it does not say: why a subnet did so, and whether the commits of the others had anything to do with it. Other
branches, private code and what a team wrote in its chat are not looked at.
[`examples/held-back/study.py`](../examples/held-back/study.py) does it again for anybody; a later run gives other numbers.
