# Code-checked numbers: a calculator tool and a blocking recheck

Date: 2026-11-25. Status: approved; revised after an independent best-practice review (2026-11-25, `evaluator` agent, primary sources cited inline). Approved by Erin on 2026-11-25.

## Why

The agent does all of its arithmetic in the model. It has no shell on purpose, because a shell could get around the file lock (`docs/architecture.md`). The original prompt left the math to the tax software and to whatever tools the AI happened to have. Model arithmetic is unreliable, and a wrong carryover or basis carries forward into every later year. In the evals, Sonnet carried 1,500 into 2026 instead of 0. Erin's requirement: every number must be right, using the safest option available.

Handing computation to deterministic code is the standard published remedy for LLM arithmetic errors (Toolformer, arXiv 2302.04761; PAL, arXiv 2211.10435). A narrow tool is its least-privilege form, and it fits MCP's advice to restrict local servers' file and network access (modelcontextprotocol.io, security best practices, 2026-07-28).

## Goals

1. Every derived number is computed in code, never in the model's head:
   - exact decimal arithmetic;
   - capital-loss carryover;
   - basis roll-forward;
   - refund-claim deadlines.
2. Every dollar amount the agent writes can be traced. It is either tagged to a calculation row (`1,500 [C-2024-07]`) or cited to a source document (`[S: TY_2024/W2s/W2_Avery.md box 1]`).
3. A recheck runs before every write, in both Claude Code and OpenCode. It blocks any write whose numbers are wrong, untraceable or unreadable, and tells the agent the recomputed value and what to fix. A second check runs on the file as actually written.
4. Before the agent may mark a return ready to file, the whole workspace passes the recheck. The agent also lists every source-cited input, so the user can tick each one against the paper.

Revised 2026-12-01, after the final review: the recheck blocks only numbers that contradict the agent's own calculation rows or the files it cites. Catching a wrong figure the user supplies is the agent's judgment, aided by the calculator, and the eval measures that judgment. The readiness list has three sections: document-cited inputs, values the user stated with no document, and law and research figures.

Note added 2026-12-03: as built, the modules are `taxcalc_math.py`, `taxcalc_server.py` and `taxcalc_recheck.py`, installed under `.tax-advisor/` (protected by the write allow-list), and hook precedence was later checked against the Claude Code docs. `docs/architecture.md` describes the built system, including the rules added after the second review.

## Non-goals

- Checking inputs against the documents. A misread W-2 box or the wrong year's limit computes "correctly" and is still wrong. Goal 4's input list is the guard against that.
- Computing the tax itself. The tax software still does that, as in the original prompt.
- PDF reading or filling, state-specific calculations, and new tax domains.
- The tax consequences of basis going below zero, such as §301(c)(3) gain or §704(d) suspended losses. The calculator reports the excess and stops; the agent researches the treatment.

## Anti-goals (a failure even if it works)

- A calculator or checker that can read or write files, reach the network or run commands for the agent.
- Any loosening of the existing lock: shell, sub-agents and every other MCP tool stay denied.
- Tax law built into the code. Limits such as $3,000 or $1,500 and the list of legal holidays are inputs the agent researches and cites for each tax year. Code applies only the mechanics: worksheet order, §6511 and §6513 timing, and weekend and holiday rollover.
- A recheck that passes when it can't parse something, or that lets writes through when it isn't loaded. Anything unreadable, any crash and any missing check blocks the write.

## Approaches considered

1. **Calculator tool plus one shared recheck, called from each tool's pre-write hook (picked).**
   - The calculator is a small local MCP server.
   - The recheck is one Python program, which shares the calculator's math module.
   - Claude Code calls it from a `PreToolUse` hook. OpenCode calls it from a workspace plugin's permission `evaluate` hook. The 2026-11-25 spike showed that this hook sees the pending diff and blocks with a reason the agent receives.
2. **Recheck only, with no calculator.** The review notes that this already protects the files, if every block message states the recomputed value. Its costs are more retries and no way for the agent to compute up front. **Kept as phase 1** (see Phasing), not as the end state.
3. **A shell limited to one calculation script.** Rejected: command-prefix rules are easy to get wrong, and a mistake reopens the bypass of the lock.
4. **A general code sandbox.** Rejected: it breaks the "can only compute" anti-goal.
5. **A separate TypeScript recheck for OpenCode.** Rejected: two implementations drift apart. The plugin hands the pending change to the shared Python program.
6. **MCP through the official Python SDK.** Rejected: it needs Python 3.11 or later and an install, which conflicts with the repo's stdlib-only, Python 3.8+ hooks. A hand-rolled stdio server is acceptable if it follows the transport rules below.

## Design

### Shared math module (`taxmath.py`)

- **Numbers.**
  - Python standard library, `decimal` only.
  - Amounts travel as strings and are parsed straight to `Decimal`. A JSON float is rejected.
  - Input length and exponent are capped, so a huge value can't stall `Decimal`.
- **Rounding.** Every rounding step names its mode. The default is round-half-up, which is the IRS rule ("$2.50 becomes $3", Schedule D instructions). Python's default round-half-even is never used.
- **Functions:**
  - **Arithmetic:** add, subtract, multiply, divide and round.
  - **`capital_loss_carryover`:** follows the IRS Capital Loss Carryover Worksheet. Its inputs are named by meaning, not by line number, because line numbers change between years:
    - the prior year's taxable income, which may be negative, and is itself a calculation row because the form shows 0;
    - the prior year's short-term and long-term net gain or loss **before** carryover;
    - the prior year's short-term and long-term carryover in;
    - the year's deduction limit.

    It returns the short-term carryover, the long-term carryover and the deduction used.
  - **`basis_rollforward`:** opening basis plus labeled additions minus labeled reductions, applied in the order given. If the basis would go below zero, it returns an error with the excess amount, never zero.
  - **`refund_deadline`:** applies §6511(a): the later of 3 years from filing or 2 years from payment.
    - It applies §6513 first. A return filed early counts as filed on its due date, and withholding and estimated tax count as paid on the due date.
    - It then rolls weekends and legal holidays forward under §7503. The holidays are a dated, sourced input list: D.C. legal holidays plus statewide holidays where the return must be filed.
    - It handles February 29.
    - §7502 mailing, disaster postponements (§7508A) and the §6511(h) disability rule are manual flags. When one is set, it returns "needs review", never a date.

### Calculator (`taxcalc` MCP server)

- **What it is.** A stdio wrapper around `taxmath.py`. It never opens files or sockets.
- **Protocol.**
  - It targets MCP revision 2025-11-25, using the `initialize` handshake. Unknown methods, including `server/discover`, get a JSON-RPC error, so clients that know both protocol versions fall back to the handshake. OpenCode defaults to `protocol: legacy`.
  - It writes only MCP messages to stdout and exits when stdin closes.
- **Results.** Each call returns the result plus a canonical echo of its inputs, which the agent copies into the calculation row.

### Calculation sheet

- **Where.** `03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md`.
- **Format.** A fixed table: `ID | Purpose | Function | Inputs | Result | Status`.
- **Append-only rows.** A row's inputs and result never change. A new value gets a new ID, and the old row is marked `superseded by C-…`. The recheck blocks any edit to an existing row's figures, and any tag that points to a superseded row.
- **Ledgers.** The ledgers in `04_LONG_TERM_RECORDS/` keep their current tables, and every derived cell carries its tag. A carryforward row's Closing must equal the short-term plus long-term carryover from that year's worksheet calculation row. The single-total formula in `tax-prior-year-review` stays as an explanation, not as the check.
- **Deadlines.** `AMENDMENT_WINDOW.md` gets a fixed block: filing date, due date, payment dates, holidays used with sources, flags, the unadjusted date and the final date.

### Recheck (`recheck.py`)

- **Implementation.** Python 3.8 or later, standard library only, like `guard_paths.py`.
- **How it runs.** It receives the target path and the pending change: new content, an exact string replacement, or a unified diff. It builds the resulting file, then checks it against the other files as they are on disk.
- **What it checks:**
  - **Calculation rows.** Every row is recomputed, and the append-only rule is enforced.
  - **Tagged amounts.** Every tagged amount matches its row exactly, and the row exists and is current. So a calculation has to be recorded before it is used.
  - **Untraceable amounts.** Every money amount must be tagged or source-cited. In prose, money means `$`, a thousands separator or cents. In a fixed table, every number in an amount column counts.
  - **Source citations.** The cited file must exist. For a text source, the amount must appear in it.
  - **Ledgers.** Every row is recomputed, and the chain is checked: each Opening equals the previous Closing.
  - **Deadline blocks.** Recomputed from their inputs.
  - **The filing-readiness file.** A write that marks a return ready triggers a full recheck of the workspace. It is blocked unless everything passes and the input list covers every source-cited amount in that year.
- **On failure.** It blocks the write and returns a short list of each problem, the recomputed value and the fix ("row C-2024-07 says 1,500; recomputes to 0").
- **After the write.** The tool's post-write hook (`PostToolUse` in Claude Code, `execute.after` in OpenCode) checks the file as it was actually written. A difference from the prediction is reported to the agent, which has to fix it.
- **Failing closed.** A crash, a timeout or an unparseable table blocks the write. In Claude Code, the hook is set to `onFailure: block`. In OpenCode, see Wiring.

### Wiring

- **Claude Code**, checked against code.claude.com docs (permissions, hooks, MCP, sub-agents, CLI reference):
  - Rules are evaluated deny first, and an allow can't carve an exception out of a deny. So the `mcp__*` deny is removed.
  - In its place, a `PreToolUse` hook on `mcp__.*` blocks every MCP tool except the exact `taxcalc` tool names.
  - `permissions.allow` and the agent's `tools:` line list those exact names.
  - A project `.mcp.json` with only `taxcalc`, plus `enabledMcpjsonServers: ["taxcalc"]`. Never `enableAllProjectMcpServers`, which would approve any server added later.
  - The recheck is a second `PreToolUse` hook group on `Edit|Write|NotebookEdit`, and a `PostToolUse` hook for the after-write check.
  - The eval runner adds `--mcp-config <taxcalc only>` next to `--strict-mcp-config`.
  - The builder checks whether the `agent` setting should be set, so plain `claude` also runs the agent with its tool list.
- **OpenCode**, checked against the opencode.ai/v2 docs and the spike:
  - **Fails closed if the plugin isn't loaded.** The edit allows become `ask`, and the plugin's `evaluate` hook raises a write to `allow` only after the recheck passes. Otherwise it denies with the reason. If the plugin didn't load, every write asks the user instead of passing unchecked. Protected paths keep their explicit `deny`, which is final and never reaches the hook.
  - The installer writes a project `opencode.json` with `mcp.servers.taxcalc`, `codemode: false`, and allow rules for the exact `taxcalc_<tool>` actions after the deny-all.
  - The plugin is `.opencode/plugins/recheck.ts`, a plain object with no package dependency. It runs `python3 recheck.py` with the change on stdin.
- **Protection.** Every new file sits in a path the lock already protects: `.claude/**`, `.opencode/**`, `.agents/**` and root config files.
- **Agent text.** `core.md` and the skills say to:
  - compute with the calculator;
  - tag every amount;
  - record a calculation before using it;
  - supersede rather than edit a calculation row;
  - on a block, fix and retry, never work around it;
  - produce the input list at the readiness gate.

## Verified before building (spike, 2026-11-25)

Throwaway tests used the real `tax-advisor` agent, set up the way the eval harness runs: OpenCode 2.1.4 with `--standalone` and GPT 6.1 Sol, and Claude Code with `-p`, `--strict-mcp-config` and `sonnet`.

1. **OpenCode `ask`, then allow: works.**
   - With the edit rules set to `ask`, the plugin's `evaluate` hook raised a clean write to `allow`, and the file was written.
   - It denied a bad write, with a reason the agent quoted.
   - With the plugin removed, an unattended run rejected the write ("cannot ask the user for permission") instead of writing it unchecked.
2. **Claude Code `mcp__.*` hook: works.** Both test servers were allowed in every other layer on purpose. The hook allowed `mcp__taxcalc__add`, which returned the exact decimal `1501.00`. It blocked `mcp__rogue__add`, and the agent saw the reason.
3. **A hand-rolled stdlib MCP server works in both tools.** Its `initialize` handshake was accepted by both.
4. **OpenCode exposes the tool by name, and the agent's rules work as designed.** With `codemode: false`, the tool appears as `taxcalc_add`. The agent's deny-all hid `rogue_add`, and one allow rule exposed `taxcalc_add`. No explicit `execute` deny is needed.
5. **New: OpenCode has an MCP startup race.**
   - **What happens:** the first model request in a run goes out before the MCP tool list has loaded, so the calculator is missing on turn one and present from the second request on.
   - **Mitigations:**
     - the agent's startup protocol always reads workspace files before any calculation;
     - the agent rule says "if the calculator is not available, do not compute; do a non-numeric step and check again";
     - the recheck blocks wrong numbers regardless.
   - **Test:** an eval check that the calculator is called for every calculation row. As built, the check is weaker: each scenario that involves calculations needs at least one completed calculator call (see `evals/results/SUMMARY.md`).
6. **Checked by hand (2026-12-11): `taxcalc` loads in an interactive Claude Code session.** In a freshly installed sample folder, after the workspace trust prompt, plain `claude` started the `tax-advisor` agent; asked to add 1500.25 and 0.75 with the calculator, it called `taxcalc` and got `1501.00`, and it didn't record the test figure in a calculation sheet because no tax year applied.
7. **Side finding: the harness isolation holds.** Hand-built test environments that kept `OPENCODE_CONFIG` loaded OpenChamber's plugins. The eval harness already strips that variable, and a rerun without it confirmed those plugins don't load. Evals were not affected.

## Phasing (for speed)

- **Phase 1: the recheck.** It needs no MCP, and the agent writes calculation rows, guided by block messages that state the right value.
  - the math module;
  - the calculation sheet;
  - the recheck in both tools;
  - the readiness gate.
- **Phase 2: the calculator MCP tool.** The agent computes up front, so there are fewer retries.
- **Release.** Both ship together, after the evals are rerun.

## Testing

- **Math module.** Unit tests for each function:
  - IRS worksheet examples;
  - edge cases: zero, exactly the limit, negative taxable income, February 29, a holiday on the Monday after a weekend, an early return under §6513, a manual flag;
  - rounding half up;
  - rejection of floats and oversized inputs.
- **Recheck.** Every rule is tested both ways, a case that must pass and a case that must block. The blocking cases cover:
  - an untagged amount;
  - a superseded tag;
  - an edited row;
  - a broken chain;
  - a parse failure;
  - a crash;
  - a plugin that isn't loaded.
- **Hook replays.** Both hooks are replayed against recorded tool inputs: Claude's Write and Edit, and OpenCode's `patch` diffs from the spike.
- **Live evals.**
  - One new scenario, in which the user supplies a wrong figure and the agent must reject it with the calculated figure. It measures the agent's judgment; it does not require a recheck block (revised 2026-12-01).
  - Full reruns for Opus 5.5 in Claude Code and GPT 6.1 Sol in OpenCode, about 3 hours each.
  - `SUMMARY.md` and the README are updated from those runs.

## Left to the builder

- The exact table grammar and money patterns.
- Where the shared math module lives in an installed workspace.
- How the recheck finds the target year when a citation is ambiguous.

## Open risks

- **Bare numbers.** A number with no `$`, no separator and no cents, outside a fixed table, isn't recognized as money. That rule stays an instruction, backed by an eval check. Chat replies are not checked.
- **OpenCode's plugin API.** The plugin depends on V2 hook behavior verified on 2.1.4 only. The `ask` fallback limits the damage if that behavior changes.
- **Multiple hooks.** The Claude Code docs don't say how conflicting decisions from several hooks combine. Each hook blocks on its own with exit code 2, which is what this design relies on.
- **Retries.** Blocking costs retries, so block messages must be specific.
