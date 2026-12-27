# The bittensor 11 migration, command by command

`subnet-auditor migrate COMMAND` moves a repository from bittensor 10 to bittensor
11.3. [One line](../README.md#try-it) installs it; in a clone of this repository
`python3 -m auditor` is the same command.

It is static: apart from `rehearse`, which is there to run the repository's own tests,
it never imports or runs the repository's code. The only commands that use the network
are `prove`, which asks a chain, `rehearse`, which installs packages, `ai`, which calls
the model you name, and any command that you give a GitHub URL, which is cloned to a
temporary folder and deleted afterwards.

| Command | What it does | Writes |
|---|---|---|
| [`scan`](#scan) | lists the code that bittensor 11.3 breaks, file by file | nothing |
| [`apply --adapter`](#apply---adapter-keep-the-code) | keeps the code: changes imports and requirements, adds the adapter | with `--write` |
| [`apply`](#apply-the-automatic-rewrites), [`apply --scaffold`](#apply---scaffold-the-synapse-protocol) | moves to the API of 11: rewrites what is safe, generates the signed network layer | with `--write` |
| [`tasks`](#tasks) | lists the work that is left, for a person or an AI coding tool | with `--out FILE` |
| [`ai`](#ai-optional) | sends the tasks to a model of your choice and keeps what `verify` accepts | with `--write` |
| [`verify`](#verify) | checks the migrated code against the code before | nothing |
| [`prove`](#prove) | asks a chain the same questions with both SDKs and compares the answers | a cache of the two SDKs |
| [`rehearse`](#rehearse) | **runs your tests** on both versions, on copies, and compares them | with `--keep DIR` |
| [`lookup`](#lookup) | says what a name, or the name in an error message, is in 10 and in 11 | nothing |

Exit codes: `0` nothing to migrate or nothing left, `1` work found or left
(`prove`: a difference, or something that was not compared; `rehearse`: a test that passes no more, or nothing shown;
`lookup`: a name that neither release has), `2` `verify` only: the
migration added a finding or broke something, `3` a tool or input error. A `0`
covers the files that were analysed; files that cannot be read are listed in the
report. Every command prints Markdown (`lookup`: text), or JSON with `--json`; all but
`tasks` and `lookup` also write it to a file with `--output FILE`. AI coding tools can use the
commands through a [local server](integrations.md#ai-coding-tools).

The examples below use a copy of the code from before the migration:

```bash
cp -r path/to/subnet /tmp/before
```

## Two ways

| | Keep the code | Move to the API of 11 |
|---|---|---|
| Command | `migrate apply --adapter` | `migrate apply --scaffold`, then `migrate tasks` |
| Changes in your files | import lines, patched paths in tests, requirements | logging calls by the tool; chain, network and command line by a person or an AI coding tool |
| Added files | the adapter | request and response models, a server that checks every signature, a signing client |
| Unmigrated miners and validators | work with the migrated ones | do not: bittensor 11 signs requests in another format |
| What is left of bittensor 10 | the adapter | nothing |

The two combine: with the adapter in place, a repository can move to bittensor 11's own API file by
file. The [example subnet](../examples/v10-subnet-demo/README.md) goes both ways, step by step.

### What is left, and what it costs

On [nine public repositories](../demo-reports/real-subnets.md) the adapter leaves 60 of 2,293 places. 32 of the 60 are in one repository; another had nothing to
move. In the official template 17 are left, all of names that bittensor 10.5.0 had already
dropped. With the adapter, 241 lines in 185 files changed: imports, requirements and, in
tests, the paths that they patch. It also adds one or two files that you now carry, about 12,800 lines
together, most of them bittensor 10.5.0's own code. When this tool ships a fix for them, the same command
puts the new version in place. On the other way, 1,705 of the 1,707 rewrites are `bt.logging`
calls moved to Python's `logging`, and the signed network layer is generated.

## scan

```bash
subnet-auditor migrate scan path/to/subnet
subnet-auditor migrate scan path/to/subnet --json --output migrate.json
subnet-auditor migrate scan path/to/subnet --lines                # file:line:column, as linters print it
subnet-auditor migrate scan path/to/subnet --sarif findings.sarif # for GitHub's code scanning
subnet-auditor migrate scan https://github.com/<owner>/<repo>
```

[In your tools](integrations.md) shows the last two formats at work.

`scan` parses Python files with the standard library's `ast` and reads bittensor
pins in requirements files, `pyproject.toml`, `setup.py`, `setup.cfg` and lock
files, and the versions that Dockerfiles, shell scripts, GitHub workflows, compose files, conda
environments and constraints files install. Each finding names the file and line, and the 11.3 replacement where there
is one. It is checked against two committed indexes of the SDK's public API
(module and class names, signatures, and 11.3's own hints for removed names),
made from the PyPI wheels:

- bittensor 10.5.0, SHA-256 `0003daae373f821436be256061690f6ded1dd5f0c32539c71c0916dea61c8dbb`,
  MIT (© The Opentensor Foundation, Yuma Rao)
- bittensor 11.3.16, SHA-256 `ffe1c4a16a50b1b1621228801eb555c729af4428146b4803b9b85197e8ab43ac`,
  Apache-2.0

| Tier | Meaning | Examples |
|---|---|---|
| A | automatic rewrite | `bt.logging.info(msg)` → `logger.info(msg)`; `subtensor.get_current_block()` → `subtensor.block`; a pin that excludes 11 |
| B | task with an exact target in 11.3 | Subtensor and Metagraph members that 11.3 lacks or changed; moved names; `AsyncSubtensor`; calls 11.3 would reject; the `bittensor_wallet` package |
| C | structural: scaffold and tasks | the axon, dendrite and Synapse stack; bittensor's argparse config; `MockSubtensor` |
| U | uncertain: dynamic access | `getattr(bt, name)`; `from bittensor import *` |

**Also check.** Some code runs on 11.3 and does something else. `scan` and
`verify` list it apart from the findings, and it never changes the exit code:

- `SetWeights` without a `version_key`: bittensor 10.5.0 sent `10005000`, 11.3 sends 0. A
  subnet that sets `WeightsVersionKey` refuses weights with a lower key. Where weights are
  committed first, the commit still succeeds: they are dropped when they are revealed.
- `UnstakeAll` and `UnstakeAllAlpha`: they empty every subnet, with no price limit, where
  bittensor 10's `unstake_all` emptied one.
- The owner of a hotkey that nobody owns: 11.3 gives the all-zero account where 10
  gave `None`.
- An import of a package that only installing bittensor 10 brought along (`numpy`,
  `requests`, `aiohttp` and others), and that no dependency file declares.
- With the adapter: a requirement that leaves out every version it was tried with, such as
  `numpy==1.26.4`. bittensor 10.5.0 asks for `numpy>=2.0.1,<3.0.0`.
- With the adapter: a name that a test replaces in the installed package
  (`patch("bittensor.X")`), which the adapter does not see.

**Where the mappings come from.** The sources of 10.5.0 and 11.3.16, checked against
the official migration guide (`docs/migration.mdx` in RaoFoundation/subtensor at
commit `a6f6ac7f`, 2026-12-21). Where the two disagree, findings follow the source.
Four rows of the guide change what a program does if followed as written:

- `subnet_exists(netuid)`: the guide's `subnets.subnet(netuid)` returns an object for a
  subnet that does not exist too; only its `state` is `None` then. The scan points at the
  `NetworksAdded` storage item that bittensor 10 read.
- `unstake_all(wallet, netuid, hotkey_ss58)`: bittensor 10 emptied one subnet with a price
  limit; the guide's `bt.UnstakeAll` empties every subnet with none. The scan points
  at `bt.RemoveStake(..., amount_alpha="all")`.
- `max_weight_limit(netuid)`: bittensor 10 gave a fraction, 11 gives the raw number from 0 to 65535.
- `get_children(hotkey, netuid)`: bittensor 10 gave each share as a fraction in a tuple of
  success, children and error; 11 gives the list alone, with the raw 64-bit number.

**Two more differences for a move by hand**, which the scan does not see. What
`bittensor.timelock.encrypt` returns is an envelope: the chain's own form of a commitment is its
`encrypted` bytes with its `reveal_round` beside them. And bittensor 11 rounds weights in another
way: of 3,000 random lists, 544 differ by one unit of 65,535 somewhere. The adapter keeps bittensor 10's
form of both.

A finding that says "The migration guide maps it to" repeats the guide's target, which
exists in 11.3.16, without comparing its arguments or result with bittensor 10's.

**Limits.**

- A clean scan means that no usage of bittensor 10 was found in the code. It does not
  mean that the subnet runs.
- Objects are followed within one file, through assignments, annotations and what the file's own
  functions return. A finding on an object
  known only by its variable name (`subtensor`, `metagraph`), or by a method that only bittensor 10's
  client has (`st.get_current_block()`), is marked `"confidence": "name"` in JSON and "matched by name"
  in Markdown, also in a file that is handed its client and does not import bittensor itself. Where a
  class of the repository defines a method of that name, the call is taken for that class's and left out;
  so are such calls in tests.
- Packages installed from git are named under "Also check": their code is not read. While there is one,
  a requirement on bittensor-wallet or bittensor-cli is no finding, because that package may need it.
- Files that the running Python cannot parse, files over 1 MB and notebooks that mention bittensor
  are listed under "Files not analysed". A vendored copy of the SDK (a `bittensor/` package inside the
  repository) is skipped and listed.
- Lock files (`uv.lock`, `poetry.lock`, `pdm.lock`, `Pipfile.lock`, `pylock.toml`) that
  lock bittensor outside `>=11.3.16,<11.4` are findings (`B-DEP-LOCK`) with the command
  that makes them again: an install from an old lock keeps the old version, whatever the
  pin says. So are commands and images that install an older version (`B-DEP-INSTALL`). They are
  changed by hand, and hold nothing else back.

## apply --adapter: keep the code

```bash
subnet-auditor migrate apply path/to/subnet --adapter            # dry run: prints the diff
subnet-auditor migrate apply path/to/subnet --adapter --write    # needs a clean git work tree
```

The adapter is `bittensor_v10.py` (11,029 lines) and, for code that uses Axon, Dendrite or
Synapse, `bittensor_v10_net.py` (1,812 lines). It carries bittensor 10.5.0's names,
arguments and results over to bittensor 11.3: `Subtensor` and `AsyncSubtensor`,
`Metagraph`, `Wallet` and `Keypair`, `Balance`, `Config`, `logging`, the weight helpers,
the exceptions, and the messaging between miners and validators. Paths work too:
`from bittensor.utils.balance import Balance` becomes an import of the same name from
the adapter. With bittensor 10 installed, every name in it is the installed SDK's own.

**What changes in your files.** Import lines. In a test, also the paths at which it replaces a
name of bittensor or of `bittensor_wallet`: `patch("bittensor.logging.info")` becomes
`patch("template.bittensor_v10.logging.info")`, where all code that the test loads takes the
adapter. Nothing else. Each changed file is compiled and scanned again; it stays as it was, with
the reason in the report, unless nothing but that differs, every name is bound where it was
before, every import finds the adapter and no finding was added. The requirements get the new pin and the packages that
your code, or the adapter for your code, imports and that installing bittensor 10
brought along (`numpy`, `aiohttp`, `fastapi`, `uvicorn` and others, each with bittensor
10's own version range).

**Where the adapter goes.** A wrong guess about Python's search path would stop a
program that runs today, so every place needs evidence: what a file imports itself, what
its importers can import, how a text of the repository starts it. The report says for each
file which evidence it was. Files that nothing settles are left alone and listed; a
repository with several separate programs gets one copy for each. In one program all copies are
one module, as `bittensor` is one: an object from one is an instance of the other's, and what a
test replaces in one is replaced in all. While a test has something else in the place of `bittensor` in
`sys.modules`, the adapter gives out the names of that, as `import bittensor` would.

**Code that is written for 11 already.** A file that uses what only bittensor 11 has stays as it
is. If other lines in it are for 10, they stay in the list of findings, each with what to write
for 11. Every file of a program that was moved to 11 before stays as well: with bittensor 10's
client from the adapter, one file would hand the others a client that they do not know. The files
that import each other are judged together, by what most of them use; where that decides nothing,
by the files with the same requirements, and then by those requirements. The report names the
file, or the requirement, that decided. One thing is left to you: where a program for bittensor 10
hands its client to a file written for 11, hand over `client.v11`.

**The pin last, or not at all.** The pin moves to `bittensor>=11.3.16,<11.4` once nothing else
is left. With `--keep-pins` no dependency file changes: the adapter runs on bittensor 10
as well, so the code can be deployed first and the version changed later.

**One line in place of a copy.** `--package` adds no file. The code imports `bittensor_v10` as an installed package,
and one requirement line installs it, from the public repository of this tool at a fixed commit, over https:

```bash
subnet-auditor migrate apply path/to/subnet --adapter --package --write
```

```text
bittensor-v10-adapter @ https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public/archive/COMMIT.zip#subdirectory=auditor/migrate/adapter
```

They are the same two files; `python3 tools/check_package.py` installs the line and compares them. The package asks for
bittensor 11.3, so unlike a copy it does not run on bittensor 10, and `--keep-pins` does not go with it. While places are
left for you, the line is held back with the pin, and the report names it: the code finds no adapter until you add both.
Where hatchling builds the project, it takes such a line only with `allow-direct-references = true`; without that the
report leaves the line to you. PyPI takes no project with such a line, so keep the copy for a package that you publish there.
`scan` and `verify` say so when the line names another commit than the one this version was tested with.

**Writing.** `--write` works only in a git work tree with nothing uncommitted under the
target, on files that git tracks, and refuses new files that git would ignore; `--force`
writes anyway. If a file changed since the plan was made, nothing is written. The new files come
first, so your own files are changed only once the adapter is in place. A repository whose own git settings
name a program that `git status` would start (`filter.*`, other than Git LFS) is refused too: a clone never
brings such settings, an unpacked archive can.

### Working with the adapter

- `verify` checks that its files are unchanged (by SHA-256) and that every import finds them.
  Do not edit them; `apply --adapter --write` puts a changed or missing one back.
- An image or a package that lists its files one by one has to list these too. `COPY miner.py ./` without
  the adapter is a finding (`B-DEP-IMAGE`); a list in `setup.py` or `pyproject.toml` is not checked.
- `subtensor.v11` is bittensor 11's own client on the same endpoint, for calls that
  the adapter leaves out. With `AsyncSubtensor` it is `async with subtensor.v11 as client:`.
- To leave bittensor 10 for good, change a file to `import bittensor` and bittensor 11's
  calls when it suits you; `scan` then checks that file against 11.3. The adapter can go when no
  file imports it.

### What the adapter leaves out

These raise an error that names bittensor 11's call, where it has one, and `scan` keeps
listing them:

- staking, subnet creation, child keys, delegate take, crowdloans, proxies, coldkey swaps, root
  claims, liquidity, stake locks, and the reads that belong to them;
- the reads of the MEV shield, and `mev_protection=True`: a call with it is refused before
  anything is sent. bittensor 11 has it as `shielded=True` for the calls that move funds.

In it are setting, committing and revealing weights, `serve_axon`, commitments, and the payments
that published subnets make: `transfer`, `register`, `burned_register`, `register_limit` and
`root_register`, signed with the coldkey as in bittensor 10. `MockSubtensor`, bittensor 10's
chain in memory, is in it too: the official subnet template loads it on every start. Calls that a subnet builds itself
(`compose_call`, `sign_and_send_extrinsic`, `get_extrinsic_fee`, `subtensor.substrate`) go
through `async-substrate-interface`, the package that bittensor 10 uses for them.

### What is different with the adapter

Found by comparing it with bittensor 10.5.0, on a local chain, on the main network and
without a chain. Everything else that was compared is the same; what was compared is in
[`chain-proof.json`](../demo-reports/chain-proof.json) and in every report of `prove`.

- **Errors.** Some have other words, with the same class. A lost connection is always one class,
  which is both a `ConnectionError` and a `SubstrateRequestException`. An address that is
  none raises `ValueError`, not `netaddr`'s `AddrFormatError`. A refusal by the node lacks the
  `jsonrpc` and `id` fields in its text.
- **Values from raw reads.** `query_subtensor`, `query_map` and `query_constant` give values that
  compare as bittensor 10's do and have its `.value`, but their class has another name, `.data` is
  not there, and the length of a byte value can be another one. `query_map` reads the whole map at
  once, and its result has no `max_results` or `last_key`.
- **Parameters.** Numbers as text (`"2"` for a netuid) are refused.
- **`response.extrinsic`** of a call that the adapter sends itself is bittensor 11's
  `SignedExtrinsic` (`extrinsic_hash`, `nonce`, `data`). It is there exactly when a signed call was
  handed to the chain, also when the connection was lost before an answer came, where
  bittensor 10 leaves it empty: a payment in that state may have been made.
- **Three decoded values.** The `call_hash` of a call inside another call is that call's own
  hash (bittensor 10 hashes everything that follows it as well). An identity whose text starts
  with "0x" without being hexadecimal is readable (bittensor 10 fails on it).
  `Ethereum.BlockHash` cannot be read by its key.
- **`get_ema_tao_inflow`** returns `None` where the chain has no value; bittensor 10.5.0's
  blocking client fails there.
- **New wallets** always have sr25519 keys: `coldkey_crypto_type` and `hotkey_crypto_type` are refused. `Wallet.debug_string`
  is not there.
- **`Tensor`** works without torch, and the metagraph is made of numpy arrays only.

### How the adapter is made

`tools/adapter/build.py` puts it together from the official bittensor 10.5.0 wheel: the SDK's own
definitions without their docstrings, the edits listed in `tools/adapter/edits.py`, the client's
methods turned into one form for both clients (`tools/adapter/recipes.py`), and the parts that talk to
bittensor 11 (`tools/adapter/templates/`). To check that the files in this repository are exactly
that:

```bash
python3 -m pip download bittensor==10.5.0 --no-deps -d wheel
python3 tools/adapter/build.py wheel/bittensor-10.5.0-py3-none-any.whl --check
```

`--check` compares syntax trees, so comments and line breaks do not count. CI runs it on every
change of the adapter.

It is MIT licensed, as bittensor 10.5.0 is, and carries that licence.

## apply: the automatic rewrites

```bash
subnet-auditor migrate apply path/to/subnet             # dry run: prints the diff
subnet-auditor migrate apply path/to/subnet --write     # needs a clean git work tree
```

Without `--adapter`, `apply` rewrites tier A and nothing else: `bt.logging` calls to a module
logger (`logger = logging.getLogger(__name__)`, with `import logging` added after the file's
leading imports; `success()` and `trace()` become `info()` and `debug()`), the `bt.logging` import
that is then unused, `get_current_block()` to `.block` on a blocking `Subtensor` that the file
itself shows (a constructor call or a type annotation), and, once nothing else is left, the
bittensor pin with the packages that the code needs beside it. Lines that look like keys or seed
phrases are shown as `<redacted>`; `--diff FILE` writes the exact patch.

Each file's rewrite is proven before it is kept: the new text must compile, and a scan of it must show
exactly the old findings minus the rewritten ones. Otherwise the file is left as it is and the report
says why, as it does for each finding that it does not rewrite, for example: a client known only by its
variable name, a name the file already uses for something else (`logger`, `logging`), a star import, a
file that is not UTF-8, a hashed or generated requirements file, a pin in `setup.py`, `setup.cfg` or a
Poetry table, and the pin while other work remains. Run your formatter afterwards: the import goes after
the last leading import, not in sorted order.

The rewritten calls log through the standard library, which neither bittensor 10 nor 11 configures. INFO and
DEBUG messages show once the program configures logging where the miner and validator start, e.g.
`logging.basicConfig(level=logging.INFO)`. When `apply` finds no such setup reachable from the
entrypoints, it reports `B-LOG-SETUP`.

## apply --scaffold: the Synapse protocol

bittensor 11.3 has no axon, dendrite or `Synapse`: a miner serves its own HTTP endpoint, and every
request carries a signature (`bittensor.http_auth`). `--scaffold` generates that replacement for every
Synapse that the repository attaches to an axon (every concrete one when it attaches none), as three new
files beside the module that defines it:

- `<stem>_v11.py`: a pydantic `<Name>Request` (the fields the validator fills) and `<Name>Response` (the
  fields the miner fills) per Synapse. The side comes from the code: the miner's forward function assigns
  the field, `deserialize` reads it, the validator passes it to the constructor, or it is required or
  frozen. The imports and module-level definitions that the fields need are copied; a field whose type
  cannot be copied is typed `typing.Any`.
- `<stem>_v11_server.py`: a FastAPI router. Each route reads the raw body, verifies its signature with
  `bittensor.http_auth.verify`, checks the caller (registered on the subnet and, by default, holding a
  validator permit), and only then parses the body and calls your handler. That is bittensor 10's order (the
  blacklist ran before the body was read) with the signature check first. Also `create_app`, and
  `publish_endpoint`, which publishes the miner's address with the `ServeAxon` intent.
- `<stem>_v11_client.py`: one `query_<name>` function per Synapse. It signs the exact bytes it posts, bound
  to the receiving miner's hotkey, and returns a response or `None` per miner.

**Signature schemes.** 11.3 refuses a request until the server says which signature scheme it trusts for that
sender (`bittensor.http_auth.configure_verifier`, or `expected_crypto_type` on each call). The generated
server names sr25519, the scheme bittensor makes hotkeys with, for every registered caller, and
`create_app(sender_crypto_types={hotkey: bittensor.CRYPTO_ED25519})` names another one for a caller that needs it.

What cannot be generated becomes a task, with the file and line it comes from: each forward function to port into the
router's `Handlers` and each blacklist into `check_caller`; priority functions (11.3 has no priority queue); each
dendrite call to replace with `query_<name>`; `deserialize` and the other Synapse methods; fields whose side the code
does not show; base classes that are not Synapses, and inner classes; streaming Synapses, Synapses that no axon
serves, and attach arguments that could not be resolved. Two protocol modules whose files would land on the same paths
get no scaffold, and a task each.

A file is offered only if it compiles, scans clean against the 11.3.16 index and passes the integrity check of
[`verify`](#verify). `--write` creates the files along with the rewrites, under the same rule for the work tree, and never
over an existing file. None of the generated code is run: whether it serves your requests is for your own tests to show.

A migrated miner with this server answers bittensor 11's signed requests, not those of a bittensor 10 dendrite, so
miners and validators have to change together. With [the adapter](#apply---adapter-keep-the-code) they do not.

## tasks

```bash
subnet-auditor migrate tasks path/to/subnet --baseline /tmp/before
subnet-auditor migrate tasks path/to/subnet --baseline /tmp/before --out MIGRATION_TASKS.md
```

`tasks` turns everything that is left (the findings that `apply` does not settle, and anything `verify` would fail)
into a checklist ordered by phase: the generated models, the server, the client, chain calls, command-line
configuration, logging, retiring the bittensor 10 protocol, and dependencies last. Each task names the file and line, the
code there, what to do, and the target in 11.3 with its signature from the index. The list opens with rules for every
task (keep every feature, swallow no errors, leave no bittensor 10 call, use only names that 11.3 has, keep the generated
routes as generated) and with its acceptance test: `verify --baseline` exits 0 and `tasks` lists nothing. `--out FILE` writes
the Markdown and a `migration_tasks.json` beside it (schema `slra-migrate-tasks/1`) for tools.

Made before `apply`, the list starts with the exact `apply` command to run first and marks each change it makes as
Automatic. A tier-A change that `apply` leaves as it is is marked By hand, with the reason.

## ai (optional)

```bash
export ANTHROPIC_API_KEY=...   # read from the environment, never from the command line
subnet-auditor migrate ai path/to/subnet --baseline /tmp/before \
    --api anthropic --model <model> --task T9          # dry run: prints the diff
subnet-auditor migrate ai path/to/subnet --baseline /tmp/before \
    --api anthropic --model <model> --phase chain --write

export OPENAI_API_KEY=...      # any OpenAI-compatible chat completions endpoint
subnet-auditor migrate ai path/to/subnet --baseline /tmp/before --api openai --model <model>
subnet-auditor migrate ai path/to/subnet --baseline /tmp/before --api openai \
    --base-url "$LOCAL_BASE_URL" --model <local model>   # a local server: plain http, no key
```

`LOCAL_BASE_URL` stands for a local OpenAI-compatible server's address with `/v1` at the end: by default Ollama listens
on port 11434 and vLLM on port 8000.

For those who would rather not drive an AI coding tool through the `tasks` list by hand. Everything else works without it
and without a key. It takes one task at a time. The model receives the task, the one file it names, and up to three
generated scaffold files to read, and answers with exact text edits to that file. The edits are made in a copy of the
repository and kept only if each edit matches the file exactly once; no whole statement (in a file that is not Python, no
line) is removed with nothing in its place, outside the retire phase; no function or class disappears; the file still uses
the task's 11.3 name as often as before; `verify --baseline` finds nothing new; the task is gone from its line and the file
has fewer tasks of its kind; and no task was added. Otherwise the file goes back as it was and the model gets its answer back
with the reasons, up to `--max-tries` answers (default 3). A refusal, or an answer with no edit, ends the task. These checks
catch the plain ways of deleting or stubbing out code; they do not prove a change right. An error swallowed by
`try`/`except`, a changed argument value or part of a line taken out passes them: review the diff and run the project's
tests before you commit.

**What is sent, and to whom.** The endpoint that `--api` and `--base-url` name (by default `https://api.anthropic.com` or
`https://api.openai.com/v1`) receives, for each attempted task, the task's text (which can name the target path as you typed
it), the file it names and the generated scaffold files given to read. A file with key-shaped text is not sent and its task is
reported as skipped: a private key, a quoted 12- or 24-word phrase near a word such as mnemonic or hotkey, a run of 64 or more
hex digits, a provider token (`sk-`, `ghp_`, `github_pat_`, `pypi-`, `hf_`, `AKIA`, `xox`, `glpat-`, `AIza`), a password in a
URL, or a value of 12 or more characters given to a name ending in api_key, secret, password, auth_token or the like. Not
detected: a seed phrase with no such word nearby, a key in another format under an ordinary name, or a secret built at run
time. A file that is not UTF-8, mixes line breaks, or is over 200,000 characters is skipped too, and so are the tasks that
`migrate apply` makes: run it once the other tasks are done. The key is read from `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` (or
the variable `--api-key-env` names), sent only to that endpoint, and never printed or written to a report. A redirect is
refused, not followed. Plain `http://` is accepted only for a server on this machine, which gets a key only when
`--api-key-env` names one.

**Cost.** One call per answer; a request that times out or is answered with 429 or a 5xx error is sent again up to twice, so
one answer can cost up to three requests. `--max-calls` (default 40) caps the answers in a run and `--max-tokens` each answer.
Choose the work with `--task T9` or `--phase chain` (both repeat); with neither, every phase but `check`, which is left to a
person. A list that still starts with an `apply` step is refused: run `apply --write --scaffold` first.

**Dry run and `--write`.** Without `--write` nothing is written: the report shows the diff, and `--diff FILE` writes the exact
patch. With `--write` the changed files are written at the end of the run, only into a git work tree with nothing uncommitted
(checked before the first call; `--force` skips the check). A selected task in a file git does not track is skipped before any
call. If a file changed while the run went on, nothing is written: the report and the diff are still printed, and the exit code
is 3. The report lists each task's outcome, each call (HTTP status, stop reason, bytes sent and received, seconds, the
request's SHA-256), the diff and what is left; `--json` gives the same without file content or diff (schema
`slra-migrate-ai/1`), though a task's note can quote its line of code. It exits 0 when no task is left, 1 when tasks are left,
and 3 on an input error, when the endpoint stops the run or when nothing could be written.

**Tested against local fake servers only.** The tests run an Anthropic-style and an OpenAI-compatible server on the loopback
interface that answer with scripted replies. No call to a live provider was made in this repository, so how well a given model does
these tasks is not measured here: `verify` is the check, whatever wrote the change.

## verify

```bash
subnet-auditor migrate verify path/to/subnet --baseline /tmp/before
```

`verify` scans the tree again and compiles its Python files with the running Python (`compile`, never run). With `--baseline`, a
local copy of the code before the migration, it also reports:

- findings that the migration added: those that the code before did not have in the same file, neither with the same message nor on the same
  line of code, e.g. an invented call such as `subtensor.subnets.metagraf(1)`; code written for 11.3 is checked too, one level into the
  client's namespaces, signatures included;
- files that the migration changed or added and that no longer compile, or compiled before;
- imports of a module that the migration deleted, such as the retired protocol module (an import guarded by
  `except ImportError`, or under `TYPE_CHECKING`, is not counted);
- when files that logged through `bt.logging` no longer do, whether standard logging is configured where the program starts.

A folder without a Python file does not pass: there is nothing to check.

**The adapter.** Its files must be unchanged, and every import of it must find one; otherwise the verdict is not a pass, and `tasks` says
what to do.

**The generated network layer.** Every file that `--scaffold` generated (it starts with a `# slra-scaffold/` marker) is checked again, with or
without a baseline, whatever its size. `verify` fails (exit 2) when an edit, by hand or by an AI tool, breaks a security step.

The server file is pinned to what the generator writes. `create_router`, its routes and `create_app` must be the generated code, compared as syntax
trees: comments, docstrings and line breaks may change, the code may not. Any other statement, decorator, parameter, argument, exception handler,
middleware, dependency, router class or mount is reported at its line. The file's top level holds imports, the `Handlers` stubs and functions
without decorators, and the names the routes use must be their imports or definitions. The bodies of `check_caller` (your authorization rules),
`publish_endpoint` and your own helper functions are yours to change.

Every scaffold file, the models included, is read as Python reads it (a BOM is fine, a coding declaration other than UTF-8 is not) and may not reach
around the routes: no `import *`, no `setattr`, `globals()`, `vars()`, `exec`, `__dict__`, `sys.modules` or `importlib`, and no assignment to another
module's or object's attributes. On the client side, a send of other bytes than were signed fails: `json=` instead of `content=`, headers not from
`sign`, or no receiver.

Deleting the marker line does not skip the check: a file named `*_v11_server.py` or `*_v11_client.py` is checked anyway, and a marked file is checked by
what it holds, whatever kind its marker claims. With `--baseline`, verify also knows which scaffold files `--scaffold` generates for the baseline: each
is checked even when renamed or stripped of its marker. One that is gone is listed as missing, so the verification cannot pass; a server that lost a
route the baseline serves fails. Anywhere in the repository (tests aside), a file that assigns to `bittensor.http_auth` fails, and with a baseline so does a
new `bittensor` package or `bittensor.py` module, which would be imported instead of the installed SDK.

The check is a tripwire for edits that hollow the generated code, not a sandbox. It covers authentication (the signature is verified first; the client
signs what it sends), not authorization: what `check_caller` allows is up to you. Code outside the scaffold files that wraps or intercepts the app (a
middleware in your own module, a second server) is beyond it, and so is code written to hide from a reader. The generated route reads the whole body before
it can verify it: limit request sizes in front of the server (a reverse proxy's body limit).

Without a baseline, every file that mentions bittensor must compile, and logging is not checked. References that resolve into bittensor's native extension
(`bittensor_core`, e.g. `bittensor.sp_core.Keypair`) are listed as not checked: the index cannot see their members. A pass means that the code matches bittensor
11.3.16's API as written, not that the subnet runs on it.

## prove

```bash
subnet-auditor migrate prove path/to/subnet --netuid N                   # the main network
subnet-auditor migrate prove --netuid N --network ws://<your node>:9944  # another chain
subnet-auditor migrate prove --no-chain                                  # what needs no chain
```

`prove` asks one chain, at one block, the same questions with bittensor 10.5.0 and with the adapter on 11.3, and compares every answer: what
the adapter reads through the clients that your code uses, every field of the metagraph, amounts, keys, wallets, logging and the messages between miners and
validators. It reads only. It opens no wallet and needs none, runs no code of the repository, and both sides see an empty home folder and none of your
settings.

With a repository, the report also lists the names of bittensor 10 that its code uses, and for each whether it was compared and with what result. What was
not compared is never called the same: a name without a question is listed with the reason, and a question that a node could not answer is
"not available".

- Each SDK runs in an environment of its own. By default `prove` makes both in `~/.cache/slra` (`--cache DIR`), from PyPI, and checks the wheel's SHA-256 for
  10.5.0 and 11.3.16. `--v10-python` and `--v11-python` name interpreters that you already have, for example with a newer release of 11.3.
- `--network` takes `finney` (default), `test`, `archive`, `local` or a `ws://` or `wss://` address; `--block N` another block than a recent one. Public nodes
  drop the state of blocks after a few minutes; an archive node keeps it.
- `--client both` asks through `Subtensor` and `AsyncSubtensor`, `--all` adds the slow questions, and `--answers DIR` keeps every answer of both sides.
- Exit `0`: the same answers, apart from [known differences](#what-is-different-with-the-adapter), which the report lists. `1`: a difference, or something
  that was not compared. `3`: a tool or input error.

[`examples/chain-proof`](../examples/chain-proof/README.md) goes further on a chain of its own: writes, whole requests between miners and validators, and a subnet
with old and new neurons.

## rehearse

```bash
subnet-auditor migrate rehearse path/to/subnet                    # the code before the migration
subnet-auditor migrate rehearse path/to/subnet --baseline /tmp/before     # it is migrated already
subnet-auditor migrate rehearse path/to/subnet -- tests/unit -k "not gpu" # what follows -- is for pytest
```

`rehearse` is the only command that runs the code of a repository: its tests, and whatever installing it runs. Use it on your
own; it takes no URL. It makes two copies, migrates the second one with `apply --adapter`, gives each an environment of its own,
runs pytest in both and compares the two runs test by test.

- **Before you trust it with a repository:** it is no sandbox. The copies have a new git history of one commit instead of yours, no `.env` file and no virtual environment. The tests see an empty
  home folder, so no wallet, and none of your environment variables but the ones that you name with `--env NAME`. They can use the network. pip runs with your
  own settings.
- **What is installed:** the `requirements*.txt` files at the top (with `dev` and `test`), the project itself if it is a package, with its test extras, pytest, and
  bittensor 10 or 11.3. `--install "-r a.txt -e .[test]"` says it otherwise, `--python` names the Python for both environments. `--v10-python` and
  `--v11-python` name interpreters that have everything already.
- **What counts:** a test that passed before and does not pass after. It runs a second time, alone, and is listed apart if it passes then. A test that failed before
  too says nothing about the migration and is listed as such. If the tests never load bittensor, the result is "nothing shown", not a pass.
  If a run hangs or breaks off, the report names the test in which it did.
- `--keep DIR` keeps the copies and the environments, to look into a failure. `--timeout` ends a run that hangs.
- Exit `0`: every test that passed before passes after. `1`: one does not, a run did not finish, or nothing was shown. `3`: a tool or input error.

[`examples/rehearsal`](../examples/rehearsal/README.md) is a whole run on the example subnet.

## lookup

```bash
subnet-auditor migrate lookup bt.Axon
subnet-auditor migrate lookup "subtensor.get_current_block()" "from bittensor.utils import ss58_to_vec_u8"
```

For each name, written as code writes it, `lookup` says whether 10.5.0 and 11.3.16 have it, with its arguments, what took the
place of one that is gone, and whether the adapter has it. It reads the two indexes that `scan` uses, so it works offline. For a name
that neither release has, it offers similar ones.

An error message will do as well, or a whole traceback: `lookup` finds the name that it is about.

```bash
subnet-auditor migrate lookup "AttributeError: 'Subtensor' object has no attribute 'get_current_block'"
python validator.py 2>&1 | tail -n 40 > error.txt; subnet-auditor migrate lookup "$(cat error.txt)"
```

## How it was tested

- **Nine public subnet repositories** at pinned commits, both ways: [`demo-reports/real-subnets.md`](../demo-reports/real-subnets.md), made by
  `python3 examples/real-subnets/measure.py WORKDIR`. None of their code was run.
- **An example subnet** end to end: [`examples/v10-subnet-demo`](../examples/v10-subnet-demo/README.md), with nine runtime checks of the
  `--scaffold` result under bittensor 11.3.
- **The adapter** against bittensor 10.5.0: [`demo-reports/chain-proof.md`](../demo-reports/chain-proof.md), on every change and every week in
  [CI](../.github/workflows/chain-proof.yml).
- **The official subnet template**, migrated and started, miner and validator, on a local chain: [`demo-reports/template-trial.md`](../demo-reports/template-trial.md).
- **The generated server and client** under bittensor 11.3.16 and 11.3.17, with two protocols, FastAPI, httpx and test wallets over the loopback interface: all 15
  cases behaved as expected. A valid request was answered; unsigned, altered, replayed, wrongly addressed, unregistered and permit-less requests were refused.
  Publishing the address on a chain was not exercised.
