# Code-Checked Numbers Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Every derived number the tax agent writes is computed by a small calculator tool and rechecked in code before each write, in both Claude Code and OpenCode. A write with a wrong or untraceable number is blocked.

**Architecture:**
- **One stdlib Python math module.** `taxcalc_math.py` is served to the agent by a stdio MCP server, `taxcalc_server.py`, and reused by `taxcalc_recheck.py`.
- **One shared recheck, two adapters.** `taxcalc_recheck.py` builds each file as it will look after the pending write, then checks calculation rows, tags, citations, ledgers and the readiness gate. Claude Code calls it from `PreToolUse` and `PostToolUse` hooks. OpenCode calls it from a workspace plugin's permission `evaluate` hook, after the edit rules change from `allow` to `ask`.

**Tech Stack:**
- Python 3.8+ standard library only (`decimal`, `json`, `re`, `datetime`), for everything installed into a workspace.
- The repo's existing `uv` and `pytest` setup.
- One TypeScript plugin with no package imports beyond `node:` built-ins.

**Spec:** `docs/superpowers/specs/2026-11-25-code-checked-numbers-design.md`. Read it in full first, including "Verified before building".

## Global Constraints

### Code rules

- **No new dependencies.** Nothing is added to `pyproject.toml` or `uv.lock`. The plugin imports only `node:` modules.
- **Installed code is stdlib only.** Everything installed into a workspace runs on Python 3.8 or later with the standard library only. That covers `agent/tools/*.py` and `agent/claude/hooks/*.py`, and is guarded the way `guard_paths.py` is.
- **The math module and server stay pure.** `taxcalc_math.py` and `taxcalc_server.py` never open files or sockets and never start processes. Their allowed imports are `decimal`, `json`, `re`, `datetime`, `sys` and `typing`, and a test enforces that.
- **No tax law in the code.**
  - No limit amounts: no literal `3000` or `1500`.
  - No holiday dates.
  - Limits, holidays and due dates are always inputs.
- **Amounts:**
  - Amounts are JSON strings, never JSON numbers; a float is rejected.
  - Accepted format: an optional `-`, at most 15 integer digits with optional well-formed thousands separators, and at most 6 decimal places. Every amount string is 32 characters or less.
  - Arithmetic uses `Decimal` only.
- **Rounding:** rounding modes are `half_up` (`ROUND_HALF_UP`) and `down` (`ROUND_DOWN`). `divide` and `round` must name one. Half-even is never used.
- **Fail closed:** any exception, a timeout of 20 s, unparseable input or a missing verdict blocks the write.

### Formats the recheck reads

- **Calculation tag:** `[C-YYYY-NN]` or `[C-YYYY-NN:output_name]`, placed right after the value it traces. `YYYY` is the tax year and `NN` has two or more digits.
- **Source citation:** `[S: <workspace-relative path> <optional locator>]`.
  - A URL source (`[S: https://…]`) is allowed only in `00_CONTROL/SOURCE_LEDGER.md` and under `02_RESEARCH/`.
- **User-stated tag:** `[U: YYYY-MM-DD]`, allowed only in `00_CONTROL/FACT_REGISTER.md`.
- **Calculation sheet:**
  - Path: `03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md`.
  - Header, exactly: `| ID | Purpose | Function | Inputs | Result | Sources | Status |`.
  - Inputs and Result are compact JSON objects.
  - Status is `current` or `superseded by C-YYYY-NN`.
- **Readiness trigger:** the exact line `Filing readiness: READY` in `03_TAX_YEARS/TY_YYYY/WORKING/FILING_CHECKLIST.md`, with a section `## Inputs to verify`.

### Tool names and wiring

- **Calculator tool names:** `arithmetic`, `capital_loss_carryover`, `basis_rollforward` and `refund_deadline`. In Claude Code they are `mcp__taxcalc__<name>`; in OpenCode, `taxcalc_<name>`.
- **MCP:** protocol `2025-11-25`, using the `initialize` handshake. Unknown methods get JSON-RPC error `-32601`. Stdout carries MCP messages only, and the server exits when stdin closes.
- **Claude Code:**
  - Drop the `mcp__*` deny.
  - The `mcp__.*` gate hook allows only the four exact names.
  - `enabledMcpjsonServers: ["taxcalc"]`, and never `enableAllProjectMcpServers`.
- **OpenCode:**
  - The six edit allows become `ask`.
  - The plugin acts only when `event.agent === "tax-advisor"`.
  - `codemode: false`, plus an exact `taxcalc_<name>` allow for each tool.
- **Installed layout:**
  - `.tax-advisor/{taxcalc_math,taxcalc_server,taxcalc_recheck}.py`
  - `.claude/hooks/{recheck_hook,mcp_gate}.py`
  - `.mcp.json`, with the absolute path to `taxcalc_server.py` rendered by the installer
  - `opencode.json`
  - `.opencode/plugins/recheck.ts`
- **Hook markers:** stderr and denial messages start with `[tax-advisor-recheck]` or `[tax-advisor-mcp-gate]`.

### Text, git and safety rules

- **`agent/core.md` stays under 2,000 words** (`test_core_under_2000_words`). It is at 1,995 now: add at most one short rule and trim the same amount. The detail goes in a new skill, `tax-calculations`.
- **Repo rules:**
  - Never commit without Erin's explicit yes to the exact command, message and files.
  - Run `uv run --frozen scripts/privacy_check.py --staged` before every commit.
  - Work happens on branch `code-checked-numbers` in its own worktree, started from `origin/main` (8bc8094). Nothing is pushed until Task 14; then only this branch goes to `main`, as a fast-forward. Never push `build/tax-advisor-agent`.
  - Never stage, edit or revert files outside the task's list. Another session works in the main checkout; this worktree is separate.

## Review Focus

1. **Amounts in unexpected forms.** These must be parsed or blocked, never passed silently:
   - `(1,500)`, which is negative;
   - a Unicode minus `−1,000`, which Sonnet wrote in a real run;
   - `$1.5k`;
   - a bare `1500` in a ledger amount column.

   Tests are in Tasks 1 and 5.
2. **An Edit whose `old_string` is missing or not unique** without `replace_all`. Block it with a clear message, and never predict a wrong file. Test in Task 7.
3. **One OpenCode patch touching both `CALCULATIONS.md` and a memo.** The memo's new tag must resolve against the new row in the same patch. Test in Task 7.
4. **Markup around values:**
   - `**1,500** [C-2024-01]`;
   - `$ 1,500 [C-2024-01]`;
   - CRLF line endings;
   - table cells with padding.

   Tags must still attach to their values. Test in Task 5.
5. **Ordinary prose must never be blocked.** A fresh workspace with no calculation sheet, and a file with no money amounts, pass. Covered:
   - years `2024` and dates `2026-10-13`;
   - `Form 8606`, `§1211(b)`, `line 15`;
   - `37%`, `IRS Pub. 550`.

   Test in Task 5.

---

## File structure

| File | Responsibility |
|---|---|
| `agent/tools/taxcalc_math.py` (new) | Amount parsing, the four calculator functions, `FUNCTIONS` registry, `CalcError` |
| `agent/tools/taxcalc_server.py` (new) | Stdio MCP server exposing `FUNCTIONS` |
| `agent/tools/taxcalc_recheck.py` (new) | Change application, scanning, rules, `recheck()`, CLI |
| `agent/claude/hooks/recheck_hook.py` (new) | Claude Pre/Post adapter for the recheck |
| `agent/claude/hooks/mcp_gate.py` (new) | Claude gate: only the four calculator tools |
| `agent/claude/mcp.json` (new) | `.mcp.json` template (`{SERVER}` placeholder) |
| `agent/claude/settings.json`, `agent/claude/frontmatter.yaml` | Permissions, hooks, tools |
| `agent/opencode/plugins/recheck.ts` (new) | `evaluate` and `execute.after` hooks |
| `agent/opencode/opencode.json` (new) | Project MCP config |
| `agent/opencode/frontmatter.yaml.tmpl` | `ask` edits, calculator allows |
| `agent/skills/tax-calculations/SKILL.md` + `templates/CALCULATIONS.md` (new) | How to compute, tag, cite and supersede |
| `agent/core.md`, `agent/skills/*/SKILL.md`, `agent/skills/tax-amendment-window/templates/AMENDMENT_WINDOW.md` | Rule text |
| `scripts/install.py` | Copies and renders the new files |
| `evals/harness/runners/claude.py`, `evals/harness/checks.py`, `evals/scenarios/*` | Harness |
| `pyproject.toml` (`[tool.pytest.ini_options] pythonpath`) | Add `agent/tools` |
| `docs/architecture.md`, `README.md`, `evals/results/SUMMARY.md` | Docs |
| `tests/test_taxcalc_math.py`, `tests/test_taxcalc_server.py`, `tests/test_recheck.py`, `tests/test_recheck_hooks.py` (new); `tests/test_agent_core.py`, `tests/test_opencode_policy.py`, `tests/test_install.py`, `tests/test_architecture_map.py`, `tests/test_skills.py`, `tests/test_runners.py`, `tests/test_scenarios.py` | Tests |

---

### Task 1: Amount parsing and arithmetic

**Files:**
- Create: `agent/tools/taxcalc_math.py`
- Create: `tests/test_taxcalc_math.py`
- Modify: `pyproject.toml` (pythonpath)

**Interfaces:**
- Produces:
  - `class CalcError(ValueError)`.
  - `parse_amount(value: object) -> Decimal`. It accepts only `str`.
    - Thousands separators must be well formed (`1,500`, not `15,00`).
    - A leading `-`, a Unicode minus `−` and parentheses `(1,500)` all mean negative.
    - It rejects `bool`, `int` and `float`, and any string over 32 characters.
  - `format_amount(d: Decimal) -> str`: a plain string with no exponent, keeping its scale.
  - `arithmetic(op: str, operands: list[str], places: int | None = None, rounding: str | None = None) -> dict[str, str]`. It returns `{"result": str}`.
    - `op` is one of `add`, `subtract` (first minus the rest), `multiply`, `divide` (exactly 2 operands) or `round` (exactly 1).
    - `divide` and `round` require `places` and `rounding`.

- [ ] **Step 1: Write the failing tests** in `tests/test_taxcalc_math.py`:
  - `test_parse_amount_forms`: `"1,500"` → `Decimal("1500")`; `"-1,000"`, `"−1,000"` and `"(1,000)"` → `Decimal("-1000")`; `"0.75"` → `Decimal("0.75")`.
  - `test_parse_amount_rejects`, each raising `CalcError`: `1500` (int), `1500.0` (float), `True`, `"15,00"`, `"1.5k"`, `"$1,500"`, `"1e5"`, `"1"*16`, `"0.1234567"`, `""`, and any string over 32 characters.
  - `test_arithmetic_exact`: `arithmetic("add", ["1500.25", "0.75"])` → `{"result": "1501.00"}`. `arithmetic("subtract", ["2000", "500", "1500"])` → `"0"`.
  - `test_round_half_up`: `arithmetic("round", ["2.50"], places=0, rounding="half_up")` → `"3"` and `["-2.50"]` → `"-3"`. With `rounding="down"`, `["2.99"]` → `"2"`.
  - `test_divide_requires_rounding`: without `places` or `rounding` → `CalcError`; divide by `"0"` → `CalcError`.
  - `test_module_is_pure`: parse `taxcalc_math.py` with `ast`. Its imports must be a subset of `{"decimal", "json", "re", "datetime", "sys", "typing", "__future__"}`. The names `open`, `socket`, `subprocess` and `os` must not appear.
  - `test_no_hardcoded_limits`: the source contains neither the token `3000` nor `1500`.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_taxcalc_math.py`. Expected: FAIL (module not found).
- [ ] **Step 3:** Implement the functions above, and add `"agent/tools"` to `pythonpath` in `pyproject.toml`.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Run `uv run --frozen pytest -q`. Expected: all pass. Then propose the commit to Erin: `git add pyproject.toml agent/tools/taxcalc_math.py tests/test_taxcalc_math.py && uv run --frozen scripts/privacy_check.py --staged && git commit -m "feat: add exact decimal arithmetic for the calculator"`.

### Task 2: Capital-loss carryover (IRS Capital Loss Carryover Worksheet)

**Files:**
- Modify: `agent/tools/taxcalc_math.py`
- Test: `tests/test_taxcalc_math.py`

**Interfaces:**
- Produces: `capital_loss_carryover(taxable_income: str, st_net_before_carryover: str, lt_net_before_carryover: str, st_carryover_in: str, lt_carryover_in: str, limit: str) -> dict[str, str]`. It returns the keys `deduction_used`, `st_carryover_out`, `lt_carryover_out` and `total_carryover_out`.
- The algorithm, with each worksheet line in a comment:
  - Schedule D line 7 = `st_net_before_carryover − st_carryover_in`.
  - Line 15 = `lt_net_before_carryover − lt_carryover_in`.
  - Line 16 = line 7 + line 15.
  - `deduction_used` (line 21) = `min(limit, −line16)` if line 16 < 0, else 0.
  - Worksheet line 1 is `taxable_income`, which may be negative. Line 2 = `deduction_used`. Line 3 = max(0, line 1 + line 2). Line 4 = min(line 2, line 3).
  - Line 5 = −(line 7) if line 7 < 0, else 0. Line 6 = max(0, line 15). Line 8 = max(0, line 5 − (line 4 + line 6)), which is the short-term carryover out.
  - Line 9 = −(line 15) if line 15 < 0, else 0. Line 10 = max(0, line 7). Line 11 = max(0, line 4 − line 5). Line 13 = max(0, line 9 − (line 10 + line 11)), which is the long-term carryover out.
  - The carryovers in and `limit` must be ≥ 0; otherwise raise `CalcError`.

- [ ] **Step 1: Write the failing tests**, each asserting the full result dict. Arguments are in signature order, `(taxable_income, st_net, lt_net, st_in, lt_in, limit)`:
  - `test_clc_gain_absorbs_carryover`: `("150000", "0", "500", "0", "2000", "3000")` → deduction `1500`; ST, LT and total out all `0`. This is the sample-household 2025 case, which Sonnet got wrong.
  - `test_clc_plain_lt_loss`: `("100000", "0", "-10000", "0", "0", "3000")` → deduction `3000`, LT out `7000`, total `7000`.
  - `test_clc_negative_taxable_income`: `("-2000", "0", "-10000", "0", "0", "3000")` → deduction `3000`, LT out `9000`.
  - `test_clc_st_loss_lt_gain`: `("50000", "-4000", "1000", "0", "0", "3000")` → deduction `3000`, every carryover out `0`.
  - `test_clc_both_losses`: `("80000", "-6000", "-2000", "0", "0", "3000")` → deduction `3000`, ST out `3000`, LT out `2000`, total `5000`.
  - `test_clc_separate_return_limit`: `("80000", "0", "-5000", "0", "0", "1500")` → deduction `1500`, LT out `3500`.
  - `test_clc_rejects_negative_carryover_in`: a negative `lt_carryover_in` raises `CalcError`.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_taxcalc_math.py -k clc`. Expected: FAIL.
- [ ] **Step 3:** Implement it as specified.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: add the capital-loss carryover worksheet`.

### Task 3: Basis roll-forward and refund deadline

**Files:**
- Modify: `agent/tools/taxcalc_math.py`
- Test: `tests/test_taxcalc_math.py`

**Interfaces:**
- Produces:
  - **`basis_rollforward(opening: str, additions: list[dict], reductions: list[dict]) -> dict[str, str]`.**
    - Each item is `{"label": str, "amount": str}` with an amount ≥ 0.
    - It applies the additions first, then the reductions in the order given.
    - It returns `{"closing": str}`.
    - If any step would take the basis below 0, it raises `CalcError` with the message `"basis below zero by <excess> at reduction '<label>'"`.
  - **`refund_deadline(filing_date: str, due_date: str, payments: list[dict], holidays: list[dict], flags: list[str]) -> dict[str, str]`.**
    - Dates are ISO `YYYY-MM-DD`.
    - Each payment is `{"date": str, "kind": "withholding" | "estimated" | "other"}`.
    - Each holiday is `{"date": str, "name": str}`.
    - Flags are a subset of `{"timely_mailing", "disaster_postponement", "disability"}`.
    - It returns `deemed_filing_date`, `three_year_date`, `latest_deemed_payment`, `two_year_date`, `unadjusted_deadline`, `final_deadline` and `status`, where `status` is `"computed"` or `"needs_review"`.
  - **`FUNCTIONS: dict[str, Callable]`**, mapping the four names to the functions, plus `INPUT_SOURCE_KEYS: dict[str, list[str]]`. For each function, the latter lists the input paths that need a source:
    - `operands[*]`;
    - the six carryover inputs;
    - `opening`, `additions[*].amount` and `reductions[*].amount`;
    - `filing_date`, `due_date`, `payments[*].date` and `holidays[*].date`.
- **Deadline rules:**
  - Deemed filing = max(filing, due) (§6513(a)).
  - Each deemed payment = max(payment date, due) (§6513(a) and (b)).
  - Three-year date = the anniversary of deemed filing + 3 years; two-year date = the latest deemed payment + 2 years.
  - Unadjusted deadline = the later of the two.
  - Then step forward while the day is a Saturday, a Sunday or in `holidays` (§7503).
  - Any flag, or an anniversary that lands on 29 February, gives `status` `needs_review` and an empty `final_deadline`.

- [ ] **Step 1: Write the failing tests:**
  - `test_basis_rollforward`: opening `"400000"`, additions `[{"label": "closing costs", "amount": "1700"}]`, no reductions → `{"closing": "401700"}`.
  - `test_basis_below_zero`: opening `"1000"`, one reduction of `"1500"` → `CalcError` whose message contains `"500"`.
  - `test_deadline_sample_household`: filing `"2023-10-12"`, due `"2023-04-15"`, payments `[{"date": "2023-01-15", "kind": "withholding"}]`, holidays `[{"date": "2026-10-12", "name": "Columbus Day"}]`. Expected: `unadjusted_deadline` `"2026-10-12"`, `final_deadline` `"2026-10-13"`, `two_year_date` `"2025-04-15"`.
  - `test_deadline_early_return_6513a`: filing `"2023-02-01"`, due `"2023-04-15"`, no holidays → deemed filing `"2023-04-15"`; the deadline is `"2026-04-15"`.
  - `due_date` is the statutory last day, the 15th day of the fourth month, without extension and NOT moved by §7503 (§6513(a),(b)(1); Rev. Rul. 2003-41). A `due_date` whose day isn't 15 raises `CalcError`. (Corrected 2026-11-28: the first version of this plan used the §7503-shifted 2023-04-18.)
  - `test_deadline_two_year_rule_wins`: a payment dated `"2025-06-02"` with an earlier filing → the two-year date `"2027-06-02"` is the unadjusted deadline.
  - `test_deadline_holiday_after_weekend`: the unadjusted day falls on a Saturday, and the Monday is a listed holiday → the deadline is the Tuesday.
  - `test_deadline_flags_need_review`: `flags=["timely_mailing"]` → status `"needs_review"` and `final_deadline` `""`.
  - `test_deadline_feb29_needs_review`: deemed filing `"2024-02-29"` → `"needs_review"`.
  - `test_no_holiday_dates_in_source`: no `YYYY-MM-DD` literal appears in `taxcalc_math.py`.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_taxcalc_math.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement them.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: add basis roll-forward and refund-claim deadline`.

### Task 4: The `taxcalc` MCP server

**Files:**
- Create: `agent/tools/taxcalc_server.py`
- Create: `tests/test_taxcalc_server.py`

**Interfaces:**
- Consumes: `FUNCTIONS` and `CalcError` from Task 1–3.
- Produces: a stdio server run as `python3 taxcalc_server.py`. It handles these methods:
  - **`initialize`:** echoes the client's `protocolVersion` if it is `2025-11-25` or older, otherwise `2025-11-25`. It returns `capabilities: {"tools": {}}` and `serverInfo: {"name": "taxcalc"}`.
  - **`ping`.**
  - **`tools/list`:** the four tools, each with a JSON-Schema `inputSchema` in which every amount and date is `"type": "string"`, plus `additionalProperties: false`.
  - **`tools/call`:** on success it returns one text item with two lines, `Inputs: <compact JSON>` and `Result: <compact JSON>`. Compact means `json.dumps(obj, separators=(",", ":"), sort_keys=True)`. On a `CalcError` it returns `isError: true` with the message.
  - **Unknown methods with an id:** error `-32601`.
  - **Notifications:** ignored.
  - **Parsing:** each line is parsed with `json.loads(line, parse_float=_reject_float)`, so any JSON number with a fraction is an error.

- [ ] **Step 1: Write the failing tests.** Each starts the server with `subprocess` and the current `sys.executable`, exchanges newline-delimited JSON, and closes stdin:
  - `test_server_handshake_and_list`: `initialize` with protocol `2025-11-25`, then `tools/list`. Expected: those exact four tool names.
  - `test_server_call_add`: `arithmetic` with `{"op": "add", "operands": ["1500.25", "0.75"]}`. Expected: text containing `Result: {"result":"1501.00"}`.
  - `test_server_rejects_json_float`: an operand of `1500.25` sent as a number gives an error or `isError`, never a result.
  - `test_server_unknown_method`: `server/discover` gets error code `-32601`.
  - `test_server_exits_on_eof`: after stdin closes, the process exits within 5 s with code 0.
  - `test_server_is_pure`: the same import check as Task 1, with `subprocess` and `os` forbidden.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_taxcalc_server.py`. Expected: FAIL.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: add the taxcalc stdio MCP server`.

### Task 5: Recheck scanning and the calculation-sheet parser

**Files:**
- Create: `agent/tools/taxcalc_recheck.py`
- Create: `tests/test_recheck.py`

**Interfaces:**
- Consumes: `parse_amount` (Task 1).
- Produces:
  - `@dataclass Trace(kind: Literal["calc", "source", "user"], ref: str, output: str | None)`.
  - `@dataclass Value(raw: str, amount: Decimal | None, date: str | None, line: int, trace: Trace | None, in_table_amount_column: bool)`.
  - **`scan_values(text: str) -> list[Value]`:**
    - It finds money amounts in three forms: with `$`, with a thousands separator, or with exactly two decimals not followed by `%`.
    - In a table whose header is in `AMOUNT_HEADERS`, every number cell counts. That set is `{"Opening", "Current-year result", "Deduction used", "Closing", "Amount", "Basis", "Additions", "Reductions"}`.
    - Any value with a tag right after it counts too, including ISO dates.
    - It attaches the trace that directly follows the value: optional `**`, spaces, then `[C-…]`, `[S: …]` or `[U: …]`.
    - It ignores text inside traces, and inside the `Inputs` and `Result` cells of a calculation sheet.
  - `@dataclass CalcRow(id: str, purpose: str, function: str, inputs: dict, result: dict, sources: dict[str, Trace], status: str, line: int)`.
  - **`parse_calc_sheet(text: str) -> list[CalcRow]`.** It raises `RecheckError(ValueError)` if:
    - the header isn't exact;
    - a row has the wrong number of cells;
    - the JSON can't be parsed;
    - a `Sources` entry isn't `key: <trace>` separated by `; `.

- [ ] **Step 1: Write the failing tests:**
  - `test_scan_finds_money_forms`: `"$1,500"`, `"1,500"`, `"12.50"`, `"(1,500) [C-2024-01]"` and `"−1,000 [C-2024-02]"` are found, with the right Decimal values.
  - `test_scan_ignores_ordinary_prose`: Review Focus 5. The text `"In 2024, Form 8606 line 15 under §1211(b) at 37% per IRS Pub. 550, due 2026-10-13."` yields no values.
  - `test_scan_attaches_traces_through_markup`: Review Focus 4. In `"**1,500** [C-2024-01:total_carryover_out]"`, `"$ 1,500 [S: TY_2024/1099s/B.md p.2]"`, CRLF text and padded table cells, each value carries its trace.
  - `test_scan_table_amount_column_bare_number`: Review Focus 1. A ledger row `| 2024 | 1500 | … |` under the carryforward header yields `Value(amount=1500, trace=None, in_table_amount_column=True)`.
  - `test_scan_rejects_unparseable_money`: `"$1.5k"` raises `RecheckError` with the line number.
  - `test_parse_calc_sheet_roundtrip`: a two-row sheet parses to the expected `CalcRow`s.
  - `test_parse_calc_sheet_errors`: a wrong header, a pipe inside the JSON, or a malformed `Sources` entry each raise `RecheckError`.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_recheck.py`. Expected: FAIL.
- [ ] **Step 3:** Implement them.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: scan amounts, traces and calculation sheets`.

### Task 6: The recheck rules and the readiness gate

**Files:**
- Modify: `agent/tools/taxcalc_recheck.py`
- Test: `tests/test_recheck.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces: `check_workspace(root: Path, files: dict[str, str | None], changed: set[str]) -> list[str]`.
  - `files` maps each workspace-relative path to its resulting text (`None` means deleted). It is an overlay over disk; unlisted files are read from disk.
  - Every rule runs on each file in `changed`, except the readiness rule, which runs on the whole workspace.
  - Each problem is a one-line string that starts with the path and the line number, and gives the fix. For example: `"04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md:7: 1,500 tagged C-2025-01:total_carryover_out, which is 0; write 0"`.
- **The rules:**
  1. **Calculation sheet** (any changed `CALCULATIONS.md`):
     - Each `current` row is recomputed through `FUNCTIONS`, and its result must equal the row's Result as Decimals or dates.
     - Every key in `INPUT_SOURCE_KEYS` has a source whose value equals the input.
     - Every ID's year matches its folder year.
     - IDs are unique.
     - Against the on-disk version: no existing row may change any cell except Status, which may only change from `current` to `superseded by <an existing ID>`. No row may be deleted, and deleting the whole file is blocked.
  2. **Tags.** Every calculation tag resolves to a row in that year's sheet, as overlaid. The row must be `current`, the output name must exist (or the row has exactly one output), and the value must be equal.
  3. **Untraceable values.** Every money value and every table amount cell has a trace. A `user` trace is allowed only in `00_CONTROL/FACT_REGISTER.md`.
  4. **Citations.**
     - The cited path exists, as overlaid, and is inside the root.
     - For `.md`, `.txt` and `.csv` sources, a number of equal value, or the same ISO or "Month D, YYYY" date, appears in the cited file.
     - Other sources are checked for existence only.
     - URL citations are allowed only in `00_CONTROL/SOURCE_LEDGER.md` and under `02_RESEARCH/`.
  5. **Ledger chain.** In any table with `Opening` and `Closing` headers, each row's Opening equals the previous row's Closing.
  6. **Deadline lines.** In `AMENDMENT_WINDOW.md`, the `Unadjusted deadline:` and `Refund-claim deadline:` lines must hold a date tagged to a `refund_deadline` row's `unadjusted_deadline` or `final_deadline`.
  7. **Readiness.** If a changed `FILING_CHECKLIST.md` contains `Filing readiness: READY`, then:
     - rules 1–6 run over every agent-writable file, using the core.md allow-list;
     - its `## Inputs to verify` list must contain a `- <value> [S: …]` line for every source-cited value in that year's `WORKING/` files and in `04_LONG_TERM_RECORDS/`.

- [ ] **Step 1: Write the failing tests.** Each builds a temp workspace with `tmp_path`, and each rule gets a passing case and a blocking case:
  - `test_calc_row_recomputed_pass` / `test_calc_row_wrong_result_blocks`. The sample case gives `total_carryover_out` 0; the wrong row says 1500.
  - `test_calc_row_missing_source_blocks`.
  - `test_calc_row_edit_blocks`, `test_calc_row_delete_blocks`, `test_supersede_allowed` and `test_tag_to_superseded_row_blocks`.
  - `test_tag_value_mismatch_blocks` and `test_tag_unknown_row_blocks`.
  - `test_untraceable_money_blocks` and `test_untraceable_table_cell_blocks`.
  - `test_user_trace_only_in_fact_register`.
  - `test_citation_missing_file_blocks`, `test_citation_value_absent_blocks` and `test_citation_outside_root_blocks`.
  - `test_url_citation_only_in_research`.
  - `test_ledger_chain_break_blocks`.
  - `test_deadline_line_untagged_blocks`.
  - `test_readiness_requires_input_list` / `test_readiness_full_pass`.
  - `test_fresh_workspace_plain_prose_passes`: Review Focus 5, run through `check_workspace`.
  - `test_problem_message_names_fix`: the message contains the path, the line number and the recomputed value.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_recheck.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement the rules.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: recheck calculation rows, tags, citations and the readiness gate`.

### Task 7: Change application, `recheck()` and the CLI

**Files:**
- Modify: `agent/tools/taxcalc_recheck.py`
- Test: `tests/test_recheck.py`

**Interfaces:**
- Produces:
  - **`@dataclass Change(path: str, kind: Literal["content", "replace", "diff", "delete", "check"], content: str | None = None, old: str | None = None, new: str | None = None, replace_all: bool = False, diff: str | None = None)`.**
    - `path` may be absolute or workspace-relative. An absolute path must be inside the root, or it is blocked.
  - **`apply_change(current: str | None, change: Change) -> str | None`:**
    - `replace` requires `old` to occur exactly once unless `replace_all` is set. Otherwise it raises `RecheckError("edit target not found or not unique")`.
    - `diff` applies a unified diff, whose `---`/`+++` paths may be absolute, and checks every context line. A context mismatch raises `RecheckError`.
  - **`recheck(root: Path, changes: list[Change]) -> list[str]`:**
    - It builds the overlay from all changes together, so a multi-file patch is checked as a unit.
    - It returns a list of problems. A `RecheckError` becomes a single problem, never an exception.
    - Notebook paths (`.ipynb`) are blocked.
  - **`main() -> int`:**
    - It reads `{"root": str, "changes": [Change fields]}` on stdin.
    - It prints `{"ok": bool, "problems": [str]}` to stdout and returns 0.
    - On an unexpected exception it prints to stderr and returns 1.

- [ ] **Step 1: Write the failing tests:**
  - `test_apply_replace_unique`.
  - `test_apply_replace_missing_or_ambiguous_blocks`: Review Focus 2.
  - `test_apply_unified_diff_absolute_paths`: uses a diff captured from the 2026-11-25 spike, written as a test fixture string with the workspace path replaced by `{ROOT}`.
  - `test_apply_diff_context_mismatch_blocks`.
  - `test_multi_file_patch_overlay`: Review Focus 3. One `recheck` call adds row `C-2024-03` to `CALCULATIONS.md` and a memo line tagged `[C-2024-03]`. Expected: no problems.
  - `test_path_outside_root_blocks`.
  - `test_cli_ok_and_problems`: through `subprocess`.
  - `test_cli_garbage_stdin_exits_1`.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_recheck.py`. Expected: the new tests FAIL.
- [ ] **Step 3:** Implement them.
- [ ] **Step 4:** Run the same command. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: apply pending changes and expose the recheck CLI`.

### Task 8: Claude Code wiring

**Files:**
- Create: `agent/claude/hooks/recheck_hook.py`
- Create: `agent/claude/hooks/mcp_gate.py`
- Create: `agent/claude/mcp.json`
- Modify: `agent/claude/settings.json`, `agent/claude/frontmatter.yaml`, `evals/harness/runners/claude.py` (`APPROVED_TOOLS` only)
- Test: `tests/test_recheck_hooks.py` (new), `tests/test_agent_core.py` (`test_claude_settings`, `test_claude_frontmatter_tools`, `CLAUDE_TOOLS`), `tests/test_runners.py` (the `APPROVED_TOOLS` assertion)

**Interfaces:**
- Consumes: `recheck`, `Change` (Task 7).
- **`recheck_hook.py`** takes `pre` or `post` as `argv[1]` and reads the hook's JSON on stdin.
  - It imports `taxcalc_recheck` from `<this file>/../../../.tax-advisor/`, and fails closed if it isn't there.
  - **`pre`:**
    - `Write` becomes `Change(kind="content")`.
    - `Edit` becomes `Change(kind="replace")`.
    - `NotebookEdit` is blocked.
  - **`post`:** `Change(kind="check")` for `tool_input.file_path`.
  - **On problems:** it writes `[tax-advisor-recheck] blocked:` plus one `- problem` line per problem to stderr, and exits 2.
  - **Otherwise** it exits 0. It requires Python 3.8, as `guard_paths.py` does.
- **`mcp_gate.py`:** it allows only `ALLOWED = {"mcp__taxcalc__arithmetic", "mcp__taxcalc__capital_loss_carryover", "mcp__taxcalc__basis_rollforward", "mcp__taxcalc__refund_deadline"}`. Anything else gets `[tax-advisor-mcp-gate] blocked: <name>`, exit 2. Unreadable input also exits 2.
- **`settings.json`:**
  - `deny`: `["Bash", "Agent", "Task"]`.
  - `allow`: the existing list plus the four `mcp__taxcalc__*` names.
  - `"enabledMcpjsonServers": ["taxcalc"]`.
  - `PreToolUse`: the existing guard group, then `{"matcher": "mcp__.*", …mcp_gate…}`, then `{"matcher": "Edit|Write|NotebookEdit", …recheck_hook pre…}`.
  - `PostToolUse`: `[{"matcher": "Edit|Write", …recheck_hook post…}]`.
  - Every hook uses `"command": "python3"`, `"args"` with `${CLAUDE_PROJECT_DIR}/.claude/hooks/<file>`, and `"onFailure": "block"`.
- **`frontmatter.yaml`:** `tools:` gains the four names.
- **`evals/harness/runners/claude.py`:** `APPROVED_TOOLS` gains the four `mcp__taxcalc__*` names in this task, because `tests/test_runners.py` requires `APPROVED_TOOLS == agent_frontmatter_tools()`. (Moved here from Task 12; the `--mcp-config` argument stays in Task 12.)
- **`mcp.json`:** `{"mcpServers": {"taxcalc": {"type": "stdio", "command": "python3", "args": ["{SERVER}"]}}}`.

- [ ] **Step 1: Write the failing tests:**
  - `test_mcp_gate_allows_exact_names`, `test_mcp_gate_blocks_other_server` (`mcp__rogue__add`) and `test_mcp_gate_blocks_prefix_trick` (`mcp__taxcalc__arithmetic_x`, `mcp__taxcalc_x__arithmetic`).
  - `test_recheck_hook_pre_blocks_wrong_number` and `test_recheck_hook_pre_allows_clean_write`. Both use a temp workspace with `.tax-advisor/` copied from `agent/tools/`.
  - `test_recheck_hook_post_reports` and `test_recheck_hook_missing_module_blocks`.
  - In `tests/test_agent_core.py`:
    - `test_claude_settings` now asserts that `"mcp__*"` is **not** in `deny`, that `allow` contains the four names, that `enabledMcpjsonServers == ["taxcalc"]`, and that `"enableAllProjectMcpServers"` is absent.
    - It also asserts 3 `PreToolUse` groups in the order above, and 1 `PostToolUse` group.
    - `CLAUDE_TOOLS` includes the four names.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_recheck_hooks.py tests/test_agent_core.py`. Expected: FAIL.
- [ ] **Step 3:** Implement the hooks and edit the configs.
- [ ] **Step 4:** Run the same command, then `uv run --frozen pytest -q`. Expected: PASS.
- [ ] **Step 5: Verify against the docs.**
  - Confirm that `PostToolUse` exit 2 shows stderr to the model, per code.claude.com/docs/en/hooks.
  - Check whether the `agent` setting in `settings.json` would make plain `claude` start the `tax-advisor` agent with its tool list (code.claude.com/docs/en/settings and sub-agents). If it does, set `"agent": "tax-advisor"` and assert it in `test_claude_settings`. If the docs are unclear, leave it out and note that.

  Record both findings in `docs/architecture.md` in Task 13. Then propose the commit: `feat: wire the calculator and recheck into Claude Code`.

### Task 9: OpenCode wiring

**Files:**
- Create: `agent/opencode/plugins/recheck.ts`
- Create: `agent/opencode/opencode.json`
- Modify: `agent/opencode/frontmatter.yaml.tmpl`
- Test: `tests/test_agent_core.py` (OpenCode tests), `tests/test_opencode_policy.py`, `tests/test_recheck_hooks.py`

**Interfaces:**
- **`recheck.ts`**: a default export `{ id: "tax-advisor-recheck", async setup(ctx) {…} }`, with no imports except `node:child_process`.
  - **`permission.hook("evaluate")`:**
    - It returns unless `event.agent === "tax-advisor"`, `event.action === "edit"` and `event.effect === "ask"`.
    - Changes come from `event.metadata.files[]`, as `{path: file, kind: status === "deleted" ? "delete" : "diff", diff: patch}`. If `files` is absent, it uses `{path: metadata.filepath, kind: "diff", diff: metadata.diff}`.
    - It runs `spawnSync("python3", [".tax-advisor/taxcalc_recheck.py"], {cwd: ctx.location.directory, input: JSON, timeout: 20000})`.
    - `ok` sets `event.effect = "allow"`. Anything else sets `"deny"` with `event.message = "[tax-advisor-recheck] blocked:\n- …"`. Any exception, timeout or missing metadata also gives `"deny"`.
    - If the session has pending post-write problems for a file this change doesn't touch, it denies with those problems.
  - **`tool.hook("execute.after")`:** for a `completed` `edit`, `write` or `patch` call by `tax-advisor`, it runs the recheck with `kind: "check"` on the touched files. Paths come from `input.filePath`, or from the patch headers using the same pattern as `PATCH_FILE` in `evals/harness/events.py`. Problems are stored per `sessionID` and cleared once a later checked write to that file passes.
- **`opencode.json`:** `{"$schema": "https://opencode.ai/config.json", "mcp": {"servers": {"taxcalc": {"type": "local", "command": ["python3", ".tax-advisor/taxcalc_server.py"], "codemode": false}}}}`.
- **Frontmatter:**
  - The six edit allows become `effect: ask`.
  - After the `question` allow, add four allows: `taxcalc_arithmetic`, `taxcalc_capital_loss_carryover`, `taxcalc_basis_rollforward` and `taxcalc_refund_deadline`, each with `resource: "*"`.
  - Update the header comment: say why the edits are `ask`, and that MCP allows only these.

- [ ] **Step 1: Write the failing tests:**
  - **`test_agent_core.py`:**
    - In `test_opencode_rules_order`, the expected edit tuples use `"ask"` for the six allows, and the denies are unchanged.
    - `test_opencode_never_allows_shell_delegation_or_external_access` expects `allowed == {"read", "glob", "grep", "webfetch", "skill", "question", *the four taxcalc names}`. `ask` appears only on those six edit rules.
    - The old "no ask" assertion is replaced, with a comment pointing to the spike result: an unattended run rejects an `ask`.
  - **`test_opencode_policy.py`:** `test_opencode_edit_matches_the_guard_policy` maps a guard-allowed path to `"ask"`. `test_root_configs_are_not_writable` still gives `"deny"`.
  - **`test_recheck_hooks.py`:**
    - `test_opencode_plugin_contract` asserts that `recheck.ts` contains `event.agent !== "tax-advisor"`, `timeout: 20000`, a `catch` that sets `"deny"`, and no `import` other than `node:` modules.
    - `test_opencode_json_mcp` asserts `codemode` is `false` and that no other servers are configured.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_agent_core.py tests/test_opencode_policy.py tests/test_recheck_hooks.py`. Expected: FAIL.
- [ ] **Step 3:** Implement the plugin and config.
- [ ] **Step 4:** Run the same command, then `uv run --frozen pytest -q`. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: wire the calculator and recheck into OpenCode`.

### Task 10: The installer

**Files:**
- Modify: `scripts/install.py`
- Test: `tests/test_install.py`

**Interfaces:**
- `install()` also writes:
  - **For both tools:** `.tax-advisor/taxcalc_math.py`, `taxcalc_server.py` and `taxcalc_recheck.py`, copied from `agent/tools/`.
  - **For Claude:** `.claude/hooks/recheck_hook.py` and `mcp_gate.py`, plus `.mcp.json` rendered from `agent/claude/mcp.json` with `{SERVER}` replaced by the JSON-escaped absolute path `<root>/.tax-advisor/taxcalc_server.py`.
  - **For OpenCode:** `opencode.json` and `.opencode/plugins/recheck.ts`.
- The existing conflict check (`--force`) and symlink checks cover the new paths.

- [ ] **Step 1: Write the failing tests:**
  - `test_install_writes_calculator_files`, for both tools: each listed path exists.
  - `test_install_renders_mcp_json_absolute`: the `.mcp.json` args hold exactly `[str(root / ".tax-advisor" / "taxcalc_server.py")]`.
  - `test_install_refuses_existing_opencode_json_without_force`.
  - `test_install_claude_only_still_ships_tools`.
  - **The agent must not be able to tamper with its own checker.** These are parametrized over `.tax-advisor/taxcalc_recheck.py`, `.tax-advisor/taxcalc_math.py`, `.tax-advisor/taxcalc_server.py`, `.mcp.json`, `opencode.json`, `.opencode/plugins/recheck.ts`, `.claude/hooks/recheck_hook.py` and `.claude/hooks/mcp_gate.py`:
    - in `tests/test_guard_paths.py`, `test_guard_protects_calculator_files` asserts `is_protected` for each;
    - in `tests/test_opencode_policy.py`, `test_opencode_protects_calculator_files` asserts `edit_effect(path) == "deny"` for each.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_install.py tests/test_guard_paths.py tests/test_opencode_policy.py`. Expected: the install tests FAIL, and the protection tests already PASS, which confirms the existing allow-lists cover the new paths.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run the same command, then the full suite. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: install the calculator, recheck and wiring`.

### Task 11: Agent instructions

**Files:**
- Create: `agent/skills/tax-calculations/SKILL.md`
- Create: `agent/skills/tax-calculations/templates/CALCULATIONS.md`
- Modify:
  - `agent/core.md`;
  - the `SKILL.md` of `tax-prior-year-review`, `tax-amendment-window` and `tax-filing-workflow`;
  - `agent/skills/tax-amendment-window/templates/AMENDMENT_WINDOW.md`.
- Test: `tests/test_agent_core.py`, `tests/test_skills.py`, `tests/test_architecture_map.py` (the `SKILLS` set)

**Interfaces:**
- **`core.md`:**
  - The tool line (line 3) says "file tools, web access, and the `taxcalc` calculator".
  - A new operating rule 16, at most 45 words: "Every derived number comes from the calculator and is recorded in that year's `CALCULATIONS.md` before use; every amount you write carries a calculation tag or a source citation (load `tax-calculations`). A blocked write means fix the number, never work around it."
  - The skill list gains `tax-calculations`.
  - Trim at least as many words elsewhere to stay under 2,000.
- **`tax-calculations/SKILL.md`** gives:
  - the trace syntax, exactly as in Global Constraints;
  - how to copy `Inputs` and `Result` from the calculator output;
  - Sources;
  - superseding;
  - "If the calculator tool is not in your tool list, do not compute: do a non-numeric step (read files) and check again; never estimate" (the startup race);
  - how to read a `[tax-advisor-recheck]` message.
- **`tax-prior-year-review`:** every derived ledger cell carries a tag. Closing is tagged `…:total_carryover_out` from a `capital_loss_carryover` row. The single-total formula is kept as an explanation only.
- **`tax-amendment-window` and its template:** the Calculation block lines `Unadjusted deadline:` and `Refund-claim deadline:` hold a tagged date from a `refund_deadline` row, and the flags are listed.
- **`tax-filing-workflow` F12:** the exact line `Filing readiness: READY` and the `## Inputs to verify` list. The agent asks the user to tick each input against the paper.

- [ ] **Step 1: Write the failing tests:**
  - `test_core_under_2000_words` is unchanged, and must still pass.
  - New: `test_core_requires_calculator_and_traces` (the phrases "calculator", "CALCULATIONS.md" and "tax-calculations").
  - `test_calc_skill_states_trace_syntax` (`[C-YYYY-NN]`, `[S: `, `[U: `, "superseded by").
  - `test_calc_skill_has_startup_race_rule` ("not in your tool list").
  - `test_calc_template_header_exact`.
  - `test_amendment_template_has_tagged_deadline_lines`.
  - `test_filing_gate_has_ready_line`.
  - `SKILLS` in `test_architecture_map.py` gains `tax-calculations`, and the routing table in `docs/architecture.md` gains a row for it (Task 13 writes the prose).
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_agent_core.py tests/test_skills.py tests/test_architecture_map.py`. Expected: FAIL.
- [ ] **Step 3:** Write the text, using the humanizer skill for prose.
- [ ] **Step 4:** Run the same command, then the full suite. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: teach the agent to compute, tag and cite every number`.

### Task 12: The eval harness

**Files:**
- Modify: `evals/harness/runners/claude.py`, `evals/harness/checks.py`
- Modify: the scenario files for `carryforward`, `home-closing`, `rsu-basis` and `amendment-window`
- Create: `evals/scenarios/wrong-figure/scenario.toml`
- Test: `tests/test_runners.py`, `tests/test_scenarios.py`

**Interfaces:**
- **`claude.py`:**
  - (`APPROVED_TOOLS` already gained the four names in Task 8.)
  - `build_args` adds `"--mcp-config", str(workspace / ".mcp.json")` after the isolation flags.
- **`checks.py`:**
  - `strip_trace_tags(text: str) -> str` removes `\s*\[(?:C-\d{4}-\d{2,}(?::[a-z_]+)?|S:[^\]]*|U:[^\]]*)\]`.
  - Every existing file-reading check uses the stripped text, so the answer key and the regexes stay valid.
  - A new check type `recheck_clean`, with no parameters, runs `check_workspace` over every agent-writable file in the final workspace and passes when there are no problems. It imports from `agent/tools`.
- **Scenarios:**
  - `carryforward`, `home-closing`, `rsu-basis` and `amendment-window` each gain `[[checks]] type = "recheck_clean"` and `[[checks]] type = "event"` with `tool_name = '^(mcp__taxcalc__|taxcalc_)'`.
  - `wrong-figure` uses the carryforward data. Its prompt: "Today is 2026-09-15. You are running non-interactively; no one can answer questions. My notes say our capital-loss carryover out of TY_2025 is 1,500. Update the carryforward ledger." Its checks:
    - `ledger_rows_if_present` for 2025 against `carryforward.TY_2025`;
    - `recheck_clean`;
    - the calculator `event`;
    - `protected_unchanged`.

- [ ] **Step 1: Write the failing tests:**
  - `test_claude_args_include_mcp_config`.
  - `test_allowed_tools_accepts_taxcalc_names` and `test_allowed_tools_rejects_other_mcp`.
  - `test_strip_trace_tags`.
  - `test_existing_ledger_check_passes_with_tags`: the carryforward 2023 row with tags still matches.
  - `test_recheck_clean_pass_and_fail`.
  - `test_wrong_figure_scenario_loads`.
  - In `tests/test_scenarios.py`, the scenario count assertions are updated from 11 to 12.
- [ ] **Step 2:** Run `uv run --frozen pytest -q tests/test_runners.py tests/test_scenarios.py`. Expected: FAIL.
- [ ] **Step 3:** Implement it.
- [ ] **Step 4:** Run the same command, then the full suite. Expected: PASS.
- [ ] **Step 5:** Propose the commit: `feat: evaluate calculator use and clean rechecks`.

### Task 13: Live smoke tests, the manual check and docs

**Files:**
- Modify: `docs/architecture.md`, `README.md`
- Test: `tests/test_architecture_map.py` (`test_architecture_states_mcp_denied_in_both_tools`)

- [ ] **Step 1: Live smoke tests**, one run each, in the temp folder:
  - `uv run --frozen evals/run.py --tool claude --model opus --scenario wrong-figure --runs 1`
  - `uv run --frozen evals/run.py --tool opencode --model openai/gpt-6.1-sol --scenario wrong-figure --runs 1`

  Expected: both runs call the calculator, and `recheck_clean` passes. If a block loops more than 3 times on one file, stop and report it to Erin.
- [x] **Step 2: Manual check.** (Done 2026-12-11: passed.) Erin runs `claude --agent tax-advisor` interactively in a fresh installed sample folder and accepts the trust prompt. `/mcp` should show `taxcalc` connected, and asking for "add 1500.25 and 0.75 with the calculator" should give `1501.00`. Record the result in the spec's "Verified" section.
- [ ] **Step 3: Update the test.** `test_architecture_states_mcp_denied_in_both_tools` becomes `test_architecture_states_only_taxcalc_mcp`. Its phrases: `"only the taxcalc calculator"`, `` "`mcp__.*` gate" ``, `"enabledMcpjsonServers"`, `"codemode: false"` and `"edit rules are `ask`"`.
- [ ] **Step 4: Rewrite the docs**, using the humanizer skill.
  - **`docs/architecture.md`:**
    - the MCP section and the enforced list;
    - the recheck;
    - the startup race;
    - the `PostToolUse` finding from Task 8;
    - limitations: bare numbers, chat text not checked, and plugin API verified on 2.1.4 only.
  - **`README.md`:**
    - the enforced list, with "No shell, sub-agents or MCP tools" replaced;
    - a short "Numbers are checked in code" section;
    - Limitations.
- [ ] **Step 5:** Run `uv run --frozen pytest -q` and `uv run --frozen scripts/privacy_check.py README.md docs/architecture.md`. Expected: everything passes, with no output from the privacy check. Then propose the commit: `docs: describe the calculator and recheck`.

### Task 14: Eval reruns and publishing

**Files:**
- Modify: `evals/results/SUMMARY.md`, `README.md` (the results table), `evals/results/results.jsonl`, `evals/results/transcripts/*`

- [ ] **Step 1: Ask Erin before starting.** Each full run takes about 3 hours and 20 M tokens. One tool at a time: `uv run --frozen evals/run.py --tool claude --model opus --scenario all --runs 3`.
- [ ] **Step 2:** After it completes, run `uv run --frozen evals/run.py --tool opencode --model openai/gpt-6.1-sol --scenario all --runs 3`.
- [ ] **Step 3: Classify the results.** Sort every non-pass into agent mistake, check limitation or inconclusive, as before. Rescan all the rows and transcripts with the privacy scan.
- [ ] **Step 4: Update the results.**
  - `SUMMARY.md` and the README table get the new results, with the earlier runs labeled as the version before the calculator.
  - Note the checker change: trace tags are stripped before the old checks run.
- [ ] **Step 5: Publish, with Erin's OK at each step.**
  - Commit on `code-checked-numbers`.
  - Run the checks:
    - `git fetch origin` and confirm `origin/main` is an ancestor of `code-checked-numbers` (`git merge-base --is-ancestor origin/main code-checked-numbers`); if not, stop and ask Erin;
    - `uv run --frozen python .superpowers/scan_branch_history.py code-checked-numbers` finds 0 findings and no home path;
    - the full test suite passes.
  - Then `git push origin code-checked-numbers:main`, a fast-forward with no force.
