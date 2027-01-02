# Changelog

## 1.5.0

**Does a place on this subnet pay?** `subnet-auditor join N` tells a miner before the fee is paid: what a place costs, how
many of those who came 10 to 30 days ago have earned that back and how soon, how many have lost the place since, what the
places get today, who decides it, and which rules the owner changed. With `--cost` it says how many would have earned more
than place and machine cost. The new [dashboard](web/join.html) shows all subnets side by side and takes the reader's own
cost, which stays in the browser. AI coding tools ask with `check_before_joining` ([method and limits](docs/join.md)).

It is worked out from samples, one every 12 hours. So it was compared with the chain's own record of every payout in 30 days
(`tools/check_payback.py`): on fourteen subnets 2,715 of 2,848 newcomers were judged alike. Where pay is often too short
for samples, the report and the dashboard say so. A second program, written apart from the tool, held a small sample
fixed beforehand against the chain: the same prices and verdicts, but for one half day on one subnet
(`tools/recheck_join.py`).

**Is my place in danger?** On a full subnet a newcomer takes somebody's place, and the chain has a rule for whose. `why N
UID`, its web page and `explain_miner_pay` now say how many others have to go before the miner, how many of these get
nothing, until when it is protected, and which places got somebody new in the time compared. The page draws that line. Held
against whose place it was, 478 of 478 places taken on 120 subnets were the ones that the tool names one block before
(`tools/check_line.py`, every day again with the newest newcomer of each subnet).

**A UID means the miner that has the place now.** `why N UID` used to answer for the one who had it at the last payout. So
somebody who had just come was told about another miner. Now it says that there was no payout since, until when the place is
protected, and by which address to ask about the one before.

**The price of a place is named in full.** On a few subnets a part of the price is not burned but locked, and set free as
the miner earns: `newcomers N` says so now instead of "not given back".

**Long readings.** `rules` and `newcomers` send the node that keeps the past fewer requests for the same answer. How long
they take depends mostly on how busy that node is. `join`, `newcomers`, `rules` and `why` say at a terminal that it takes a
while, and Ctrl-C ends them at once.

**The name alone shows what can be asked.** `subnet-auditor` without anything after it lists its questions, and a command
without its subnet number says what it needs. Before, `subnet-auditor why` answered that there is no folder `why`.

**A real answer without a network.** `python3 examples/why-offline/run.py` works out two reports of `why` from recorded
answers of the chain, in about a second ([what it shows](examples/why-offline)).

**A heading about a miner's pay starts no miner.** The audit took a documented command for a possible start of the miner when
only the heading above it spoke of something that belongs to the miner, as in "Why did a miner's pay change?". It asked to
verify that by hand. Now it does so only if that heading also speaks of running, starting or setting up.

**`why` answers in two more cases.** Both are about somebody who came in the very block of a payout. Where the newcomer took a
miner's place, the chain wiped the share of the one who had just been paid. Where the subnet still had a free place, the list
of places became longer than the record of the payout. `why` refused to answer for that subnet. It now reads such a payout,
gives the pay to whoever had the place when it was made, and says so when the miner asked about was the one replaced.

**Six pages in Chinese**, with a [Chinese first page](README.zh.md): rewards held back, who decides, changed rules, new
miners, a miner's pay, and the one to read before joining a subnet. They show the same data with the same scripts, and a
test compares each number with the English page.

**Who decides, for 90 days again.** The page about validators went back to 2 December, because 1.3.0 had left out the older
days. They are there now: 11,516 readings, one for each subnet and day. The tool itself worked out 3,590 of them anew, all
those in which the quicker reading could be wrong. Of 300 others, drawn at random, it gave the same answer for all.

**Repaired.** When all miners together get nothing any more, `why` printed a sentence with words missing. It wrote very large
multiples like 1.2e+06, and "100 % less" where a little was left. `newcomers` no longer counts in how many days next to no
pay would earn the fee. `validators` said "stopped counting" of scores as if that were still to come. Its page wrote the
name `tao.bot` with a capital, and the page about newcomers wrote 1 % where the command says "under 1 %".

## 1.4.0

**Why did my miner's pay change?** `subnet-auditor why N UID` compares two payouts by the chain's own record of each and
says which of the two sources moved: what all miners get, or this miner's part of it. For the part it pays once more by the
chain's rule with the earlier scores of each account, so it says whose new scores did what, and it lists the rules that were
changed in between. Where that rule does not give what the chain has written down, it names nobody, and where the two
payouts cannot be compared, it names no source. The same on a [web page](web/why.html) that runs in the browser, and for AI
coding tools with `explain_miner_pay` ([how](docs/why.md)).

## 1.3.0

**Which rules did a subnet change?** A subnet has more than 40 settings, its owner can change most of them, and the chain
sends nobody a message. `subnet-auditor rules N` says 42 of them in plain words, shows how the other subnets have each, and
lists what was changed in the last days with the block. AI coding tools ask with `show_subnet_rules`, and the dashboard
shows the last 90 days of every subnet, for miners, validators or holders alone, with a feed (`docs/rules.md`). A daily
check compares what the tool reads with the node's own answer, and each name, key and default with the catalogue that the
chain itself carries (`tools/check_rules.py`).

**What becomes of new miners?** `subnet-auditor newcomers N` samples miner pay every 12 hours: how many of the last
newcomers were ever paid, how many are paid now, and how many were replaced without pay.
It compares the first observed payment interval with current protection and reports separate times for the last
sample and current settings. The dashboard and `show_newcomers` use the same readings ([method](docs/newcomers.md)). What a
miner is paid is compared every day with the chain's own record of the last payouts (`tools/check_newcomers.py`).

**Update evidence.** The code verdict remains visible when a requested chain receipt fails. Automation
still stops. The daily reward comparison separates the commit from its historical baseline and shows
up to three later readings, including gaps and changes in percentage points.

**Browser checks.** Starting another check clears the previous patch. The download and its command
identify the project and, for GitHub, its revision. The SN50 example includes an offline extract of
31 readings and the block where the miner share changed.

**Update reports.** Reward receipts retain partial readings and distinguish absent incentive vectors from
all-zero vectors. The report identifies unambiguous launcher target changes, preserves runtime checkpoint versions
and treats numeric reward identifiers as values. Small shares stay visible near 0 % and 100 %.

**Launch checks.** The auditor follows fixed Typer command registries without importing the target project.
The website links directly to a historical reward case, a launch check and a migration example.

`validators N` says so when a subnet is not started yet, as then nobody is paid whatever the scores say.

Correction: the list of real changes of owner held 17 for 90 days. It had left out young subnets, and subnets whose owner
changed more than once. There were 31, and the tool tells of 24 of them beforehand (`demo-reports/owner-changes.json`).

Correction: the days that the page about validators brought along came from a quicker reading. Of 2,601 readings 58, on four
subnets, named another account as the one that decides, and 11 gave another share to the others. The days since 2 December
2026 were worked out anew with the tool itself; the older ones are left out.

The daily check tells a node that does not answer from a number that differs, and only the second opens an issue.

The page about validators shows an announced move of the owner for 90 days instead of 30: one came after 35 days.

`subnet-auditor --help` names every command.

A connection to the chain that breaks off is made again before the tool gives up.

Fewer false alarms in code that already runs on bittensor 11: a name that the class itself has set, an import with a
second way out further up, and the chain's own runtime calls are left alone.

## 1.2.0

**Who decides what the miners are paid?** `subnet-auditor validators N` works out the last payout of a subnet from the
validators' scores, says whether one account decided it alone, what the others would have paid without it, whose power is
lent, what happens if it falls silent, and what somebody new would need. The launch board has the answer in one line, AI
coding tools ask with `check_validators`, and a public page shows it for every subnet, day by day (`docs/validators.md`). A
daily check compares the pay that the tool works out with what the chain wrote down (`tools/check_scores.py`).

**Who could take over a subnet?** A year after its registration the chain gives a subnet to whoever has locked enough of
its alpha for long enough, and the owner need not agree. `validators N` says who is how close, when it would happen, and
whether the owner has announced to move to another account; the page and its feed announce both. A daily check compares
that with the node's own answer (`tools/check_owners.py`).

**Subnets of the test network** can be looked up on the web page too.

**Kinder to the public nodes, and faster.** The node that keeps the past is asked only for what the live node no longer
knows. And after a refusal the tool goes back to its usual pace once the node answers again.

**Tried it?** A short form asks what was right and what was wrong (`.github/ISSUE_TEMPLATE/first-try.md`).

The board, the split of the rewards and the scores were checked again on runtime 603 of the main network.

## 1.1.1

`subnet-auditor update URL` could end with "Directory not empty" instead of its page: with git 2.54 or newer, git was
still tidying up in the folder that was being removed.

## 1.1.0

The first version on PyPI.

**What does this update change for me?** `subnet-auditor update path/to/subnet --days 7 --netuid N` puts what the authors
say, what the code does and what the chain showed side by side, and says where the authors do not name a change of
rewards or powers. As a gate in front of an updater its exit code lets harmless changes through and holds the others
(`docs/updates.md`). How often it was wrong in blind exams is in `demo-reports/update-exam.md`.

**Which subnets hold back their miners' rewards?** `subnet-auditor watch` shows all that do now, and what changed in the
last weeks. `subnet-auditor timeline N` shows every step of one subnet, with the exact block and the commits before it.
Both ways are read: by the weights, and by the owner's split of all rewards, which the chain has since October 2026.
Where an owner gives the miners less without burning it, that is told too. A daily check compares what the tool says is
burned and recycled with what the chain has booked (`tools/check_ledger.py`).

**The launch board** shows that split too, and says where it leaves the miners nothing, whatever the weights are.

**A public bulletin**, made anew every day, with a feed to subscribe to and a page for each subnet that changed.
Three subnets connected with the contest that this tool takes part in are left out, and the page says so.

**For AI coding tools**: three more questions, `explain_update`, `check_miner_rewards` and `show_subnet_timeline`.

**Kinder to the public node.** Questions go out together and slowly enough, and when it asks for a rest it gets one.

## 1.0.0

**Code and chain together.** `subnet-auditor --netuid 13` holds a subnet's code against its live settings and says GO, LOOK
FIRST or NO-GO: above all whether the chain will count the weights that its validator sends. Also on the web page, in the
GitHub Action (`netuid`) and for AI coding tools (`check_launch`). Held against the official local chain it was right in
16 of 16 cases (`demo-reports/launch-board.md`).

**Every subnet, in totals.** `demo-reports/census.md`: the scan and the migration on every public repository that a
subnet of the main network names on the chain, without names. `examples/census/census.py` repeats it.

**Would the checks notice?** `examples/planted-mistakes/run.py` plants small mistakes in the adapter, one at a time, and
runs the published checks on each (`demo-reports/planted-mistakes.md`). After the first 200
the chain proof asks many more questions, and a second 200, drawn anew, went through all of it again. The chain proof also
compares what servers log, and no longer fails by chance in two places.

**Two mistakes of the adapter, found by the new questions and fixed**

- `Keyfile.remove_password_from_env()` left the password in the environment of the process and said it had not been
  there. bittensor 11's own method does not find what bittensor 11 has saved; the adapter now takes it out itself.
- A wallet kept the first key it had read. bittensor 10 reads the file at each use until the key is unlocked or set, so a
  hotkey file that is replaced while a program runs is used at once; with the adapter it is so again.

**An early warning.** Every day the chain proof runs with the newest bittensor 11.3 on the newest builds of the chain.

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

**It knows a repository that moved already.** A run over every public subnet repository that the chain names
(`demo-reports/census.md`) showed where the scan was wrong. No longer findings, in code that asks for bittensor 11:

- names that the repository itself puts into the bittensor module, and members that its own classes have;
- an import that has a way out, `try` one release and `except ImportError` take the other;
- a pin on an earlier 11.x with nothing else left: a note, and the exit code is 0;
- a client in a file that takes only a helper from the package, once the files that make the client have the adapter.

The launch board follows a version key through settings, defaults, small functions and lists, and no longer ends with an error
on a document that says `python -m ...`.

**One requirement line in place of 11,010 lines.** `migrate apply --adapter --package` takes the adapter from an installed
package, at a fixed commit of this repository, and adds no file to yours.

**A page for AI coding tools** to copy into a repository: `docs/bittensor-11-for-ai-tools.md`.

**An error message is enough to ask.** `migrate lookup "AttributeError: 'Subtensor' object has no attribute ..."`, or a whole
traceback, says what the name is in both releases and what takes its place. Also on the web page and for AI coding tools.

**On the web page**, the list of places fits a phone.

## 0.8.0

The version of the first public snapshot. What it could do is in the README of that commit.
