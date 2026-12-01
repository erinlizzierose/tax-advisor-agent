---
name: tax-calculations
description: Load before computing or writing any number. Use it to run the taxcalc calculator, record each result in the year's CALCULATIONS.md, tag or cite every amount you write, supersede a calculation row instead of editing it, and fix a write the pre-write recheck blocked.
---

# Tax calculations, tags and citations

Every number you derive comes from the `taxcalc` calculator, and every amount you write can be traced to a calculation row or a source document. A recheck runs before each write and blocks any number it cannot trace or recompute. This covers the amendment-deadline procedure (Manual §12), cross-year reconciliation (Manual §15) and the filing workflow (Manual §16).

## The calculator

Four tools. In Claude Code they are `mcp__taxcalc__<name>`; in OpenCode, `taxcalc_<name>`.

- `arithmetic`: `op` is `add`, `subtract`, `multiply`, `divide` or `round`. `divide` and `round` need `places` (0 to 6) and `rounding`: `"half_up"` (the IRS rounding rule) or `"down"`. A result with more than 6 decimals is rejected; round it explicitly.
- `capital_loss_carryover`: the Schedule D lines and the Capital Loss Carryover Worksheet. `taxable_income` is worksheet line 1: Form 1040 line 15, after the capital-loss deduction, and it may be negative. The `limit` is an input you research for the year and filing status. `deduction_used` is the Schedule D line 21 deduction; `worksheet_line4` is the amount treated as used under §1212(b)(2), which a ledger's Deduction used column records.
- `basis_rollforward`: opening plus additions less reductions, in order.
- `refund_deadline`: the §6511 later-of date, rolled past weekends and the holidays you pass in.

Amounts are strings, never JSON numbers: `"1,500"`, `"-1,000"`, `"0.75"`. At most 15 integer digits and 6 decimals.

If the calculator tool is not in your tool list, do not compute: do a non-numeric step (read files) and check again; never estimate. In OpenCode the tool list can load a moment after the session starts.

### `refund_deadline` inputs

`due_date` is the statutory due date: the 15th day of the fourth month after the year ends, without extension and not moved by §7503 (§6513(a), (b)(1); Rev. Rul. 2003-41). For tax year 2022 that is `2023-04-15`, even though the sample household's Form 4868 shows "Original due date 2023-04-18"; that later date is the §7503 filing day. Pass `2023-04-15` and say why in the window file. The calculator applies §7503 once, to the final deadline, from the `holidays` you list and cite.

The flags `timely_mailing`, `disaster_postponement` and `disability` mark facts that need human review. With any flag the result's `status` is `needs_review` and `final_deadline` is empty.

## The calculation sheet

Each tax year has one sheet: `03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md`, started from `templates/CALCULATIONS.md`. Its table header is exactly:

```markdown
| ID | Purpose | Function | Inputs | Result | Sources | Status |
```

- **ID**: `C-YYYY-NN`, where `YYYY` is the folder's year and `NN` has two or more digits. Never reuse an ID.
- **Purpose**: a few words on what the row computes.
- **Function**: the tool name without prefix, such as `capital_loss_carryover`.
- **Inputs** and **Result**: each call returns two lines, `Inputs: {…}` and `Result: {…}`. Copy each JSON object into its cell exactly as returned.
- **Sources**: one `key: <trace>` entry for every amount or date input, joined by `; `. Keys follow the input's shape: `operands[0]`, `additions[1].amount`, `payments[0].date`, `holidays[0].date`, `due_date`, `limit`. Each trace is a calculation tag (with the output name when that row has several outputs) or a source citation. Never a `[U: …]` tag.
- **Status**: `current`, or `superseded by C-YYYY-NN`.

Rows are append-only. Never edit or delete a row. To change a value, add a new row with the new inputs, change the old row's Status to `superseded by <new ID>`, and move every tag to the new row.

Record the calculation before you use it. A tag must point to an existing row whose Status is `current`.

## Traces

Put the trace right after the value it traces:

- `[C-YYYY-NN]`: a calculation row with one output. `[C-YYYY-NN:output_name]` names the output, as in `[C-2024-03:total_carryover_out]`.
- `[S: <workspace-relative path> <optional locator>]`, as in `[S: 03_TAX_YEARS/TY_2024/W2s/W2_Avery.md box 14]`. A text file you cite must contain the value, with the same sign. A URL citation (`[S: https://…]`) belongs only in `00_CONTROL/SOURCE_LEDGER.md` and under `02_RESEARCH/`; elsewhere, cite the workspace file that records the source.
- `[U: YYYY-MM-DD]`: something the user told you on that date. Use it only in `00_CONTROL/FACT_REGISTER.md`. Record the user's figure there, then cite it elsewhere with `[S: 00_CONTROL/FACT_REGISTER.md]`.

Every money amount needs a trace: any figure with `$`, a thousands separator, or two decimals. In a ledger table, every number in an amount column (Opening, Current-year result, Deduction used, Closing, Amount, Basis, Additions, Reductions) needs one too, zero included. An amount cell holds exactly one amount and its trace: no "+500 (after …)". List a year held out of a ledger by year and status only.

## Worked example: the sample household's 2025 carryover

The TY_2025 sheet first works out the year's long-term result. The 1099-B reports the RSU shares with zero basis; their basis is the 15,000.00 of RSU income on Avery's 2024 W-2. Then it runs the worksheet. The 2,000 carried in is the reconciled TY_2024 result from row `C-2024-03`, not the 3,000 the filed 2024 return shows. The 150,000 taxable income is an illustrative projection recorded in that year's `RETURN_RECONSTRUCTION.md`.

```markdown
| ID | Purpose | Function | Inputs | Result | Sources | Status |
|---|---|---|---|---|---|---|
| C-2025-01 | 2025 net long-term result, RSU basis from W-2 | arithmetic | {"op":"subtract","operands":["20,500.00","15,000.00","5,000.00"]} | {"result":"500.00"} | operands[0]: [S: 03_TAX_YEARS/TY_2025/Investments/1099B_Brightfield.md totals]; operands[1]: [S: 03_TAX_YEARS/TY_2024/W2s/W2_Avery.md box 14]; operands[2]: [S: 03_TAX_YEARS/TY_2025/Investments/1099B_Brightfield.md 1e] | current |
| C-2025-02 | 2025 capital loss carryover | capital_loss_carryover | {"limit":"3,000","lt_carryover_in":"2,000","lt_net_before_carryover":"500.00","st_carryover_in":"0","st_net_before_carryover":"0","taxable_income":"150,000"} | {"deduction_used":"1500.00","lt_carryover_out":"0","st_carryover_out":"0","total_carryover_out":"0","worksheet_line4":"1500.00"} | taxable_income: [S: 03_TAX_YEARS/TY_2025/WORKING/RETURN_RECONSTRUCTION.md line 15]; st_net_before_carryover: [S: 03_TAX_YEARS/TY_2025/Investments/1099B_Brightfield.md 2 Term]; lt_net_before_carryover: [C-2025-01]; st_carryover_in: [C-2024-03:st_carryover_out]; lt_carryover_in: [C-2024-03:lt_carryover_out]; limit: [S: 02_RESEARCH/LAW_REFRESH_CURRENT.md §1211(b)] | current |
```

Once the 2025 return is filed and final, its row in `04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md` cites those rows:

```markdown
| Year | Opening | Current-year result | Deduction used | Closing |
|---|---|---|---|---|
| 2025 | 2,000 [C-2024-03:total_carryover_out] | 500.00 [C-2025-01] | 1,500 [C-2025-02:worksheet_line4] | 0 [C-2025-02:total_carryover_out] |
```

The 500 gain absorbs 500 of the 2,000 carried in. The remaining 1,500 is below the 3,000 limit, so all of it is deducted and nothing carries into 2026.

## What the recheck also checks

- **Ledger chain.** Each row's Opening equals the previous row's Closing. A carryforward Closing is tagged `…:total_carryover_out` and Deduction used `…:worksheet_line4`, both from a `capital_loss_carryover` row.
- **Amendment windows.** Compute the `refund_deadline` row before you write `AMENDMENT_WINDOW.md`. Its `Unadjusted deadline:` and `Refund-claim deadline:` lines each hold a date tagged to that row's `unadjusted_deadline` or `final_deadline`, on the same line as the label. When the row's status is `needs_review`, a line whose date is empty says "needs review" with its tag instead of a date; that is always the Refund-claim line, and also the Unadjusted line when that date is empty too (a 29 February date). If you can't compute the row yet, leave both deadline lines out and record why under "Missing evidence".
- **Filing readiness.** The exact line `Filing readiness: READY` in `FILING_CHECKLIST.md` triggers a recheck of the whole workspace. The checklist then needs a `## Inputs to verify` section with a `- <value> [S: <ref> …]` line for every source-cited value in that year's `WORKING/` files, in `04_LONG_TERM_RECORDS/`, and in the year's current calculation inputs. Ask the user to tick each one against the paper document. Write the READY line only after the user approves the filing package.
- **File names.** Spell `CALCULATIONS.md`, `FILING_CHECKLIST.md`, `AMENDMENT_WINDOW.md`, `FACT_REGISTER.md` and `SOURCE_LEDGER.md` exactly. A casing variant is blocked.

## When a write is blocked

A blocked write shows `[tax-advisor-recheck] blocked:` followed by one line per problem:

```text
- <path>:<line>: <problem>; <fix>
```

For example, `- 04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md:7: 1,500 tagged C-2025-02:total_carryover_out, which is 0; write 0`. Fix exactly what each line lists and write again. If the fix is a new calculation, run the calculator and add the row first. Never work around a block: don't move a number into prose to avoid the check, drop its trace, or ask to turn the check off.

A `[tax-advisor-mcp-gate]` block means you called an MCP tool other than the four calculator tools. In OpenCode a plugin checks each write; if a block says the recheck could not run, stop and tell the user.
