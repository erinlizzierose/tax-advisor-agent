# Amendment Window: TY_YYYY

Analysis date: YYYY-MM-DD
Research-as-of date: YYYY-MM-DD
Jurisdiction: Federal / State (name)
Return year: YYYY
Canonical year folder: 03_TAX_YEARS/TY_YYYY/

## Facts

Original due date:
Extension status (valid extension filed? what it changed):
Actual filing date:
Deemed filing date:
Source document paths (filing evidence):

## Payments

Record each payment separately (repeat all five fields below for every payment). Actual facts first; the deemed dates are derived from them under the verified rules and stay distinct.

Actual payment date(s):
Payment type(s): withholding / estimated / extension / balance due / other
Payment amount(s):
Payment evidence path(s):
Deemed payment date(s):

## Calculation

Calculator inputs (one `refund_deadline` row in `03_TAX_YEARS/TY_YYYY/WORKING/CALCULATIONS.md`, each input cited in its Sources). Compute that row before you write this file. If it can't be computed yet, leave both deadline lines out and record why under "Missing evidence".
- filing_date: the actual filing date.
- due_date: the statutory due date, the 15th day of the fourth month after the tax year ends (April 15), without extension and not moved by §7503 (§6513(a), (b)(1); Rev. Rul. 2003-41). Use it even when a form shows a later "original due date".
- extended_due_date: the extended due date if a valid extension was filed, or "" if none. A return filed after its last day (the due date, or the extended due date) gives status needs_review, except one filed on the §7503 day (the next day that is not a weekend or a listed holiday), which is on time.
- payments: each payment date, kind withholding, estimated or other. Withholding and estimated tax are deemed paid on the due date whatever date is passed. A 2-year date later than the 3-year date gives status needs_review: the refund is limited to tax paid in the 2 years before the claim (§6511(b)(2)(B)).
- holidays: the legal holidays (including D.C. legal holidays) that could move the filing day or the final day.
- flags: timely_mailing, disaster_postponement, disability, or none. Any flag gives status needs_review and no final date.
- Cite each input. The due date, deemed payment dates and holidays are cited to a 02_RESEARCH/ note that records them with their authority.

Replace each <…> placeholder on the two deadline lines: the date from the row, then the row's tag in square brackets with the output name after a colon. Put one date on each deadline line. When the row's status is needs_review, a line whose date is empty in the row says "needs review" followed by its tag instead of a date. That is always the Refund-claim line, and the Unadjusted line too when its date is empty (a 29 February date). Explain the cause on the line after it, in its own terms: a flag; a late filing (after the §7503 day); "filed before the §7503 day; the lookback needs professional review" for a filing between the last day and the §7503 day, which is not late; or the 2-year limit, where the unadjusted date is not a deadline for the whole refund.

General limitation rule:
Special rule, if applicable:
Unadjusted deadline: <YYYY-MM-DD> <C-YYYY-NN:unadjusted_deadline>
Holiday/weekend adjustment:
Refund-claim deadline: <YYYY-MM-DD> <C-YYYY-NN:final_deadline>
Days remaining as of the analysis date (a plain count of days, no trace):
Lookback conclusion:

## Authority

Authority:
Rules verified for this year (do not rely on memory): refund-claim rule; lookback limits; early-return rule; withholding and estimated-payment deemed dates; weekend and legal-holiday rollover (including D.C. legal holidays); timely mailing; special periods; disaster or combat-zone relief.
Source ledger entries (00_CONTROL/SOURCE_LEDGER.md):

## State

State deadline (one date, cited to its 02_RESEARCH/ note):
Duty to notify the state of a federal change:
State authority:

## Confidence and open items

Confidence: High / Medium / Low
Missing evidence that could change the dates:
Provisional? Y/N
