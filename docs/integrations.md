# In your tools

The same checks, where you already work. Nothing here runs your code, and nothing but
`apply_migration` changes it.

| Where | What it does there |
|---|---|
| [AI coding tools](#ai-coding-tools) | looks names of bittensor up, checks the code that the tool writes, migrates a repository step by step, and explains an update |
| [GitHub Action](#github-action) | a report and annotations on every push, or a gate |
| [Code scanning](#code-scanning) | each finding stays on GitHub, at its line, until it is gone |
| [pre-commit](#pre-commit) | stops a commit that brings back a call that bittensor 11 does not have |
| [Other tools](#other-tools) | JSON, SARIF, or one line for each finding |

The action and the hooks are pinned to a full commit: a tag or a branch can move.

## AI coding tools

A model that learned bittensor 10 writes calls that bittensor 11 does not have.
`subnet-auditor-mcp` is a local server for the
[Model Context Protocol](https://modelcontextprotocol.io) that gives the coding tool the
facts instead: it reads the indexes of both official packages, offline.

Install the two commands once (`pipx install subnet-auditor` works too):

```bash
uv tool install subnet-auditor
```

Then name the server to your tool:

| Tool | How |
|---|---|
| Claude Code | `claude mcp add bittensor-11 -- subnet-auditor-mcp` |
| Codex | `codex mcp add bittensor-11 -- subnet-auditor-mcp` |
| Gemini CLI | `gemini mcp add bittensor-11 subnet-auditor-mcp` |
| Cursor | the block below, in `.cursor/mcp.json` of the project or `~/.cursor/mcp.json` |
| VS Code | "MCP: Add Server" in the command palette, then "Command (stdio)" and `subnet-auditor-mcp` |

```json
{
  "mcpServers": {
    "bittensor-11": { "command": "subnet-auditor-mcp" }
  }
}
```

The setup lines come from each tool's own documentation. What we ran is the protocol's official
Python client against the installed server, on every push and on three systems
([`tools/check_mcp.py`](../tools/check_mcp.py)): it takes the example subnet from the first scan to
a verified migration.

Then ask in your own words, for example "Move this subnet to bittensor 11 and keep the code as it
is", or "Is this call right for bittensor 11?".

| Tool of the server | What it answers |
|---|---|
| `lookup_bittensor_name` | what a name, or the name in an error message, is in 10.5.0 and in 11.3.16, its arguments, and what took its place |
| `check_bittensor_code` | what is wrong for bittensor 11 in a piece of code that was just written |
| `scan_migration` | everything in a repository that breaks, by rule, file and line |
| `plan_migration` | what the migration would change, and the patch of each file |
| `apply_migration` | makes that change; it needs a clean git work tree and does not commit |
| `verify_migration` | what still breaks, and what the migration itself added |
| `list_migration_tasks` | the work left for the API of 11, in order, with each target's signature |
| `audit_launch_readiness` | the 20 checks of the [launch audit](audit.md) |
| `check_launch` | GO, LOOK FIRST or NO-GO for a subnet number: [the code against the live chain](audit.md#code-and-chain-together) |
| `explain_update` | [what a new version changes](updates.md) for whoever runs the repository, and what its authors do not name |
| `check_miner_rewards` | which part of the miners' rewards a subnet burns or recycles, who gets what of all, and [since which block](updates.md#what-the-chain-says-of-every-subnet) |
| `check_validators` | whose scores decide what the miners are paid, [and what the others would pay](validators.md) |
| `show_subnet_rules` | every setting of a subnet in plain words, how the others have it, [and what was changed in which block](rules.md) |
| `explain_miner_pay` | why a miner gets more or less than before: [what all get, or whose scores](why.md), and who has to go before it when somebody takes a place |
| `check_before_joining` | what a place on a subnet costs a miner, [how many of the last ones earned it back](join.md), and what places get today |
| `show_newcomers` | how many miners took a place on a subnet, and [what became of them](newcomers.md) |
| `show_subnet_timeline` | months of that for one subnet, [beside the commits of its repository](updates.md#one-subnet-over-months) |

Those that look weeks back read a public node that answers only so much at a time. `check_before_joining`, the slowest,
takes a minute, or up to two when the node is busy. If your coding tool gives up sooner, raise its time limit for MCP tools.

`migrate rehearse`, which runs a repository's tests, is not among them: start it yourself.

No server wanted? [bittensor 11, for AI coding tools](bittensor-11-for-ai-tools.md) is a page of instructions to copy into
`AGENTS.md`, `CLAUDE.md` or the like.

The server runs on your computer and uses the network only to clone a GitHub URL that it is given and, for `check_launch`, `explain_update` with a subnet's number, `check_miner_rewards`, `check_validators`, `show_subnet_rules`, `explain_miner_pay`, `check_before_joining`, `show_newcomers` and `show_subnet_timeline`, to ask a public node of the chain.
Its answers quote lines of your code, and your coding tool passes them to its model.

## GitHub Action

```yaml
jobs:
  readiness:
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@v7
      - uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@1b827f5ffd02923a8af03e5ec842a5214d36ec02
        with:
          command: migrate-scan   # or audit, migrate-tasks, update
          fail: "false"           # report without failing the job
```

On a pull request, `update` tells the reviewer what the change does to whoever runs the subnet, and which change of
rewards its author did not mention:

```yaml
      - uses: actions/checkout@v7
        with:
          fetch-depth: 0          # both versions are needed
      - uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@1b827f5ffd02923a8af03e5ec842a5214d36ec02
        with:
          command: update
          from: ${{ github.event.pull_request.base.sha }}
          fail: "false"
```

| Input | Default | Meaning |
|---|---|---|
| `command` | `audit` | `audit` (the readiness gate), `migrate-scan`, `migrate-tasks` or [`update`](updates.md) |
| `path` | `.` | the directory to check, relative to the workspace |
| `threshold` | `80` | `audit` only: the score the gate needs, 0 to 100 |
| `netuid` | none | `audit` only: the subnet's number; the report is then [the board](audit.md#code-and-chain-together) that holds the code against its live settings |
| `network` | `finney` | with `netuid`: `finney`, `test`, or the address of a node |
| `from` | none | `update` only, and needed there: the version to compare with, a commit, tag or branch |
| `fail` | `true` | `false` reports without failing the step; a tool or input error (exit 3) fails it either way |
| `report` | a new folder in the runner's temp directory | where to write the Markdown report, relative to the workspace |
| `python-version` | `3.12` | the Python the action runs with, from `actions/setup-python`; your job's `python3` stays as it was. Empty uses the runner's `python3` (3.11+) |

| Output | What it is |
|---|---|
| `exit-code` | the command's exit code |
| `report` | the path of the Markdown report |
| `sarif` | `audit` and `migrate-scan`: the path of the findings for [code scanning](#code-scanning) |
| `json` | `migrate-tasks`: the path of `migration_tasks.json` |

- The report also goes to the job's step summary (cut at 1 MB). With `migrate-scan`, the first 10
  findings are annotated on their files (GitHub shows at most 10 warnings per step); a notice
  counts the rest.
- Inputs reach the action's script only as environment variables, never as shell text, and its
  code runs from the action's own folder, outside your checkout.
- It needs a Linux or macOS runner; only Linux runners are tested, by this repository's own CI and
  by a workflow in [another repository](../demo-reports/ci-crossrepo-check.md).

[`examples/github-action.yml`](../examples/github-action.yml) does the same without the action
([how it works](audit.md#a-copied-workflow)).

## Code scanning

GitHub can keep the findings under Security, show new ones on a pull request at their lines, and
close them when they are gone. It takes them as SARIF, which the action writes:

```yaml
jobs:
  bittensor-11:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      security-events: write   # to hand in the findings
    steps:
      - uses: actions/checkout@v7
      - id: scan
        uses: lotuslilili5-blip/subnet-launch-readiness-auditor-public@1b827f5ffd02923a8af03e5ec842a5214d36ec02
        with:
          command: migrate-scan
          fail: "false"
      - uses: github/codeql-action/upload-sarif@v4
        with:
          sarif_file: ${{ steps.scan.outputs.sarif }}
```

GitHub offers code scanning for public repositories, and for private ones with GitHub Code
Security. The files are valid by the official SARIF 2.1.0 schema.

## pre-commit

For [pre-commit](https://pre-commit.com), in `.pre-commit-config.yaml`:

```yaml
repos:
  - repo: https://github.com/lotuslilili5-blip/subnet-launch-readiness-auditor-public
    rev: 1b827f5ffd02923a8af03e5ec842a5214d36ec02
    hooks:
      - id: bittensor-11        # after the migration: no call that bittensor 11 does not have
      - id: launch-readiness    # the launch audit, at 80 of 100
        args: ["--threshold", "80"]
```

Both check the whole repository, not only the files of the commit. Before the migration
`bittensor-11` stops every commit that touches Python or a dependency file, so add it afterwards.

## Other tools

| Option | Commands | What it prints or writes |
|---|---|---|
| `--json` | all | everything, for programs |
| `--lines` | the audit, `migrate scan` | `file:line:column: RULE message`, as linters print it, which editors turn into links |
| `--sarif FILE` | the audit, `migrate scan` | SARIF 2.1.0 |

```bash
subnet-auditor migrate scan . --lines
subnet-auditor migrate scan . --sarif bittensor-11.sarif
subnet-auditor . --sarif readiness.sarif
```
