# Three blind exams for the update leaflet

Does [`subnet-auditor update`](../docs/updates.md) tell what matters, and is what it tells right? We drew real updates of
public subnet repositories at random and asked readers who had not seen the tool's page.

**In short:** of the 32 most important changes of the second exam it told 23, named the place of 8 and missed 1.
**Its sentences were not right often enough:** in the third exam 12 of 36 leaflets held a wrong statement. That is more
than the bar we had set, so we made the page claim less.

| | First | Second | Third |
|---|---|---|---|
| Asked | what is missed | what is missed, and what is wrong | what is wrong |
| Updates | 89 | 75, of 52 repositories | 36, of 36 repositories |
| Most important changes missed (bar: 30%) | **21 of 48 (44%)** | 1 of 32 (3%) | not asked |
| Wrong statements (bar: 1 in 3 leaflets) | not asked | **33 in 75 leaflets** | **16 in 36 leaflets** |
| Leaflets with a wrong statement | not asked | 17 | 12 |
| Result | failed | first bar passed, second failed | failed |

Bold is worse than the bar. Both bars were set before the first draw.

## How they went

1. **The draw.** Commits of the default branches from the last 90 days, by a random number that was fixed beforehand. For the
   second and the third exam the tool was frozen first, and no update was used twice.
2. **The answers first.** In the first two exams AI readers saw only the raw difference, without tests, documents and lock
   files. They wrote down what somebody who runs the code has to know, and rated it from 1 to 3. These answers were locked
   before they saw a leaflet.
3. **The marks.** *Told*: the leaflet says what changed. *Named*: it names the function or the file, and a person has to look.
   *Missed*: neither, also where the file stands behind "and 5 more". A line is wrong where the difference contradicts it.
   The readers of the second exam gave the marks themselves, with the order to be strict.
4. **The third exam** gave two AI judges the difference and the leaflet, with the order to find every wrong statement, and every
   change that the leaflet calls nothing.

## The second exam in full

| Rated | Told | Named only | Missed |
|---|---|---|---|
| 3, most important | 23 | 8 | 1 |
| 2 | 27 | 30 | 0 |
| 1, small | 13 | 12 | 0 |

In 16 of the 75 updates there was nothing to tell.

## What was wrong in the third

Only 6 of the 16 stood in the 130 lines about single changes. The others stood in the sentences that sum a page up:

- 4 times a changed file was said to change "nothing that a program does or needs": a Dockerfile, a file list in
  `pyproject.toml`, a feature in `Cargo.toml`, a new data file. The judges found 3, we found the fourth while mending;
- how many files "are named above" did not add up, because some stood behind "and 13 more";
- "the authors do not mention it", where they had described the change in other words.

## What we changed after it

The page now claims only what can be checked word for word. It says "the authors do not **name** it", and "**going by names**, 2
changes may touch rewards". It lists the files that stand behind "more". A file counts as unchanged only if nothing but remarks,
layout, labels or the settings of the authors' own tools differ. Each repair has a test. We made the 36 leaflets again and looked
at the 16 places: they are mended, or say less. **That is a repair and no new exam: how often the page is wrong now, nobody has
measured.**

## What this does not show

- Readers and judges were AI models, not miners. They make mistakes too.
- Only default branches were read. Updates whose difference is longer than 2,500 lines (third exam: 1,500) were left out: 11
  in the first exam. Those are the ones that are hardest to read.
- No repository is named here: the exams judge our page, not their code.

The totals are in [`update-exam.json`](update-exam.json).
