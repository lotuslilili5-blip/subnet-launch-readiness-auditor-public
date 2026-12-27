# Miners' rewards that are held back: 90 days, in totals

Read on 2026-12-27 up to block 9,815,954, every twelve hours, without names on purpose.

A subnet can send miners' rewards to neurons of its own owner, and the chain burns or recycles what arrives there. Since
19 October 2026 its owner can also set a split of all rewards that has a part burned or recycled before anybody gets one.
Both are counted here, as a part of what neither the validators nor the owner get. Many subnets do so by design.

| What | Number |
|---|---:|
| Subnets that are read | 144 |
| ... that hold back nothing now | 75 |
| ... that hold back half or more | 56 |
| ... whose miners get nothing | 34 |
| ... whose owner's split burns or recycles a part | 13 |
| ... that pay nobody anything now, so they count nowhere above | 5 |
| Steps up in 90 days, by a fifth of the rewards or more, that held for most of the next three days | 104, on 65 subnets |
| ... that came with a split that burns or recycles more, a call of the owner that no repository shows | 9, on 8 subnets |
| ... where the miners got no less of all rewards than before | 1 |
| Steps down | 100, on 64 subnets |
| Of the steps up: on a subnet with a public repository whose history reaches back to the week before | 80, on 49 subnets |
| ... **of these subnets, had at least one step without a commit on the main branch in the week before** | **19 of 49** |
| ... of these steps, had no commit in that week | 27 of 80 |
| Not known: on a subnet that names no public repository on GitHub | 12 |
| ... the repository is younger, or cannot be read | 12 |

One subnet that went to and fro makes 7 of the 27: the count of subnets says more.

So whoever follows only the code misses a part of these steps, and whoever follows only the chain learns of them once
they are there. That is why this tool shows both.

A step is known to twelve hours here, and a commit within these hours counts as one before the step, so "without a
commit" is rather counted too low. The time is the one that a commit carries; it may have been pushed later.

What it does not say: why a subnet did so, and whether the commits of the others had anything to do with it. Whoever is
paid can burn it afterwards by a call: that is not held back, and not counted. Other branches, private code and what a
team wrote in its chat are not looked at.
[`examples/held-back/study.py`](../examples/held-back/study.py) does it again for anybody; a later run gives other numbers.
