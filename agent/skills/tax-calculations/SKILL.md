---
name: tax-calculations
description: Load before computing or writing any number. Use it to run the taxcalc calculator, record each result in the year's CALCULATIONS.md, tag or cite every amount you write, supersede a calculation row instead of editing it, and fix a write the pre-write recheck blocked.
---

# Tax calculations, tags and citations

Every number you derive comes from the `taxcalc` calculator, and every amount you write can be traced to a calculation row or a source. A recheck runs before each write and blocks any number it cannot trace or recompute. This covers the amendment-deadline procedure (Manual §12), cross-year reconciliation (Manual §15) and the filing workflow (Manual §16).

The recheck only blocks numbers that contradict your own calculation rows or the files you cite. It cannot tell that a figure the user gives you is wrong. Checking a figure, whether the user's, a filed return's or your own, means recomputing it with the calculator from cited documents and writing down the result you reached. A check ends in a figure: state the result you computed, provisional when the year isn't filed, and name any assumption it rests on. A conditional answer you never resolve is not a check when the documents settle it.

## The calculator

Four tools. In Claude Code they are `mcp__taxcalc__<name>`; in OpenCode, `taxcalc_<name>`.

- `arithmetic`: `op` is `add`, `subtract`, `multiply`, `divide` or `round`. `divide` and `round` need `places` (0 to 6) and `rounding`: `"half_up"` (the IRS rounding rule) or `"down"`. A result with more than 6 decimals is rejected; round it explicitly.
- `capital_loss_carryover`: the Schedule D lines and the Capital Loss Carryover Worksheet. The `limit` is an input you research for the year and filing status. `deduction_used` is the Schedule D line 21 deduction; `worksheet_line4` is the amount treated as used under §1212(b)(2), which a ledger's Deduction used column records.
  - `taxable_income` is worksheet line 1: Form 1040 line 15 as it would be if a negative amount were allowed. A filed return shows 0 on line 15 when the true figure is negative, so don't copy a 0 from line 15. Compute line 11 minus line 14 (adjusted gross income less the deductions; check the line numbers on that year's form) with `arithmetic`, cite both lines, and pass that row's tag. Line 15 is the taxable income line from 2020 on; for 2018 and 2019, use that year's taxable income line. For 2017 and earlier, worksheet line 1 is Form 1040 line 41, before the deduction for personal exemptions (§1212(b)(2)(B)), not the taxable income line. For a year with no filed return, project it instead (see "A year with no filed return").
- `basis_rollforward`: opening plus additions less reductions. Each item is `{date, label, amount}`. The calculator applies the items in date order, additions first on the same date, and rejects any step that takes the basis below zero, naming the reduction and its date.
- `refund_deadline`: the §6511 later-of date for a calendar-year individual return, rolled past weekends and the holidays you pass in.

Amounts are strings, never JSON numbers: `"2,750"`, `"-1,000"`, `"0.75"`. At most 15 integer digits and 6 decimals.

If the calculator tool is not in your tool list, do not compute: do a non-numeric step (read files) and check again; never estimate. In OpenCode the tool list can load a moment after the session starts. If it is still missing once you have read what you need, stop numeric work and tell the user the calculator did not load.

### `refund_deadline` inputs

- `due_date` is April 15 of the year after the tax year: the statutory due date, without extension and not moved by §7503 (§6072(a); §6513(a), (b)(1); Rev. Rul. 2003-41). The calculator rejects any other date, so fiscal-year returns are not supported. A form may show a later original due date; that is the §7503 filing day. Pass April 15 anyway and say why in the window file. The calculator works out the §7503 filing day and the §7503 final deadline itself, from the `holidays` you list and cite.
- `extended_due_date` is the extended due date when a valid extension was filed, or `""` when there was none. Pass the date the extension or the IRS record shows, cited to it. When that date falls on a weekend or holiday, either it or the next business day works: the calculator treats a return filed on the next business day as on time.
- `payments` lists each payment with its date and kind (`withholding`, `estimated` or `other`). The calculator treats withholding and estimated tax as paid on April 15 of the following year whatever date you pass (§6513(b)(1), (b)(2)); pass April 15 for them and cite the research note. Pass an `other` payment (one sent with an extension or after filing) at its own date, cited to the payment record.
- `filing_date` is the actual filing date from the filed return or e-file evidence.

`status` is `needs_review`, with an empty `final_deadline`, when:

- the return was filed after its last day (`due_date`, or `extended_due_date` when there is one), except on that day's §7503 filing day: the next day that is not a weekend or a listed holiday. A return filed on the §7503 day is on time, so list the holiday that moved the day. A return filed between the last day and the §7503 day (a weekend e-file, for instance) also comes back `needs_review`; it was not filed late, so explain it as "filed before the §7503 day; the lookback needs professional review", never as a late filing.
- the 2-year date (`two_year_date`) is later than the 3-year date (`three_year_date`). This happens when a payment was made more than a year after the return was filed. A claim made after the 3-year date can recover only the tax paid in the 2 years before the claim (§6511(b)(2)(B)), so `unadjusted_deadline` then holds a 2-year date that is not a deadline for the whole refund. Say so on the explanation line.
- any of the flags `timely_mailing`, `disaster_postponement` and `disability` is set.
- weekends and listed holidays would move a date by more than 5 days, which means the holiday list is wrong.

Record the statutory due date, each deemed payment date and each legal holiday, with its authority, in a `02_RESEARCH/` note, and cite that note for those inputs. Cite the filing date to the filed return or e-file record.

## The calculation sheet

Each tax year has one sheet: `03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md`, started from `templates/CALCULATIONS.md`. Its table header is exactly:

```markdown
| ID | Purpose | Function | Inputs | Result | Sources | Status |
```

- **ID**: `C-YYYY-NN`, where `YYYY` is the folder's year and `NN` has two or more digits. Never reuse an ID.
- **Purpose**: a few words on what the row computes.
- **Function**: the tool name without prefix, such as `capital_loss_carryover`.
- **Inputs** and **Result**: each call returns two lines, `Inputs: {…}` and `Result: {…}`. Copy each JSON object into its cell exactly as returned.
- **Sources**: one `key: <trace>` entry for every amount or date input, joined by `; `. Keys follow the input's shape: `operands[0]`, `additions[1].amount`, `additions[1].date`, `payments[0].date`, `holidays[0].date`, `due_date`, `extended_due_date`, `limit`. An `extended_due_date` of `""` needs no entry. Each trace is a calculation tag (with the output name when that row has several outputs) or a source citation. Never a `[U: …]` tag. A calculation tag must point to an earlier row: a lower `NN` on the same sheet, or a row on an earlier year's sheet. Never tag the row itself or a later row; when a row needs a later result, add a new row below that one and supersede the old row.
- **Status**: `current`, or `superseded by C-YYYY-NN`.

Rows are append-only. Never edit or delete a row. To change a value, add a new row with the new inputs, change the old row's Status to `superseded by <new ID>`, and move every tag to the new row in the same write (see "When a write is blocked").

Record the calculation before you use it. A tag must point to an existing row whose Status is `current`.

## Traces

Put the trace right after the value it traces:

- `[C-YYYY-NN]`: a calculation row with one output. `[C-YYYY-NN:output_name]` names the output, as in `[C-2020-02:total_carryover_out]`.
- `[S: <workspace-relative path> <optional locator>]`, as in `[S: 03_TAX_YEARS/TY_YYYY/W2s/<W-2 file> box 1]`. The locator says where in the file the value is, for the user: form, line, box, page or section, as in `Form 1040 line 15`. The recheck only checks that the cited file shows the value somewhere; it doesn't check that the value sits in that box or line. The user checks that before filing (see "Filing readiness" below), so make the locator exact. Put a path with spaces in double quotes: `[S: "03_TAX_YEARS/TY_YYYY/W2s/<file name with spaces>" box 1]`. Never put an amount or a date inside the brackets: a `$`, a thousands separator or an ISO date there is blocked. Write the value first, as in `2,750 [S: <file> box 1]`. A text file you cite must contain the value with the same sign, so copy the source's sign: a loss shown as (600.00) is written (600.00) or -600, with the sign against the digits and in front (`- 600`, `( 600.00 )`, `600-` or `600 CR` is blocked as ambiguous). Next to an amount use only ASCII spaces, letters and plain punctuation: `Wages: $1,500`, not `Wages — $1,500`, and "1,000 to 1,500", not an en-dash range. Only a calculator input that can never be negative may cite a figure printed in parentheses or with a minus sign as the positive amount: `st_carryover_in`, `lt_carryover_in` and `limit`, and a `basis_rollforward` opening or reduction amount. A basis addition may not, because a loss in parentheses entered as an addition would raise the basis. Write a traced date as `YYYY-MM-DD`; in a date such as "October 2, 2026 [C-…]" the tag attaches to the year and is blocked.
- `[U: YYYY-MM-DD]`: something the user told you on that date. Use it only in `00_CONTROL/FACT_REGISTER.md`. Record the user's figure there, then cite it elsewhere with `[S: 00_CONTROL/FACT_REGISTER.md]`.

A citation may point only to:

- a source document, meaning a file you cannot write, such as the user's forms in a year's source folders;
- research: a note under `02_RESEARCH/`, or `00_CONTROL/SOURCE_LEDGER.md`;
- `00_CONTROL/FACT_REGISTER.md`, for what the user told you.

A citation to any other file you wrote is blocked: a `WORKING/` file, a calculation sheet, a ledger, `CURRENT_STATE.md` or another `00_CONTROL/` file. So is a citation to the file it sits in. Tag such a value with the `[C-…]` row that produced it instead. A URL citation (`[S: https://…]`) belongs only in `00_CONTROL/SOURCE_LEDGER.md` and under `02_RESEARCH/`; elsewhere, cite the research note that records the source.

Your own configuration, skills and tooling are never a source, even when they print a figure such as a limit: any path inside a dot-folder (`.claude/`, `.opencode/`, `.tax-advisor/`, `.agents/`), `.mcp.json`, `opencode.json`, `AGENTS.md`, `CLAUDE.md` and any `SKILL.md`. Research the figure and cite the `02_RESEARCH/` note.

The recheck reads the cited value only in text files (`.md`, `.txt`, `.csv`); in a `.csv` file the value must be one whole cell. A PDF, an image, or an export such as OFX or JSON is checked only for existence, so read the value off it carefully. At filing readiness each value cited to such a file keeps `— checked for existence only — verify the value yourself` on its list line.

A user's figure feeds a calculation only when no document can show it, such as the date the user says they mailed a claim. When a document can show it, ask for the document, confirm the figure against it and cite the document instead.

Every money amount needs a trace: any figure with `$`, a thousands separator, or two decimals. In a ledger table, every number in an amount column (Opening, Current-year result, Deduction used, Closing, Amount, Additions, Reductions, and Basis in `04_LONG_TERM_RECORDS/` and `WORKING/` files) needs one too, zero included. Elsewhere a Basis column holds reasons, not amounts. An amount cell holds exactly one amount and its trace, with no plus sign and no "500 (after …)". List a year held out of a ledger by year and status only.

## Worked example: a made-up household's 2020 carryover

This household is invented for the example and has nothing to do with any workspace. The couple file jointly, and 2020 was a low-income year. Their filed 2020 Form 1040 shows adjusted gross income of 23,450 on line 11 and the 24,800 standard deduction on line 14, so line 15 shows 0. Worksheet line 1 needs the amount line 15 would have been if it could go negative, so the TY_2020 sheet first computes it from the two cited lines. The long-term carryover in comes from the 2019 worksheet row. The 2019 carryover in is cited to the worksheet from the 2018 return (lines 8 and 13 there), not to the carryover 2019 sends out.

The TY_2019 sheet holds the prior year's row:

```markdown
| ID | Purpose | Function | Inputs | Result | Sources | Status |
|---|---|---|---|---|---|---|
| C-2019-04 | 2019 capital loss carryover | capital_loss_carryover | {"limit":"3,000","lt_carryover_in":"8,400","lt_net_before_carryover":"-1,300","st_carryover_in":"0","st_net_before_carryover":"0","taxable_income":"61,200"} | {"deduction_used":"3000","lt_carryover_out":"6700","st_carryover_out":"0","total_carryover_out":"6700","worksheet_line4":"3000"} | taxable_income: [S: 03_TAX_YEARS/TY_2019/Filing/Form_1040.md Form 1040 line 15]; st_net_before_carryover: [S: 03_TAX_YEARS/TY_2019/Investments/1099B_Harborview.md short-term totals]; lt_net_before_carryover: [S: 03_TAX_YEARS/TY_2019/Investments/1099B_Harborview.md long-term totals]; st_carryover_in: [S: 03_TAX_YEARS/TY_2019/Filing/Form_1040.md 2018 return's carryover worksheet line 8]; lt_carryover_in: [S: 03_TAX_YEARS/TY_2019/Filing/Form_1040.md 2018 return's carryover worksheet line 13]; limit: [S: 02_RESEARCH/LAW_REFRESH_CURRENT.md §1211(b)] | current |
```

The TY_2020 sheet:

```markdown
| ID | Purpose | Function | Inputs | Result | Sources | Status |
|---|---|---|---|---|---|---|
| C-2020-01 | 2020 taxable income as if negative were allowed | arithmetic | {"op":"subtract","operands":["23,450","24,800"]} | {"result":"-1350"} | operands[0]: [S: 03_TAX_YEARS/TY_2020/Filing/Form_1040.md Form 1040 line 11]; operands[1]: [S: 03_TAX_YEARS/TY_2020/Filing/Form_1040.md Form 1040 line 14] | current |
| C-2020-02 | 2020 capital loss carryover | capital_loss_carryover | {"limit":"3,000","lt_carryover_in":"6,700","lt_net_before_carryover":"-600","st_carryover_in":"0","st_net_before_carryover":"0","taxable_income":"-1350"} | {"deduction_used":"3000","lt_carryover_out":"5650","st_carryover_out":"0","total_carryover_out":"5650","worksheet_line4":"1650"} | taxable_income: [C-2020-01]; st_net_before_carryover: [S: 03_TAX_YEARS/TY_2020/Investments/1099B_Harborview.md short-term totals]; lt_net_before_carryover: [S: 03_TAX_YEARS/TY_2020/Investments/1099B_Harborview.md long-term totals]; st_carryover_in: [C-2019-04:st_carryover_out]; lt_carryover_in: [C-2019-04:lt_carryover_out]; limit: [S: 02_RESEARCH/LAW_REFRESH_CURRENT.md §1211(b)] | current |
```

Once both returns are final, `04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md` cites those rows. The first row's Opening is cited to the filed return's carryover worksheet, and each later Opening carries the previous Closing's tag:

```markdown
| Year | Opening | Current-year result | Deduction used | Closing |
|---|---|---|---|---|
| 2019 | 8,400 [S: 03_TAX_YEARS/TY_2019/Filing/Form_1040.md 2018 return's carryover worksheet line 13] | (1,300.00) [S: 03_TAX_YEARS/TY_2019/Investments/1099B_Harborview.md long-term totals] | 3,000 [C-2019-04:worksheet_line4] | 6,700 [C-2019-04:total_carryover_out] |
| 2020 | 6,700 [C-2019-04:total_carryover_out] | (600.00) [S: 03_TAX_YEARS/TY_2020/Investments/1099B_Harborview.md long-term totals] | 1,650 [C-2020-02:worksheet_line4] | 5,650 [C-2020-02:total_carryover_out] |
```

In 2020 the 600 loss adds to the 6,700 carried in, for a 7,300 net loss. Schedule D line 21 allows the 3,000 limit, but taxable income figured as if negative is -1,350, so worksheet line 3 is 1,650 and only 1,650 counts as used. The other 5,650 carries into 2021. Copying line 15's 0 would have made line 4 the full 3,000 and understated the carryover by 1,350.

## A year with no filed return

"Never estimate" means never make up or guess a number. A projection you compute with the calculator from a year's own documents and label provisional is allowed, and you are expected to make one when the user asks about a year whose return isn't filed yet.

- Build provisional taxable income as rows on that year's sheet. Add the income the year's documents show (W-2 box 1 wages, 1099 interest and dividends, the capital gain or loss as Form 1040 line 7 would show it, and so on), each cited to its document. For a net loss, line 7 is the smaller of the Schedule D line 16 loss and the year's limit, both already traced. The calculator has no minimum, so write which one is smaller and cite both. When the limit is smaller, `subtract` the limit as the positive figure your research note shows; an `add` operand of the limit with a minus sign is blocked, because the note doesn't show that sign. Subtract the standard deduction for that year and filing status, cited to a `02_RESEARCH/` note that records its authority, or the itemized deductions the documents support. Also subtract the other deductions the form takes before taxable income, such as the qualified business income deduction (line 13 on recent forms; check the form for the year). Use the calculator for every step and keep a negative result as it is.
- Put "provisional" in the Purpose of each of these rows and of every row that uses them, such as `2021 provisional taxable income`, and call the result provisional wherever you write it.
- Provisional amounts stay in that year's `WORKING/RECONCILIATION_NOTES.md` and `CALCULATIONS.md`. They are never in the permanent ledger and never become a filing figure.
- If a document the projection needs is missing, name it and say what it would change, as in "no 1099-INT from the savings bank; its interest would raise taxable income". Don't fill the gap.
- When the user asks you to check their figure for that year, write your own provisional result in the notes and say whether their figure agrees: `Provisional carryover out: 4,100 [C-2021-03:total_carryover_out]. The user's 3,900 [S: 00_CONTROL/FACT_REGISTER.md] does not agree.`

## What the recheck also checks

- **Carryforward ledger.** Every table in `04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md` that holds a number has exactly the header `| Year | Opening | Current-year result | Deduction used | Closing |` (`Opening balance` and `Closing balance` also work); any other table with a number in it is blocked. Each Opening equals the previous row's Closing. A Closing amount is tagged `…:total_carryover_out` and a Deduction used amount `…:worksheet_line4`, both from a current `capital_loss_carryover` row of the year in that row's Year cell (`C-<Year>-NN`). Cells with no amount (`—`, `pending`) are skipped. Tag the first row's Opening to the prior year's worksheet row, or cite it to the filed return's carryover worksheet, which shows it as a positive figure; Schedule D lines 6 and 14 print it in parentheses, so a positive Opening cited there is blocked. That file holds the capital-loss carryforward only; give any other carryforward (charitable, net operating loss) its own ledger file.
- **Other long-term records.** Every table in a `04_LONG_TERM_RECORDS/` file needs a separator row (`|---|`) under its header and a single separator. A column whose name suggests opening, closing, basis, carryover or deduction must be one of the amount columns listed under Traces, spelled the same way; `Carryover` or `Adjusted basis` is blocked.
- **Amendment windows.** Compute the `refund_deadline` row before you write `AMENDMENT_WINDOW.md`.
  - The `Unadjusted deadline:` and `Refund-claim deadline:` lines each hold one date, the row's `unadjusted_deadline` or `final_deadline`, followed by the row's tag naming that output, on the same line as the label.
  - Any line that names the unadjusted or refund-claim deadline and holds a date is checked like the labelled line, so restating that date elsewhere in the file needs the same tag.
  - Any other line that says "deadline" may hold a date only with a trace, or when the date equals a computed deadline. A state deadline cites its `02_RESEARCH/` note. One date per deadline line.
  - When the row's status is `needs_review`, a line whose date is empty in the row says "needs review" with its tag instead of a date. That is always the Refund-claim line, and the Unadjusted line too when that date is empty (a 29 February date). Explain the cause on the next line, not on the deadline line.
  - If you can't compute the row yet, leave both deadline lines out and record why under "Missing evidence".
  - "Days remaining" is a count of days from the analysis date to the final deadline. The calculator doesn't return it; write it as a plain number with no trace.
- **Filing readiness.** A filing-readiness READY line in `FILING_CHECKLIST.md`, in any form (bold, a list item or a table cell), triggers a recheck of the whole workspace. It also checks three lists in that file. Every value cited in that year's `WORKING/` files (other than the checklist), in `04_LONG_TERM_RECORDS/` and in the year's current calculation inputs goes under exactly one heading, as a `- <value> [S: <ref>]` line:
  - `## Inputs to verify`: values cited to a source document, one entry per value and locator, so equal wages in box 1 and box 3 are two entries. This includes any figure cited to that year's documents in any file you wrote, `CURRENT_STATE.md`, research notes and other years' calculation rows too. Each line holds one figure, one tick box and at most one date. List each as `- [ ] <value> [S: <ref> <locator>]`. Ask the user to check each one against the document at that place. Only after the user confirms it in the conversation, tick it and add the date they confirmed: `- [x] <value> [S: <ref> <locator>] [U: YYYY-MM-DD]`. Never tick an entry or add the date yourself. A READY line with an entry missing, unticked or without its `[U: …]` date is blocked.
  - `## Stated by the user (no document)`: values cited to `00_CONTROL/FACT_REGISTER.md`. The user confirms each one, knowing no document backs it.
  - `## Law and research figures`: values cited to `02_RESEARCH/` or `00_CONTROL/SOURCE_LEDGER.md`, such as a limit or a holiday, so the user sees which law figures the return rests on.

  A value cited to a file that isn't text keeps `— checked for existence only — verify the value yourself` at the end of its line, after the tick and date. A value under the wrong heading is blocked. Without a READY line the list is a to-do list, and unticked entries are fine. If no one can answer (a non-interactive run), leave the entries unticked, don't write READY, and say which values need the user's confirmation.
- **Paths.** Write only to `CURRENT_STATE.md` and inside `00_CONTROL/`, `01_STRATEGY/` (not the seed), `02_RESEARCH/`, `04_LONG_TERM_RECORDS/` and `03_TAX_YEARS/TY_YYYY/WORKING/` with a four-digit year. A write anywhere else is blocked. Spell `CALCULATIONS.md`, `FILING_CHECKLIST.md`, `AMENDMENT_WINDOW.md`, `FACT_REGISTER.md` and `SOURCE_LEDGER.md` exactly; a casing variant is blocked too.

## When a write is blocked

Two kinds of block call for opposite responses.

- **Protected path.** The path guard (`[tax-advisor-guard] protected path:`), the tool's own permission rule, or a recheck line saying `not a path the agent may write` means the file is off limits. That block is deliberate: don't retry it, don't put the content somewhere else to get around it, and don't ask to loosen the guardrail. Stop and tell the user what change you wanted and why.
- **Recheck.** Any other `[tax-advisor-recheck] blocked:` message is about the numbers in your write. Fix what it lists and write again.

A blocked recheck shows `[tax-advisor-recheck] blocked:` followed by one line per problem:

```text
- <path>:<line>: <problem>; <fix>
```

For example, `- 04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md:6: 7,300 tagged C-2020-02:total_carryover_out, which is 5650; write 5650`. Fix exactly what each line lists and write again. If the fix is a new calculation, run the calculator and add the row first. Never work around a block: don't move a number into prose to avoid the check, drop its trace, or ask to turn the check off.

A write can also be blocked by other files. Superseding a row, changing a value in `FACT_REGISTER.md`, `SOURCE_LEDGER.md` or a `02_RESEARCH/` note, or deleting a file others cite rechecks every file that tags or cites it. Their problems are listed under their own paths, and some may be older than your change; a line on the file you wrote names them. Fix those files in the same write, as a multi-file patch. If your tool writes one file at a time, go in three steps: add the new row or value next to the old one, update the files that cite or tag the old one, then supersede or remove the old one. While any year's `FILING_CHECKLIST.md` says READY, such a write rechecks the whole workspace, and a problem in an unrelated file blocks it until you fix that file too.

A `[tax-advisor-mcp-gate]` block means you called an MCP tool other than the four calculator tools. In OpenCode a plugin checks each write; if a block says the recheck could not run, stop and tell the user.
