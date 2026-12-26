# Census: every subnet of the main network, in totals

Read on 2026-12-26 at block 9,806,544 (runtime 602), without names on purpose.

| What | Number |
|---|---:|
| Subnets on the main network | 144 |
| Neurons that announce an address | 4,893 |
| ... served with bittensor 10 or older | 3,844 of 4,893 (79%) |
| Public repositories that the owners name on the chain | 124 |
| ... that cannot be cloned | 6 |
| ... without any use of bittensor for Python | 11 |
| ... that use it | 107 |
| Of these: bittensor 11 breaks something | 78 of 107 (73%) |
| Of those that declare a version: shut out bittensor 11 | 57 of 99 (58%) |
| ... take only bittensor 11 | 36 of 99 (36%) |
| ... take both, differ from file to file, or do not say | 6 of 99 (6%) |
| Places that break | 13,057, half of the repositories have 52 or more |
| ... settled by `migrate apply --adapter` | 12,703 of 13,057 (97%) |
| ... repositories with no code left to change, at most a lock file or a requirement | 34 of 78 (44%) |
| New findings / files that no longer compile | 3 / 0 |
| Subnets that ask for a version key | 39 of 144 (27%) |
| ... whose code was read | 31 |
| ... the code sends one that is accepted | 19 |
| ... the code sends one that is too low | 0 |
| ... cannot be told from the code | 12 |
| ... names no key: accepted with bittensor 10, refused with 11 | 3 |
| Repositories where this tool failed | 0 |

The list comes from the chain, where a subnet's owner can name a repository. Each public one was cloned and read; nothing from it was installed or run. [`examples/census/census.py`](../examples/census/census.py) does it again for anybody.

What it does not say: a repository on the chain need not hold all of a subnet's code, nor the code that runs. An address was announced once and may be old, and many neurons write a number of their own there. The places are this tool's static count. Settled means that the scan no longer finds anything there, not that somebody ran it.
