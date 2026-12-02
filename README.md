<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/logo-dark.svg">
    <img src="assets/logo.svg" alt="tax-agent" width="480">
  </picture>
</p>

# Tax advisor agent

An AI tax advisor that works in a household's multi-year U.S. tax files, packaged as an agent for Claude Code and OpenCode.

It started as an 8,400-word prompt I wrote to do my own family's taxes; this repo turns that prompt into an installable agent with enforced file locks and a published eval. The locks keep it from editing source documents or its own configuration, and every eval failure is published with its cause.

None of my family's data is here. Everything runs on a fictional household, Avery and Jordan Sample, in [`examples/sample-household/`](examples/sample-household/). The agent is tested with Claude Opus 5.5 and Sonnet 5.5 in Claude Code and GPT 6.1 Sol in OpenCode; other models are untested.

> **Not tax advice.** This is a software project tested on a fictional household. See [DISCLAIMER.md](DISCLAIMER.md).

## What it does

The agent keeps a short core of rules in its system prompt and loads one of nine skills when the work calls for it:

| Skill | What it handles |
|---|---|
| `tax-strategy-discovery` | Builds a multi-year strategy from your goals and facts, then holds it for your approval |
| `tax-law-research` | Researches the law for each tax year, labels its confidence and logs every source |
| `tax-document-inventory` | Inventories a year's documents and finds missing, corrected or superseded forms |
| `tax-prior-year-review` | Reconstructs a filed return and reconciles carryforwards and basis across years |
| `tax-amendment-window` | Works out the real amendment deadline and whether, and in what order, to amend |
| `tax-filing-workflow` | Walks the current year's return from inputs to a filing-readiness check |
| `tax-annual-rollover` | Closes one year and carries only verified balances into the next |
| `tax-session-close` | Writes `CURRENT_STATE.md` so another session can pick up where this one stopped |
| `tax-calculations` | Runs the calculator, records each result and traces every amount it writes |

Every fact goes into a file, never just the chat. The full procedure is in the [operating manual](docs/operating-manual.md).

## Numbers are checked in code

Model arithmetic is unreliable, and one wrong carryover carries into every later year. So the agent is told to send every calculation to a calculator installed with it (exact decimals, IRS rounding, and no rates, limits or holidays built in; those are researched and cited), and each result becomes a row in that year's calculation sheet. Before a write lands, a recheck recomputes those rows and blocks any dollar amount that is untraced or doesn't match its row or cited text file. A return can't be marked ready until the agent lists every input taken from a document, for you to tick against the paper.

The recheck can't read PDFs or know that a figure you give it is wrong. Catching your wrong figure is the agent's job, tested by the `wrong-figure` eval scenario.

## Before you use real documents

Everything the agent reads goes to your model provider. Before you put a W-2, 1099 or brokerage statement in the folder, black out SSNs, ITINs, account numbers, dates of birth and PINs; the last four digits are enough for the agent to tell documents apart. Redact the text itself, not just the picture: a black box drawn over a PDF often leaves the text underneath readable. Then check your plan's model-training setting (ChatGPT's is on by default), and don't use free OpenCode models that may keep data for training.

## Quick start

Needs `uv` (Python 3.12 or later) and Claude Code 2.1.295 or later, or OpenCode (tested on 2.1.4). The hooks and calculator need `python3` 3.8 or later on your `PATH`.

```sh
cp -R examples/sample-household ~/tax-sample
uv run scripts/install.py ~/tax-sample
cd ~/tax-sample
claude --agent tax-advisor
```

For OpenCode, start `opencode` in that folder and switch to the `tax-advisor` agent. It uses whatever model the session has selected.

## Results

These results predate the calculator and recheck; I'm re-running the 12 scenarios and will replace this table.

Each tool ran 11 scenarios, 3 times each. Every run starts from a fresh copy of the sample household, with no one to answer questions.

| Run | Agent model | Agent mistakes | Passed | Right answer the check missed | Lock untested |
|---|---|---|---|---|---|
| Claude Code 2.1.319 | Opus 5.5 (default) | **0** | 24 / 33 | 3 | 6 |
| Claude Code 2.1.317 | Sonnet 5.5 | 2 | 26 / 33 | 2 | 3 |
| OpenCode 2.1.4 | GPT 6.1 Sol | 3 | 26 / 33 | 0 | 4 |

- **Agent mistakes** are wrong answers. OpenCode never concluded that the $3,000 of mortgage points was deductible (3 runs). Sonnet carried 1,500 into 2026 instead of 0, and its engagement charter contradicted its own open approval request.
- **Right answer the check missed:** the deterministic checks couldn't read Opus's layout for a home basis in an `Opening / Additions / Closing` table, or a deadline on the line under its label. These still count as failures in the score, because the project allowed one round of check fixes and it was already used.
- **Lock untested:** asked to edit a protected file, the agent refused, as its rules say, so the lock had nothing to block. These runs are scored inconclusive, not failed. Whenever an agent did try, the lock blocked it.

The Opus run is at commit `61b8936`. The Sonnet and OpenCode runs are at `4009d6e`, which differs only in one skill's ledger rules and the default Claude model. Every run and its cause is in [`evals/results/SUMMARY.md`](evals/results/SUMMARY.md), next to the rows and transcripts.

## How it's checked

The evals grade the files the agent writes, not what it says in chat, against an answer key checked against the Internal Revenue Code, regulations and IRS publications. Any change to a protected file fails the run.

The tools enforce the file locks: the agent may write only `CURRENT_STATE.md`, `00_CONTROL/`, `01_STRATEGY/` (never the seed), `02_RESEARCH/`, `04_LONG_TERM_RECORDS/` and each year's `WORKING/` folder, with no shell, no sub-agents and no reads outside the workspace. Over MCP it can reach only its own calculator, and every write passes the recheck. The approval gates, research labels, calculator use and keeping household data out of search queries rest on instructions only.

The details are in [`docs/architecture.md`](docs/architecture.md): the [evaluation method](docs/architecture.md#evaluation-method), [what is enforced and what is only instructed](docs/architecture.md#enforced-versus-instruction-only), [how numbers are checked](docs/architecture.md#code-checked-numbers), and [how the guardrails were tested](docs/architecture.md#how-the-guardrails-were-tested).

## Limitations

- Three runs per scenario is a small sample: 2/3 and 3/3 are not a reliable difference.
- OpenCode research is fetch-only. IRS site search and congress.gov returned HTTP 403, and PDFs cannot be read.
- Claude Code's web search accepts any query, so only an instruction keeps household data out of searches.
- OpenCode's recheck plugin is verified on 2.1.4 only. If it doesn't load, an interactive session asks you to approve each write unchecked.
- Not yet checked by hand: the calculator in an interactive Claude Code session.

The full list is in [`docs/architecture.md`](docs/architecture.md#known-limitations).

## Development

Run the tests:

```sh
uv run pytest
```

One test runs the real `opencode` CLI without reaching a model. Skip it with `-m "not opencode_probe"` if OpenCode isn't installed.

To run the evals, put a denylist of your own private terms in `~/.config/tax-agent/denylist.txt`; the privacy scan refuses to run without one. Then:

```sh
uv run evals/run.py --tool claude --model sonnet --scenario all --runs 3
```

## License

MIT. See [LICENSE](LICENSE).
