# The launch readiness audit on real subnet repositories

We ran the audit ourselves on public repositories at pinned commits, on
2026-12-24 with Python 3.13. The teams did not ask for it and do not endorse
it. The tool reads files and never runs the repository's code. A score says how
much of the evidence it looks for is in the files, not whether a subnet works,
is safe or is ready to launch.

| Repository | Commit | Score | Gate at 80 | Pass / warn / fail |
|---|---|---:|---|---|
| [BitMind-AI/bitmind-subnet](https://github.com/BitMind-AI/bitmind-subnet) (SN34) | `5fd96727b8f41d8376348f6dd8a11cd5069bce45` | 97.22 | passed (exit 0) | 18 / 1 / 0 |
| [taoshidev/vanta-network](https://github.com/taoshidev/vanta-network) (SN8) | `af32baa766a417d0b35d5286eac9be28abf3134e` | 92.46 | passed (exit 0) | 17 / 1 / 1 |
| [macrocosm-os/data-universe](https://github.com/macrocosm-os/data-universe) (SN13) | `45adf5a142a19194b30f438f26bb050812911a3e` | 81.34 | passed (exit 0) | 16 / 1 / 2 |

The counts are of the 19 scored checks. We compared every one of these verdicts
with the code by hand, the passes too.

## What did not pass

| Repository | Check | What the audit found |
|---|---|---|
| SN34 | `.gitignore` (warn) | `.gitignore:68` is `~/.bittensor/`, which Git does not expand: it ignores nothing |
| SN8 | links (warn) | 2 of 187 links lead to a file that is not there: `docs/validator_rest_server.md:3619` and `:3760` |
| SN8 | `.gitignore` (fail) | no pattern for wallets or hotkeys |
| SN13 | links (warn) | 1 of 107: the image at `README.md:4` is not there |
| SN13 | CI (fail) | no CI configuration in the repository |
| SN13 | `.gitignore` (fail) | no pattern for wallets or hotkeys |

A missing `.gitignore` pattern is no leak. It means that a wallet folder copied
into the checkout could be committed by accident.

## How often the audit is wrong

On 2026-12-23 we tried the version of that day on 30 public subnet repositories
and read its results against the code. It was not good enough. It called 17 of
them a hard fail for a missing miner or validator entrypoint:

- 10 of these were wrong: the program was there, started by a script, a pm2 file
  or a command line tool that the audit did not follow;
- 4 were so by design, for example where miners hand in code instead of running
  a program;
- 3 were right.

It also missed calls that set weights, and test commands in CI. We rewrote most
of the checks, ran the same 30 again and read every warning and failure. Two hard
fails are left, and both hold: one repository has no program for either role, the
other none for miners. Of the other 28, 15 pass the gate at 80 and 13 stay below
it. Where a program exists but is not Python code that the audit can read, the
verdict is now a warning that says what to look at.

This is no independent measure of accuracy: the rules were improved on the
same 30 repositories, and the reading was our own. On a layout that is not among
them the audit can still be wrong. If it is on yours, please open an issue.

## Reproduce

Next to a clone of this repository named `auditor-tool`:

```bash
git clone https://github.com/BitMind-AI/bitmind-subnet sn34 && git -C sn34 checkout 5fd96727b8f41d8376348f6dd8a11cd5069bce45
git clone https://github.com/taoshidev/vanta-network sn8 && git -C sn8 checkout af32baa766a417d0b35d5286eac9be28abf3134e
git clone https://github.com/macrocosm-os/data-universe sn13 && git -C sn13 checkout 45adf5a142a19194b30f438f26bb050812911a3e
cd auditor-tool
for subnet in sn34 sn8 sn13; do python3 -m auditor ../$subnet --threshold 80; echo "exit=$?"; done
```
