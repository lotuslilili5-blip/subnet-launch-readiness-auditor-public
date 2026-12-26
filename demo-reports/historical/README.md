# Historical demo reports (not current results)

These reports were generated on 2026-12-16 by an earlier development revision
of the auditor. Later commits tightened several checks, so these numbers are
**not** what the auditor in this repository produces. They are kept only as a
record. For the current demonstration, see [../README.md](../README.md).

Shared limits of every report here:

- Produced by an earlier auditor revision at threshold **70** (the CLI default),
  not the judge threshold of 80.
- The target commit was not recorded; the target path `demo-repos/...` is not
  shipped with this repository.
- None of them has been re-run or re-verified with the current auditor.

| File | Target as recorded | Recorded result (threshold 70) | Status |
|---|---|---|---|
| `bittensor-subnet-template.{md,json}` | RaoFoundation/bittensor-subnet-template, run with `--archived` | 77.38/100, exit 0, 13/5/2 | **Superseded.** The current auditor gives 79.37, 14/4/2 on commit `539b77c`. Current report: [../rao-template-539b77c-audit.md](../rao-template-539b77c-audit.md) |
| `specwright.{md,json}` | specwright | 75.40/100, exit 0, 16/0/4 | Historical, not re-verified |
| `subnet-template.{md,json}` | subnet-template (named as latent-to/subnet-template in an earlier summary) | 58.40/100, exit 1, 12/3/5 | Historical, not re-verified |
