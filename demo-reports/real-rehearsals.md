# The own tests of public subnets, before and after

We picked six public subnet repositories and ran the tests that they bring along with `migrate rehearse`: once on
bittensor 10, once migrated with `migrate apply --adapter` on bittensor 11.3.17, and compared them test by test. We picked
them because they have tests and are written for bittensor 10; how they would do was not known before. Five gave a
result, the sixth did not, and all are here.

| Repository | bittensor before | Files changed | Pass before and after | Pass before, fail after |
|---|---|---:|---:|---:|
| hone-subnet-org/hone-subnet (SN5) | 10.5.0 | 9 | 2,024 | 1, a test of the import itself |
| ridgesai/ridges (SN62) | 10.5.0 | 26 | 1,664 | 1, a test of bittensor 10's insides |
| minos-protocol/minos_subnet (SN107) | 10.3.1 | 11 | 1,583 | 10, all tests of the installed bittensor 10 |
| hanlinai/engy (SN53) | 10.5.0 | 8 | 322, but they show nothing: see below | 0 |
| bitcast-network/bitcast (SN93) | 10.5.0 | 30 | 315 | 0 |
| taoshidev/vanta-network (SN8) | 10.3.0 | | no result | no result |

Run on 2026-12-25 by [real-rehearsal.yml](../.github/workflows/real-rehearsal.yml), which names each commit, Python
version and set of packages. The first five gave the same outcome for every single test in four runs in a row,
two in our development repository and two here (the last is run 51797889996). Its jobs compare each new run with
[these results](real-rehearsals.json), test by test: green means "as published", not "nothing breaks".

**What this does not show.** A rehearsal shows what the tests check, no more, and many of these tests check code that
has nothing to do with bittensor. Nobody has operated one of these
subnets after the migration. The teams did not ask for this, and nothing here is a judgement of their code.

## Every test that failed after the migration

`apply` had named each of these places in its report before any test ran.

- **SN5**, `test_base_neuron_setup_raises_clearly_when_bittensor_missing` puts `None` in the place of bittensor, to see
  what happens when it is missing. The migrated code imports the adapter instead, which is there. The rehearsal
  passed it when it ran again by itself, and lists it as such; we count it as a failure here.
- **SN62**, `test_historical_owner_hash_does_not_retain_closed_clients_in_sdk_cache` reads the size of a private cache in
  bittensor 10's client (`_get_block_hash.cache_info()`). The adapter's client has no such cache.
- **SN107**, ten tests in `tests/test_im2_bt_compat.py`, in classes named `TestRealSdk…`. They load the installed bittensor
  and check that it is the pinned 10.3 with 10.3's functions. On 11.3 it is not. The code that they protect uses
  the adapter; these tests have to be pointed at it by hand.

**SN53** has verdict `NOTHING SHOWN`: its tests put a stand-in in the place of bittensor and never load the real one, so
they would pass with any version. The tool says so instead of reporting a success.

## Tests that passed on neither side

They say nothing about the migration: 24 in SN5 (they need commits of the repository's history, macOS, Docker or a
`.venv` folder), 8 in SN62 (Docker) and 1 in SN107 (skipped by its own condition).

## The one without a result

**SN8**'s tests took down the machine that they ran on, every time: with 7 GB of memory and with 16, without and with a
process space of their own. We do not know why. Two of these runs left a log, and both end in the tests on
bittensor 10.3.0, before any migrated code ran; the later two left none. So this says nothing about the migration,
for or against. The workflow leaves the repository out since then; how it was run, with one of its
packages replaced by the version for bittensor 11, is in commit 171d967f886f2a586cb41e352aff9cb5347ffd21.

## What these runs found in our tool

The first runs went worse, and most of that was our fault. Fixed because of them, each with a test:

- a script that tests also import could not find the adapter;
- a stand-in that a test puts in the place of bittensor did not reach the migrated code;
- tests that replace the wallet class by its path in a text missed the adapter's;
- a client that a test builds without its constructor could not be closed;
- a test that replaces `open()` broke our recording of the results, and a random name in a test counted as a failure;
- the copies had no git history, which some tests read.

After the changes to the adapter the whole [chain proof](chain-proof.md) ran again.

## Again

On a machine that you can throw away, because this runs the repository's code:

```bash
git clone https://github.com/bitcast-network/bitcast && git -C bitcast checkout b6fe72832f123f029afd2187869ccfc392e475ce
subnet-auditor migrate rehearse bitcast --install "-e .[dev]"
```
