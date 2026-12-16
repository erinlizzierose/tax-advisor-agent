"""Second-opinion review (2026-12-13): wrong numbers that passed and correct work that was blocked.

Every case is built from the reviewer's reproduced inputs, run against a copy of the sample household."""

import json
import shutil
import unicodedata
from decimal import Decimal
from pathlib import Path

import pytest

import taxcalc_math
import taxcalc_recheck as r

SAMPLE = Path(__file__).resolve().parents[1] / "examples" / "sample-household"
W2 = "03_TAX_YEARS/TY_2025/W2s/W2_Avery.md"
W2_2024 = "03_TAX_YEARS/TY_2024/W2s/W2_Avery.md"
F1040_2024 = "03_TAX_YEARS/TY_2024/Filing/Form_1040_Summary.md"
B_2025 = "03_TAX_YEARS/TY_2025/Investments/1099B_Brightfield.md"
B_2022 = "03_TAX_YEARS/TY_2022/Investments/1099B_Brightfield.md"
F1098 = "03_TAX_YEARS/TY_2024/Real_Estate/1098_Pinecrest.md"
NOTE = "03_TAX_YEARS/TY_2025/WORKING/NOTES.md"
SHEET = "03_TAX_YEARS/TY_2025/WORKING/CALCULATIONS.md"
CHECKLIST = "03_TAX_YEARS/TY_2025/WORKING/FILING_CHECKLIST.md"
CSV = "03_TAX_YEARS/TY_2025/Investments/broker.csv"
TXT = "03_TAX_YEARS/TY_2025/Investments/broker.txt"
SPACED = "03_TAX_YEARS/TY_2025/W2s/Avery W2.txt"
HEADER = "# Calculations\n\n| ID | Purpose | Function | Inputs | Result | Sources | Status |\n|---|---|---|---|---|---|---|\n"
READY = "# Filing checklist\n\nFiling readiness: READY\n\n## Inputs to verify\n\n"


def _tick(value, cite, mark="x", confirmed=True):
    """A READY list entry: '- [x] <value> [S: <cite>] [U: <date>]' once the user has confirmed it."""
    return "- [%s] %s [S: %s]%s\n" % (mark, value, cite, " [U: 2026-12-15]" if confirmed else "")


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "ws"
    shutil.copytree(SAMPLE, root)
    return root


def _put(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _note(root, text, path=NOTE):
    return r.recheck(root, [r.Change(path, "content", content="# Notes\n\n" + text + "\n")])


def _row(row_id, function, inputs, sources, result=None, status="current"):
    if result is None:
        result = taxcalc_math.FUNCTIONS[function](**inputs)
    return "| %s | test | %s | %s | %s | %s | %s |\n" % (
        row_id,
        function,
        json.dumps(inputs, separators=(",", ":")),
        json.dumps(result, separators=(",", ":")),
        "; ".join("%s: %s" % item for item in sources.items()),
        status,
    )


# --- 1. CSV sources: one cited value is one whole cell -------------------------------------------


@pytest.mark.parametrize(
    "csv_text, written, ok",
    [
        ("proceeds,basis\n1500,500\n", "$1,500", True),
        ("proceeds,basis\n1500,500\n", "$1500", True),
        ("proceeds,basis\n1500,500\n", "$500", True),
        ("proceeds,basis\n1500,500\n", "$1,500,500", False),
        ("proceeds,basis\n1500,500\n", "$1500500", False),
        ("symbol,amount\nAAPL,-1500\n", "-1,500", True),
        ("symbol,amount\nAAPL,-1500\n", "$1,500", False),
        ("date,amount\n2025-03-01,1500\n", "$1,500", True),
        ('desc,amount\n"Sale, lot 1","1,500.00"\n', "$1,500", True),
        ('desc,amount\n"Sale, lot 1","$1,500"\n', "$1,500", True),
        ('desc,amount\nfee,"(1,500)"\n', "(1,500)", True),
        ('desc,amount\nfee,"(1,500)"\n', "$1,500", False),
        ('desc,amount\n"Sale, lot 1","1,500.00"\n', "$1", False),
    ],
)
def test_csv_value_must_be_one_whole_cell(ws, csv_text, written, ok):
    _put(ws, CSV, csv_text)
    problems = _note(ws, "Proceeds: %s [S: %s]" % (written, CSV))
    assert (problems == []) is ok, problems
    if not ok:
        assert "not found in " + CSV in problems[0], problems


def test_unparseable_csv_fails_closed(ws):
    _put(ws, CSV, 'proceeds,basis\n"1500,500\n')
    problems = _note(ws, "Proceeds: $1,500 [S: %s]" % CSV)
    assert len(problems) == 1 and "cannot be read as CSV" in problems[0], problems


def _clc_inputs(lt_in="1,500"):
    return {
        "taxable_income": "50000",
        "st_net_before_carryover": "0",
        "lt_net_before_carryover": "0",
        "st_carryover_in": "0",
        "lt_carryover_in": lt_in,
        "limit": "3000",
    }


def test_csv_negative_cell_supports_a_positive_only_for_a_sign_free_input(ws):
    _put(ws, CSV, "item,amount\ntaxable income,50000\nnet,0\ncarryover in,-1500\nlimit,3000\n")
    sources = {key: "[S: %s]" % CSV for key in taxcalc_math.INPUT_SOURCE_KEYS["capital_loss_carryover"]}
    sheet = HEADER + _row("C-2025-01", "capital_loss_carryover", _clc_inputs(), sources)
    assert r.recheck(ws, [r.Change(SHEET, "content", content=sheet)]) == []
    add = HEADER + _row("C-2025-01", "arithmetic", {"op": "add", "operands": ["1,500"]}, {"operands[0]": "[S: %s]" % CSV})
    problems = r.recheck(ws, [r.Change(SHEET, "content", content=add)])
    assert len(problems) == 1 and "operands[0] 1,500 not found in " + CSV in problems[0], problems


# --- 2. Text sources: real thousands grouping, and a sign stays a sign ---------------------------


@pytest.mark.parametrize(
    "source, written",
    [
        ("AAPL,-1500\n", "$1,500"),
        ("total 1500,500\n", "$1,500,500"),
        ("| 1,500 | 500 |\n", "$1,500,500"),
        ("Form W-2 summary\nTotal 9,000.00\n", "$2"),
        ("Vested 2024-03-01\n", "-3"),
    ],
)
def test_text_source_number_forms_that_must_not_match(ws, source, written):
    _put(ws, TXT, source)
    problems = _note(ws, "Value: %s [S: %s]" % (written, TXT))
    assert len(problems) == 1 and "not found in " + TXT in problems[0], problems


@pytest.mark.parametrize("source, written", [("AAPL,-1500\n", "-1,500"), ("AAPL, -1,500.00\n", "$-1,500"), ("total 1,500,500\n", "$1,500,500")])
def test_text_source_number_forms_that_match(ws, source, written):
    _put(ws, TXT, source)
    assert _note(ws, "Value: %s [S: %s]" % (written, TXT)) == []


# --- 3. Box and line locators ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Wages: $132,000 [S: %s box 1]" % W2,
        "Withheld: $20,000 [S: %s box 2]" % W2,
        "Taxable income: 188,800 [S: %s Form 1040 line 15]" % F1040_2024,
        "Carryover in: (5,000) [S: %s Schedule D line 14]" % F1040_2024,
        "Proceeds: 16,000.00 [S: %s Northwind row box 1d]" % B_2025,
        "Basis: 0.00 [S: %s Northwind row box 1e]" % B_2025,
        "RSU income: 15,000.00 [S: %s RSU income note]" % W2_2024,
        "Points: 3,000.00 [S: %s box 6]" % F1098,
        "Short-term: 0 [S: %s box 4]" % B_2022,
        "Wages: $132,000 [S: %s page 1]" % W2,
    ],
)
def test_locators_accept_the_value_where_the_source_shows_it(ws, text):
    assert _note(ws, text) == []


@pytest.mark.parametrize("text", ["Wages: $2025 [S: %s box 1]" % W2, "Wages: $2025 [S: %s]" % W2])
def test_a_title_year_never_supports_a_dollar_amount(ws, text):
    problems = _note(ws, text)
    assert len(problems) == 1 and "not found in " in problems[0], problems


# Round 6: the locator is a pointer for the user. The machine check is document occurrence, and the
# field check is the user's dated tick on the READY list.
SIDE_BY_SIDE = "# Form W-2\n\n| 1 Wages, tips, other compensation | 132,000.00 | 2 Federal income tax withheld | 20,000.00 |\n"


@pytest.mark.parametrize("value", ["$20,000", "$132,000"])
def test_side_by_side_w2_row_is_document_occurrence_only(ws, value):
    _put(ws, TXT, SIDE_BY_SIDE)
    assert _note(ws, "Wages: %s [S: %s W-2 box 1]" % (value, TXT)) == []


@pytest.mark.parametrize(
    "text",
    [
        "Wages: $132,000 [S: %s box 9]" % W2,
        "Income: 188,800 [S: %s Form 1040-X line 99]" % F1040_2024,
        "Proceeds: 5,000.00 [S: %s box 1d]" % B_2025,
    ],
)
def test_a_locator_that_cannot_be_found_never_blocks_on_its_own(ws, text):
    assert _note(ws, text) == []


# --- 4. Money notation ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Loss: $-500", "Loss: $ -500", "Wages: USD 12345", "Wages: 12345 USD", "Wages: 12345 dollars", "Wages: US$12345"],
)
def test_currency_notation_is_money(ws, text):
    problems = _note(ws, text)
    assert len(problems) == 1 and "has no calculation tag or source citation" in problems[0], problems


def test_signed_dollar_amount_can_be_cited(ws):
    _put(ws, TXT, "Loss -500.00\n")
    assert _note(ws, "Loss: $-500 [S: %s]" % TXT) == []


@pytest.mark.parametrize("text", ["Treas. Reg. 1.83-4", "Schedule D line 16 [S: %s]" % W2, "box 12 [S: %s]" % W2])
def test_section_and_locator_exemptions_still_hold(ws, text):
    assert _note(ws, text) == []


# --- 5. A tagged row is recomputed from the current workspace -------------------------------------

SUB = {"op": "subtract", "operands": ["132,000", "20,000"]}
SUB_SOURCES = {"operands[0]": "[S: %s box 1]" % W2, "operands[1]": "[S: %s box 2]" % W2}


def test_note_tagging_a_row_edited_outside_the_hook_blocks(ws):
    good = HEADER + _row("C-2025-01", "arithmetic", SUB, SUB_SOURCES)
    assert r.recheck(ws, [r.Change(SHEET, "content", content=good)]) == []
    _put(ws, SHEET, HEADER + _row("C-2025-01", "arithmetic", SUB, SUB_SOURCES, result={"result": "999000"}))
    problems = _note(ws, "Net: $999,000 [C-2025-01]")
    assert problems and all(p.startswith(NOTE + ":3: ") for p in problems), problems
    assert "recomputes to 112000" in problems[0], problems
    _put(ws, SHEET, good)
    assert _note(ws, "Net: $112,000 [C-2025-01]") == []


def test_tag_to_a_row_resting_on_an_edited_row_blocks(ws):
    bad = _row("C-2025-01", "arithmetic", SUB, SUB_SOURCES, result={"result": "999000"})
    later = _row("C-2025-02", "arithmetic", {"op": "add", "operands": ["999000"]}, {"operands[0]": "[C-2025-01]"})
    _put(ws, SHEET, HEADER + bad + later)
    problems = _note(ws, "Net: $999,000 [C-2025-02]")
    assert problems and "C-2025-01" in problems[0] and "recomputes to 112000" in problems[0], problems


def test_tag_to_a_row_whose_source_changed_blocks(ws):
    _put(ws, SHEET, HEADER + _row("C-2025-01", "arithmetic", SUB, SUB_SOURCES))
    (ws / W2).write_text((ws / W2).read_text(encoding="utf-8").replace("20,000.00", "21,000.00"), encoding="utf-8")
    problems = _note(ws, "Net: $112,000 [C-2025-01]")
    assert problems and "20,000 not found in " + W2 in problems[0], problems


# --- 6. READY checklists stay true ----------------------------------------------------------------


def test_new_cited_value_while_ready_blocks_until_listed(ws):
    _put(ws, CHECKLIST, READY)
    wages = "Wages: $132,000 [S: %s box 1]" % W2
    problems = _note(ws, wages)
    assert any(p.startswith(CHECKLIST + ":") and "$132,000" in p for p in problems), problems
    assert any(p.startswith(NOTE + ":0: a READY filing checklist") for p in problems), problems
    _put(ws, CHECKLIST, READY + _tick("$132,000", "%s box 1" % W2))
    assert _note(ws, wages) == []


def test_long_term_record_write_while_ready_reruns_readiness(ws):
    _put(ws, CHECKLIST, READY)
    problems = _note(ws, "Wages: $132,000 [S: %s box 1]" % W2, path="04_LONG_TERM_RECORDS/NOTES.md")
    assert any(p.startswith(CHECKLIST + ":") for p in problems), problems


def test_value_cited_on_the_checklist_itself_must_be_listed(ws):
    text = READY.replace("## Inputs to verify", "Wages: $132,000 [S: %s box 1]\n\n## Inputs to verify" % W2)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=text)])
    assert len(problems) == 1 and "$132,000" in problems[0] and "is not under ## Inputs to verify" in problems[0], problems
    listed = text + _tick("$132,000", "%s box 1" % W2)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []


# --- 7. Quoted paths with spaces ------------------------------------------------------------------


def test_quoted_path_with_spaces(ws):
    _put(ws, SPACED, "box 1: 132000 wages\n")
    assert _note(ws, 'Wages: $132,000 [S: "%s" box 1]' % SPACED) == []
    assert _note(ws, 'Wages: $132,000 [S: "%s"]' % SPACED) == []
    problems = _note(ws, 'Wages: $130,000 [S: "%s" box 1]' % SPACED)
    assert len(problems) == 1 and "not found in " + SPACED in problems[0], problems
    problems = _note(ws, "Wages: $132,000 [S: %s box 1]" % SPACED)
    assert len(problems) == 1 and "does not exist" in problems[0], problems


def test_quoted_path_in_a_sources_column_and_readiness_list(ws):
    _put(ws, SPACED, "box 1: 132000 wages\nbox 2: 20000 withheld\n")
    sources = {"operands[0]": '[S: "%s" box 1]' % SPACED, "operands[1]": '[S: "%s" box 2]' % SPACED}
    sheet = HEADER + _row("C-2025-01", "arithmetic", SUB, sources)
    assert r.recheck(ws, [r.Change(SHEET, "content", content=sheet)]) == []
    _put(ws, SHEET, sheet)
    listed = READY + _tick("132,000", '"%s" box 1' % SPACED) + _tick("20,000", '"%s" box 2' % SPACED)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + _tick("132,000", '"%s" box 1' % SPACED))])
    assert len(problems) == 1 and "20,000" in problems[0], problems


def test_quoted_path_dependency_scan(ws):
    research = "02_RESEARCH/limit note.md"
    _put(ws, research, "The limit is 3,000 [S: https://www.irs.gov/taxtopics/tc409].\n")
    _put(ws, "00_CONTROL/NOTES.md", 'Limit 3,000 [S: "%s"]\n' % research)
    problems = r.recheck(ws, [r.Change(research, "delete")])
    assert any(p.startswith(research + ":0: files that cite or tag this file") for p in problems), problems


# --- 8. Old untraced amounts say they predate the edit --------------------------------------------


def test_old_untraced_amount_says_it_predates_this_edit(ws):
    _put(ws, "00_CONTROL/NOTES.md", "# Notes\n\nWe paid $1,500 last year.\n")
    change = r.Change("00_CONTROL/NOTES.md", "replace", old="# Notes", new="# Notes (kept)")
    problems = r.recheck(ws, [change])
    assert len(problems) == 1 and "was already in this file before this edit" in problems[0], problems
    assert "dated note" in problems[0], problems
    fresh = r.Change("00_CONTROL/NOTES.md", "replace", old="# Notes", new="# Notes\n\nNew fee $90")
    problems = r.recheck(ws, [fresh])
    assert any("$90 has no calculation tag" in p and "before this edit" not in p for p in problems), problems


# === Re-review of the fix (2026-12-13) ===========================================================

# --- R2. READY checks never skip on a read error --------------------------------------------------


def test_ready_year_listing_error_blocks(ws, monkeypatch):
    _put(ws, CHECKLIST, READY)
    real = r.os.listdir

    def broken(path):
        if str(path).endswith("03_TAX_YEARS"):
            raise PermissionError("denied")
        return real(path)

    monkeypatch.setattr(r.os, "listdir", broken)
    problems = _note(ws, "Wages: $132,000 [S: %s box 1]" % W2, path="04_LONG_TERM_RECORDS/record.md")
    assert any("03_TAX_YEARS" in p and "cannot be read" in p for p in problems), problems


def test_ready_list_rerun_reports_an_unreadable_working_file(ws):
    _put(ws, CHECKLIST, READY)
    (ws / "03_TAX_YEARS/TY_2025/WORKING/OLD.md").write_bytes(b"\xff\xfe")
    problems = _note(ws, "Plain words.")
    assert any(p.startswith("03_TAX_YEARS/TY_2025/WORKING/OLD.md:") for p in problems), problems


# --- R3. READY coverage keys on the field, and only list entries are exempt -----------------------


def test_same_value_from_two_boxes_needs_two_entries(ws):
    head = READY.replace(
        "## Inputs to verify",
        "Wages: $132,000 [S: %s box 1]\nSS wages: $132,000 [S: %s box 3]\n\n## Inputs to verify" % (W2, W2),
    )
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=head + _tick("$132,000", "%s box 1" % W2))])
    assert len(problems) == 1 and "box 3" in problems[0], problems
    both = head + _tick("$132,000", "%s box 1" % W2) + _tick("$132,000", "%s box 3" % W2)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=both)]) == []


def test_cited_value_inside_a_list_section_that_is_not_an_entry_must_be_listed(ws):
    text = READY + "### Filing summary\n\nWages: $132,000 [S: %s box 1]\n" % W2
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=text)])
    assert len(problems) == 1 and "$132,000" in problems[0], problems
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=text + _tick("$132,000", "%s box 1" % W2))]) == []


# --- R4/R5. Currency whitespace, and "in 2025 dollars" --------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Wages: USD  12345", "Wages: $  500", "Wages: USD\u00a012345", "Wages: 12345\u00a0dollars", "Wages: 12345  USD", "Fee: $\t\t75"],
)
def test_currency_with_extra_or_nonbreaking_space_is_money(ws, text):
    problems = _note(ws, text)
    # Round 13: a no-break space next to an amount now blocks it as unreadable instead.
    assert len(problems) == 1 and ("has no calculation tag" in problems[0] or "next to NO-BREAK SPACE" in problems[0]), problems


@pytest.mark.parametrize(
    "text", ["Costs are shown in 2025 dollars.", "Projected in constant 2024 dollars", "at real 2025 dollars", "in nominal 2023 dollars"]
)
def test_a_year_of_dollars_is_not_an_amount(ws, text):
    assert _note(ws, text) == []


@pytest.mark.parametrize("text", ["Wages: 12345 dollars", "Bonus: 2025 dollars", "Paid in 12345 dollars"])
def test_dollar_amounts_still_need_a_trace(ws, text):
    assert len(_note(ws, text)) == 1


# --- R6. Deep chains, malformed quotes, CSV details ------------------------------------------------


def test_a_deep_calculation_chain_does_not_crash(ws):
    _put(ws, TXT, "Opening 1\n")
    rows = [_row("C-2025-01", "arithmetic", {"op": "add", "operands": ["1"]}, {"operands[0]": "[S: %s]" % TXT})]
    for number in range(2, 401):
        rows.append(_row("C-2025-%02d" % number, "arithmetic", {"op": "add", "operands": ["1"]}, {"operands[0]": "[C-2025-%02d]" % (number - 1)}))
    _put(ws, SHEET, HEADER + "".join(rows))
    assert _note(ws, "Total 1.00 [C-2025-400]") == []
    assert r.recheck(ws, [r.Change(SHEET, "check")]) == []


@pytest.mark.parametrize("cite", ['[S: "%s box 1]' % SPACED, '[S: "03_TAX_YEARS/TY_2025/W2s/A "B" W2.txt"]'])
def test_malformed_quoted_citation_says_so(ws, cite):
    problems = _note(ws, "Wages: $132,000 %s" % cite)
    assert len(problems) == 1 and "malformed quoted citation" in problems[0], problems


def test_csv_byte_order_mark_is_ignored(ws):
    _put(ws, CSV, "\ufeff1d Proceeds,1e Cost basis\n1500,200\n")
    assert _note(ws, "Proceeds: $1,500 [S: %s box 1d]" % CSV) == []


def test_csv_ragged_row_is_a_problem(ws):
    _put(ws, CSV, "proceeds,basis\n1500,500,700\n")
    problems = _note(ws, "Fee: $700 [S: %s]" % CSV)
    assert len(problems) == 1 and "more cells than the header" in problems[0], problems


# === Re-review of round 2 (2026-12-13) ===========================================================

SCHED_D_TABLE = "| Line | Description | Amount |\n|---|---|---|\n| 21 | Smaller of the loss or 3,000 | (750) |\n"


@pytest.mark.parametrize(
    "source, text",
    [
        (None, "Filed loss: (3,000) [S: %s Schedule D line 21]" % F1040_2024),
        (SCHED_D_TABLE, "Filed loss: $-750 [S: %s line 21]" % TXT),
        ("| 21 | limit 3,000 | (750) |\n", "Filed loss: (750) [S: %s line 21]" % TXT),
    ],
)
def test_the_value_cell_still_satisfies_a_box_or_line(ws, source, text):
    if source is not None:
        _put(ws, TXT, source)
    assert _note(ws, text) == []


def test_ready_rerun_blocks_on_an_unparsable_existing_sheet(ws):
    _put(ws, CHECKLIST, READY)
    _put(ws, SHEET, "Calculation sheet from backup; table missing.\n")
    problems = _note(ws, "Ordinary status update.")
    assert any(p.startswith(SHEET + ":") for p in problems), problems


@pytest.mark.parametrize(
    "csv_text, written, needle",
    [("2025,2024\n", "$2025", "not found"), ("1500,500\n", "$1500", "header row"), ("proceeds,basis\n", "$1", "not found")],
)
def test_csv_header_cells_never_support_an_amount(ws, csv_text, written, needle):
    _put(ws, CSV, csv_text)
    problems = _note(ws, "Value: %s [S: %s]" % (written, CSV))
    assert len(problems) == 1 and needle in problems[0], problems


def test_csv_with_year_headers_reads_its_data_rows(ws):
    _put(ws, CSV, "2025,2024\n1500,1400\n")
    assert _note(ws, "Proceeds: $1,500 [S: %s]" % CSV) == []
    assert len(_note(ws, "Proceeds: $2,024 [S: %s]" % CSV)) == 1


# === Re-review of round 3: one fail-closed rule for box and line citations ======================


@pytest.mark.parametrize(
    "text",
    [
        "Taxable income: $188,800 [S: %s Form 1040 line 15]" % F1040_2024,
        "Net long-term loss: (6,000) [S: %s Schedule D line 15]" % F1040_2024,
        "Withheld: 35,000 [S: %s line 25a]" % F1040_2024,
        "Proceeds: 16,000.00 [S: %s RSU shares row, box 1d]" % B_2025,
        "Proceeds: 4,500.00 [S: %s Sample Index Fund row box 1d]" % B_2025,
    ],
)
def test_a_named_form_or_row_resolves_the_line(ws, text):
    assert _note(ws, text) == []


@pytest.mark.parametrize(
    "source, text, needle",
    [
        ("Line 21: (750) [1]\n", "Filed loss: $1 [S: %s line 21]", "not found"),
        ("Line 21 (750) *1\n", "Filed loss: $1 [S: %s line 21]", "not found"),
        ("Line 21: 2024-03-01\n", "Filed: $2,024 [S: %s line 21]", "not found"),
        ("Vested March 1, 2024\n", "Day: $1 [S: %s]", "not found"),
        ("Line 4: 12.5%\n", "Rate: $12.50 [S: %s line 4]", "not found"),
        ("Line 9: §1211\n", "Limit: $1211 [S: %s line 9]", "not found"),
        ("Per sec. 3.01 of the notice\n", "Fee: $3.01 [S: %s]", "not found"),
    ],
)
def test_non_value_numbers_never_support_an_amount(ws, source, text, needle):
    _put(ws, TXT, source)
    problems = _note(ws, text % TXT)
    assert len(problems) == 1 and needle in problems[0], problems


@pytest.mark.parametrize(
    "source, text",
    [
        ("Line 21: (750); annual limit: 3,000\n", "Filed loss: $-750 [S: %s line 21]"),
        ("Line 21: (750) [1]\n", "Filed loss: (750) [S: %s line 21]"),
        ("Line 21: 2024-03-01\n", "Filed: 2024-03-01 [S: %s line 21]"),
        ("| Box | Value |\n|---|---|\n| 1 | 500 |\n| 1 | 500 |\n", "Wages: $500 [S: %s box 1]"),
        ("| Box | Value |\n|---|---|\n| 1 | 500 [1] |\n", "Wages: $500 [S: %s box 1]"),
    ],
)
def test_the_single_unambiguous_value_passes(ws, source, text):
    _put(ws, TXT, source)
    assert _note(ws, text % TXT) == []


def test_readiness_entry_must_carry_the_same_locator(ws):
    head = READY.replace(
        "## Inputs to verify", "Income: $188,800 [S: %s Form 1040 line 15]\n\n## Inputs to verify" % F1040_2024
    )
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=head + _tick("$188,800", "%s line 99" % F1040_2024))])
    assert any("Form 1040 line 15" in p for p in problems), problems
    listed = head + _tick("$188,800", "%s Form 1040 line 15" % F1040_2024)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []


@pytest.mark.parametrize(
    "source, text",
    [
        ("# Form 1099-DIV\n\nBox 1: 500\n", "Dividends: $500 [S: %s Form 1099-DIV box 1]"),
        ("# Form 1040-X\n\nLine 15: 188800\n", "Taxable income: $188800 [S: %s Form 1040-X line 15]"),
        ("Line 21 = 750\n", "Filed loss: $750 [S: %s line 21]"),
        ("Line 21: 750 (25%%)\n", "Filed loss: $750 [S: %s line 21]"),
    ],
)
def test_the_exact_form_and_an_explicit_value_pass(ws, source, text):
    _put(ws, TXT, source)
    assert _note(ws, text % TXT) == []


# === Round 6: document occurrence plus the user's dated tick ======================================


def test_side_by_side_w2_ready_needs_a_ticked_dated_entry_for_each_value(ws):
    cite = "%s W-2 box 1" % TXT
    _put(ws, TXT, SIDE_BY_SIDE)
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s]\nWithheld: $20,000 [S: %s]\n" % (cite, cite))
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY)])
    assert any("$132,000" in p for p in problems) and any("$20,000" in p for p in problems), problems
    one = READY + _tick("$132,000", cite)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=one)])
    assert len(problems) == 1 and "$20,000" in problems[0] and "confirm" in problems[0], problems
    both = one + _tick("$20,000", cite)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=both)]) == []


@pytest.mark.parametrize(
    "entry, needle",
    [
        (_tick("$132,000", "%s box 1" % W2, mark=" "), "not ticked"),
        (_tick("$132,000", "%s box 1" % W2, confirmed=False), "[U: YYYY-MM-DD]"),
    ],
)
def test_ready_blocks_an_unticked_or_unconfirmed_entry(ws, entry, needle):
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s box 1]\n" % W2)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + entry)])
    assert len(problems) == 1 and needle in problems[0] and "ask the user" in problems[0], problems


def test_an_unticked_list_without_ready_is_a_to_do_list(ws):
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s box 1]\n" % W2)
    text = READY.replace("READY", "NOT READY") + _tick("$132,000", "%s box 1" % W2, mark=" ", confirmed=False)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=text)]) == []


def test_existence_only_entry_needs_the_tick_the_date_and_the_note(ws):
    pdf = "03_TAX_YEARS/TY_2025/W2s/w2.pdf"
    (ws / pdf).write_bytes(b"%PDF\xff\xfe")
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s box 1]\n" % pdf)
    note = " — checked for existence only — verify the value yourself"
    bare = READY + _tick("$132,000", "%s box 1" % pdf)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=bare)])
    assert len(problems) == 1 and "existence" in problems[0], problems
    marked = READY + _tick("$132,000", "%s box 1" % pdf).rstrip("\n") + note + "\n"
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=marked)]) == []


# === Round 7: the document-level design keeps its own promises ===================================


@pytest.mark.parametrize(
    "entry, needle",
    [
        (_tick("$132,000", "%s box 1" % W2, mark=" ", confirmed=False), "not ticked"),
        (_tick("$132,000", "%s box 1" % W2, confirmed=False), "[U: YYYY-MM-DD]"),
    ],
)
def test_ready_checks_every_entry_even_one_no_other_file_repeats(ws, entry, needle):
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + entry)])
    assert len(problems) == 1 and needle in problems[0], problems


@pytest.mark.parametrize(
    "line",
    [
        "- [x] $132,000 [S: %s box 1] [U: 2026-12-15]; still pending: [ ] $20,000 [S: %s box 2]\n" % (W2, W2),
        "- [x] $132,000 [S: %s box 1] [U: 2026-12-15] $20,000 [S: %s box 2] [U: 2026-12-15]\n" % (W2, W2),
        "- [x] [x] $132,000 [S: %s box 1] [U: 2026-12-15]\n" % W2,
        "- [x] $132,000 [S: %s box 1] [U: 2026-12-15] [U: 2026-12-16]\n" % W2,
    ],
)
def test_one_figure_one_tick_one_date_per_line(ws, line):
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s box 1]\nWithheld: $20,000 [S: %s box 2]\n" % (W2, W2))
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + line)])
    assert any("one figure per line" in p for p in problems), problems


@pytest.mark.parametrize("source", ["Net loss: - 1,500.00\n", "Net loss: ( 1,500.00 )\n", "Net loss: \u2212  1,500\n", "Net loss: (1,500.00 )\n"])
def test_a_spaced_sign_in_a_source_is_still_a_sign(ws, source):
    _put(ws, TXT, source)
    assert _note(ws, "Loss: -1,500 [S: %s]" % TXT) == []
    problems = _note(ws, "Loss: $1,500 [S: %s]" % TXT)
    assert len(problems) == 1 and "not found in" in problems[0], problems


def test_an_ambiguous_sign_in_a_source_matches_neither_reading(ws):
    _put(ws, TXT, "Total 5,000 - 1,500\n")
    for written in ("$1,500", "-1,500"):
        problems = _note(ws, "Part: %s [S: %s]" % (written, TXT))
        assert len(problems) == 1 and "not found in" in problems[0], (written, problems)


@pytest.mark.parametrize("text", ["Net loss: - 1,500 [S: %s]", "Net loss: ( 1,500 ) [S: %s]"])
def test_a_spaced_sign_in_written_prose_is_ambiguous(ws, text):
    _put(ws, TXT, "Net loss: -1,500\n")
    problems = _note(ws, text % TXT)
    assert len(problems) == 1 and "sign" in problems[0], problems


def test_a_bullet_before_an_amount_is_not_a_sign(ws):
    _put(ws, TXT, "Wages 1,500\n")
    assert r.recheck(ws, [r.Change(NOTE, "content", content="# Notes\n\n- 1,500 [S: %s]\n" % TXT)]) == []


@pytest.mark.parametrize(
    "source, written",
    [
        ("Shares acquired on 03/14/2025.\n", "$14"),
        ("Shares acquired on 03/14/2025.\n", "$3"),
        ("Shares acquired on 3/14/25.\n", "$25"),
        ("Shares acquired on 2025/03/14.\n", "$14"),
        ("Tax withheld at 7.5 percent.\n", "$7.50"),
        ("Tax withheld at 7.5 pct.\n", "$7.50"),
    ],
)
def test_numeric_dates_and_percent_words_never_supply_amounts(ws, source, written):
    _put(ws, TXT, source)
    problems = _note(ws, "Value: %s [S: %s]" % (written, TXT))
    assert len(problems) == 1 and "not found in" in problems[0], problems


def test_money_next_to_non_money_still_passes(ws):
    _put(ws, TXT, "Fee $7.50 on 03/14/2025 at 7.5 percent.\n")
    assert _note(ws, "Fee: $7.50 [S: %s]" % TXT) == []


@pytest.mark.parametrize(
    "csv_text, written",
    [
        ("tax year,amount\n2025,1500\n", "$2,025"),
        ("ty,amount\n2025,1500\n", "$2025"),
        ("date acquired,proceeds\n2025,1500\n", "$2,025"),
    ],
)
def test_csv_year_cells_never_supply_amounts(ws, csv_text, written):
    _put(ws, CSV, csv_text)
    problems = _note(ws, "Value: %s [S: %s]" % (written, CSV))
    assert len(problems) == 1 and "not found in" in problems[0], problems
    assert _note(ws, "Proceeds: $1,500 [S: %s]" % CSV) == []


def test_csv_date_citation_needs_the_whole_cell(ws):
    _put(ws, CSV, 'note,date\n"closed 2025-03-01, corrected",missing\n')
    assert len(_note(ws, "Closed 2025-03-01 [S: %s]" % CSV)) == 1
    _put(ws, CSV, "note,date\nclosed,2025-03-01\n")
    assert _note(ws, "Closed 2025-03-01 [S: %s]" % CSV) == []


def test_ready_scope_includes_any_agent_file_citing_the_year(ws):
    _put(ws, "CURRENT_STATE.md", "# State\n\nTY2025 wages: $132,000 [S: %s box 1]\n" % W2)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY)])
    assert len(problems) == 1 and "$132,000" in problems[0] and "CURRENT_STATE.md" in problems[0], problems
    _put(ws, CHECKLIST, READY + _tick("$132,000", "%s box 1" % W2))
    problems = r.recheck(ws, [r.Change("CURRENT_STATE.md", "content", content="# State\n\nWithheld: $20,000 [S: %s box 2]\n" % W2)])
    assert any(p.startswith(CHECKLIST + ":") and "$20,000" in p for p in problems), problems


# === Round 8: trailing signs and cross-year calculation inputs ===================================


@pytest.mark.parametrize(
    "source", ["Net loss: 1,500.00-\n", "Net loss: 1,500.00 -\n", "| Net loss | 1,500.00- |\n", "Net loss: 1,500.00-; carried\n"]
)
def test_a_trailing_minus_in_a_source_is_negative(ws, source):
    _put(ws, TXT, source)
    assert _note(ws, "Loss: -1,500 [S: %s]" % TXT) == []
    problems = _note(ws, "Loss: $1500 [S: %s]" % TXT)
    assert len(problems) == 1 and "not found in" in problems[0], problems


@pytest.mark.parametrize(
    "source",
    [
        "Balance 1,500.00 CR\n",
        "Balance 1,500.00 DR\n",
        "Balance 1,500.00+\n",
        "Balance 1,500.00-net\n",
        "Balance -1,500.00-\n",
        "Balance <1,500.00>\n",
    ],
)
def test_an_unrecognized_trailing_sign_matches_neither_reading(ws, source):
    _put(ws, TXT, source)
    for written in ("$1,500", "-1,500"):
        problems = _note(ws, "Balance: %s [S: %s]" % (written, TXT))
        assert len(problems) == 1 and "not found in" in problems[0], (written, problems)


def test_ranges_and_dates_are_not_trailing_signs(ws):
    _put(ws, TXT, "Range 1,000-1,500\nPaid 2025-03-01 1,200\n")
    assert _note(ws, "Low: $1,000 [S: %s]" % TXT) == []
    assert _note(ws, "Paid: $1,200 [S: %s]" % TXT) == []
    for written in ("-1,000", "-1"):
        assert len(_note(ws, "Value: %s [S: %s]" % (written, TXT))) == 1, written


@pytest.mark.parametrize("text", ["Loss: $1,500- [S: %s]", "Loss: 1,500.00 CR [S: %s]"])
def test_a_trailing_sign_in_written_prose_is_ambiguous(ws, text):
    _put(ws, TXT, "Net loss: -1,500\n")
    problems = _note(ws, text % TXT)
    assert len(problems) == 1 and "sign" in problems[0], problems


# === Round 9: a sign marker binds across currency markers, and only across them =================


@pytest.mark.parametrize(
    "source",
    [
        "Net loss: (USD 1,500.00)\n",
        "Net loss: -USD 1,500\n",
        "Net loss: USD -1,500\n",
        "Net loss: (1,500.00 USD)\n",
        "Net loss: 1,500.00 USD-\n",
        "Net loss: ( US$ 1,500.00 )\n",
        "Net loss: (USD$1,500.00)\n",
        "Net loss: ($1,500.00)\n",
    ],
)
def test_a_sign_across_currency_markers_is_a_sign(ws, source):
    _put(ws, TXT, source)
    assert _note(ws, "Loss: $-1500 [S: %s]" % TXT) == []
    problems = _note(ws, "Loss: $1500 [S: %s]" % TXT)
    assert len(problems) == 1 and "not found in" in problems[0], problems


@pytest.mark.parametrize(
    "source", ["Net loss: (about 1,500.00)\n", "Net loss: (1,500.00 net)\n", "Net loss: (USD approx 1,500.00)\n", "Net loss: <USD 1,500.00>\n"]
)
def test_other_text_inside_a_sign_marker_matches_neither_reading(ws, source):
    _put(ws, TXT, source)
    for written in ("$1500", "$-1500"):
        problems = _note(ws, "Loss: %s [S: %s]" % (written, TXT))
        assert len(problems) == 1 and "not found in" in problems[0], (written, problems)


@pytest.mark.parametrize("source", ["Wages USD 1,500.00\n", "Wages (see note) 1,500.00\n"])
def test_unsigned_amounts_near_markers_stay_positive(ws, source):
    _put(ws, TXT, source)
    assert _note(ws, "Wages: $1,500 [S: %s]" % TXT) == []


@pytest.mark.parametrize("written", ["Loss: (USD 1,500) [S: %s]", "Loss: (1,500 USD) [S: %s]", "Loss: 1,500 USD- [S: %s]"])
def test_written_prose_never_reads_a_marked_loss_as_positive(ws, written):
    _put(ws, TXT, "Gain 1,500\n")  # only the positive figure exists
    assert len(_note(ws, written % TXT)) == 1


def test_written_prose_reads_usd_in_parentheses_as_negative(ws):
    _put(ws, TXT, "Net loss: -1,500\n")
    assert _note(ws, "Loss: (USD 1,500) [S: %s]" % TXT) == []


# === Round 10: an amount in another currency never supports a dollar figure ===================


FOREIGN = [
    "-\u20ac1,500.00",
    "\u2212EUR\u00a01,500.00",
    "\u20ac1,500",
    "1,500 EUR",
    "(GBP 1,500)",
    "C$1,500",
    "1,500.00\u20ac",
    "\u20b91,500",
    "-\u00a31,500",
]


@pytest.mark.parametrize("amount", FOREIGN + ["-XYZ 1,500", "1,500 XYZ-"])
def test_a_foreign_or_unknown_currency_in_a_source_matches_neither_sign(ws, amount):
    _put(ws, TXT, "Net: %s\n" % amount)
    for written in ("$1500", "$-1500"):
        problems = _note(ws, "Net: %s [S: %s]" % (written, TXT))
        assert len(problems) == 1 and "not found in" in problems[0], (written, problems)


@pytest.mark.parametrize(
    "amount, good, bad",
    [("-$1,500", "$-1500", "$1500"), ("(USD 1,500.00)", "$-1500", "$1500"), ("USD 1,500", "$1500", "$-1500"), ("$1,500", "$1500", "$-1500")],
)
def test_dollar_markers_still_carry_the_sign(ws, amount, good, bad):
    _put(ws, TXT, "Net: %s\n" % amount)
    assert _note(ws, "Net: %s [S: %s]" % (good, TXT)) == []
    assert len(_note(ws, "Net: %s [S: %s]" % (bad, TXT))) == 1


@pytest.mark.parametrize(
    "source, written",
    [
        ("W-2 BOX 1 132,000\n", "$132,000"),
        ("FMV 150.00\n", "$150.00"),
        ("TY 2025 total 1,500\n", "$1,500"),
        ("Form 1040-SR 1,500\n", "$1,500"),
        ("AUDIT FEE 1,500\n", "$1,500"),
    ],
)
def test_uppercase_words_are_not_currency_codes(ws, source, written):
    _put(ws, TXT, source)
    assert _note(ws, "Value: %s [S: %s]" % (written, TXT)) == []


@pytest.mark.parametrize("cell", ["\u20ac1,500", "1,500 EUR", "-\u20ac1,500", "(GBP 1,500)", "C$1,500"])
def test_a_foreign_csv_cell_matches_neither_sign(ws, cell):
    _put(ws, CSV, 'item,amount\nnet,"%s"\n' % cell)
    for written in ("$1500", "$-1500"):
        assert len(_note(ws, "Net: %s [S: %s]" % (written, CSV))) == 1, written


@pytest.mark.parametrize("amount", FOREIGN)
def test_written_prose_in_another_currency_blocks(ws, amount):
    _put(ws, TXT, "Gain 1,500\nLoss -1,500\n")
    problems = _note(ws, "Net: %s [S: %s]" % (amount, TXT))
    assert len(problems) == 1 and "US dollars" in problems[0], problems


def test_written_prose_with_an_unknown_code_after_a_sign_blocks(ws):
    _put(ws, TXT, "Gain 1,500\n")
    problems = _note(ws, "Net: -XYZ 1,500 [S: %s]" % TXT)
    assert len(problems) == 1 and "sign" in problems[0], problems


# === Round 11: one token per amount, every sign and currency order ===============================


def _signed_notations():
    """Every order of {leading, trailing, enclosing sign} x {currency before, after the digits} x {inside,
    outside the sign} x {USD, $, €, EUR}, as (notation, currency)."""
    out = {}
    for cur in ("USD", "$", "\u20ac", "EUR"):
        gap = " " if cur.isalpha() else ""
        before, after = cur + gap, gap + cur
        digits = "1,500.00"
        forms = [
            "-" + before + digits,  # leading sign, currency inside
            before + "-" + digits,  # leading sign, currency outside
            "-" + digits + after,  # leading sign, currency after
            before + digits + "-",  # trailing sign, currency before
            digits + after + "-",  # trailing sign, currency inside
            digits + "-" + (" " + cur if cur.isalpha() else cur),  # trailing sign, currency outside
            "(" + before + digits + ")",  # enclosing, currency inside before
            before + "(" + digits + ")",  # enclosing, currency outside before
            "(" + digits + after + ")",  # enclosing, currency inside after
            "(" + digits + ")" + after,  # enclosing, currency outside after
        ]
        for form in forms:
            out[form] = cur
    return sorted(out.items())


SIGNED = _signed_notations()
_USD = ("USD", "$")


@pytest.mark.parametrize("notation, cur", SIGNED)
def test_every_signed_order_in_a_text_source(ws, notation, cur):
    _put(ws, TXT, "Amount: %s\n" % notation)
    negative, positive = _note(ws, "Net: $-1500 [S: %s]" % TXT), _note(ws, "Net: $1500 [S: %s]" % TXT)
    assert len(positive) == 1, (notation, positive)
    assert (negative == []) == (cur in _USD), (notation, negative)


@pytest.mark.parametrize("notation, cur", SIGNED)
def test_every_signed_order_in_a_csv_cell(ws, notation, cur):
    _put(ws, CSV, 'item,amount\nnet,"%s"\n' % notation)
    negative, positive = _note(ws, "Net: $-1500 [S: %s]" % CSV), _note(ws, "Net: $1500 [S: %s]" % CSV)
    assert len(positive) == 1, (notation, positive)
    assert (negative == []) == (cur in _USD), (notation, negative)


@pytest.mark.parametrize("notation, cur", SIGNED)
def test_every_signed_order_in_written_prose(ws, notation, cur):
    _put(ws, TXT, "Gain 1,500.00\n")  # only the positive figure exists
    problems = _note(ws, "Net: %s [S: %s]" % (notation, TXT))
    assert len(problems) == 1, (notation, problems)
    if cur not in _USD:
        assert "US dollars" in problems[0], problems
    _put(ws, TXT, "Loss -1,500.00\n")
    problems = _note(ws, "Net: %s [S: %s]" % (notation, TXT))
    if cur not in _USD:
        assert len(problems) == 1 and "US dollars" in problems[0], problems
    else:
        assert len(problems) <= 1, (notation, problems)  # read as negative, or blocked; never positive (above)


@pytest.mark.parametrize("cur", ["USD", "$", "\u20ac", "EUR"])
def test_unsigned_amount_with_each_currency(ws, cur):
    gap = " " if cur.isalpha() else ""
    for notation in (cur + gap + "1,500.00", "1,500.00" + gap + cur):
        _put(ws, TXT, "Amount: %s\n" % notation)
        assert (_note(ws, "Net: $1500 [S: %s]" % TXT) == []) == (cur in _USD), notation
        assert len(_note(ws, "Net: $-1500 [S: %s]" % TXT)) == 1, notation


@pytest.mark.parametrize("notation", ["EUR -1,500.00", "\u20ac-1,500.00", "EUR (1,500.00)"])
def test_reviewer_round_10_foreign_signs_support_no_dollar_figure(ws, notation):
    _put(ws, TXT, "Amount: %s\n" % notation)
    for written in ("$1500", "$-1500"):
        assert len(_note(ws, "Net: %s [S: %s]" % (written, TXT))) == 1, (notation, written)


def test_reviewer_round_10_usd_control_keeps_its_sign(ws):
    _put(ws, TXT, "Amount: USD -1,500.00\n")
    assert _note(ws, "Net: $-1500 [S: %s]" % TXT) == []
    assert len(_note(ws, "Net: $1500 [S: %s]" % TXT)) == 1


# === Round 12: every sign-like character is part of the token ===================================

MINUS_SIGNS = ("-", "\u2212")
PLUS_SIGNS = ("+", "\uff0b")
OTHER_DASHES = ("\u2012", "\u2013", "\u2014", "\ufe63", "\uff0d")
BRACKETS = (("(", ")"), ("<", ">"), ("[", "]"), ("\uff08", "\uff09"), ("\uff1c", "\uff1e"), ("\uff3b", "\uff3d"))


def _sign_like_notations():
    """(notation, currency, expected) for every sign-like character x position x currency order, where
    expected is the only dollar sign the notation may support: "-", "+" or None (neither)."""
    out = {}
    digits = "1,500.00"
    for cur in ("USD", "$", "\u20ac", "EUR"):
        gap = " " if cur.isalpha() else ""
        before, after = cur + gap, gap + cur
        usd = cur in ("USD", "$")
        for mark in MINUS_SIGNS + PLUS_SIGNS + OTHER_DASHES:
            lead = "-" if mark in MINUS_SIGNS else ("+" if mark == "+" else None)  # Round 13: "＋" is not ASCII
            trail = "-" if mark in MINUS_SIGNS else None  # a trailing plus is not read
            for form, meaning in (
                (mark + before + digits, lead),
                (before + mark + digits, lead),
                (mark + digits + after, lead),
                (before + digits + mark, trail),
                (digits + after + mark, trail),
                (digits + mark + (" " + cur if cur.isalpha() else cur), trail),
            ):
                out[form] = (cur, meaning if usd else None)
        for open_, close in BRACKETS:
            meaning = "-" if (open_, close) == ("(", ")") and usd else None
            for form in (
                open_ + before + digits + close,
                before + open_ + digits + close,
                open_ + digits + after + close,
                open_ + digits + close + after,
            ):
                out[form] = (cur, meaning)
    return sorted((form, cur, expected) for form, (cur, expected) in out.items())


SIGN_LIKE = _sign_like_notations()


def _dollar_results(ws, path):
    negative = _note(ws, "Net: $-1500 [S: %s]" % path) == []
    positive = _note(ws, "Net: $1500 [S: %s]" % path) == []
    return "-" if negative and not positive else ("+" if positive and not negative else (None if not positive else "both"))


@pytest.mark.parametrize("notation, cur, expected", SIGN_LIKE)
def test_every_sign_like_character_in_a_text_source(ws, notation, cur, expected):
    _put(ws, TXT, "Amount: %s\n" % notation)
    assert _dollar_results(ws, TXT) == expected, notation


@pytest.mark.parametrize("notation, cur, expected", SIGN_LIKE)
def test_every_sign_like_character_in_a_csv_cell(ws, notation, cur, expected):
    _put(ws, CSV, 'item,amount\nnet,"%s"\n' % notation)
    assert _dollar_results(ws, CSV) == expected, notation


@pytest.mark.parametrize("notation, cur, expected", SIGN_LIKE)
def test_every_sign_like_character_in_written_prose(ws, notation, cur, expected):
    for source, sign in (("Gain 1,500.00\n", "+"), ("Loss -1,500.00\n", "-")):
        _put(ws, TXT, source)
        problems = _note(ws, "Net: %s [S: %s]" % (notation, TXT))
        if cur not in ("USD", "$"):
            assert len(problems) == 1 and "US dollars" in problems[0], (notation, problems)
        elif expected != sign:
            assert len(problems) == 1, (notation, source, problems)  # never read with the wrong sign
        else:
            assert len(problems) <= 1, (notation, source, problems)


@pytest.mark.parametrize("notation", ["EUR +1,500.00", "\u20ac+1,500.00"])
def test_reviewer_round_11_foreign_plus_supports_no_dollar_figure(ws, notation):
    for path, text in ((TXT, "Net change: %s\n" % notation), (CSV, 'item,amount\nnet,"%s"\n' % notation)):
        _put(ws, path, text)
        assert _dollar_results(ws, path) is None, (path, notation)


def test_reviewer_round_11_usd_plus_control(ws):
    _put(ws, TXT, "Net change: USD +1,500.00\n")
    assert _dollar_results(ws, TXT) == "+"


def test_an_en_dash_range_supports_neither_end(ws):
    _put(ws, TXT, "Range 1,000\u20131,500\n")
    for written in ("$1000", "$-1000", "$1500", "$-1500"):
        assert len(_note(ws, "Value: %s [S: %s]" % (written, TXT))) == 1, written


def test_traces_checkboxes_and_dates_are_not_brackets_or_dashes(ws):
    _put(ws, TXT, "Paid 2025-03-01 1,200\nRange 1,000-1,500\n")
    assert _note(ws, "Paid: $1,200 [S: %s]" % TXT) == []
    assert _note(ws, "Low: $1,000 [S: %s]" % TXT) == []
    _put(ws, NOTE, "# Notes\n\nWages: $132,000 [S: %s box 1]\n" % W2)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + _tick("$132,000", "%s box 1" % W2))]) == []


# === Round 13: an allowlist of what may stand next to an amount =================================


def _broad_sample():
    """Every non-ASCII space, dash, bracket, currency and math symbol, plus a letter and a non-ASCII digit."""
    categories = ("Zs", "Pd", "Ps", "Pe", "Sc", "Sm")
    chars = [chr(c) for c in range(0x80, 0x110000) if unicodedata.category(chr(c)) in categories]
    return chars + ["\u00e9", "\u0663"]


BROAD = _broad_sample()
PLACEMENTS = ("{c}1,500", "{c} 1,500", "1,500{c}", "1,500 {c}")


def _misread(c, positive, negative):
    """An amount next to c may support nothing, except U+2212, which may only be a minus."""
    return positive or (negative and c != "\u2212")


def test_allowlist_no_non_ascii_neighbour_supports_an_amount_in_a_source():
    assert len(BROAD) > 1000
    bad = []
    for c in BROAD:
        for placement in PLACEMENTS:
            text = "Net: %s\n" % placement.format(c=c)
            positive = r._found_in(TXT, text, ("a", Decimal("1500")), False, True)
            negative = r._found_in(TXT, text, ("a", Decimal("-1500")), False, True)
            if _misread(c, positive, negative):
                bad.append((hex(ord(c)), placement, positive, negative))
    assert bad == []


def test_allowlist_no_non_ascii_neighbour_supports_an_amount_in_a_csv_cell():
    bad = []
    for c in BROAD:
        for placement in PLACEMENTS:
            text = 'item,amount\nnet,"%s"\n' % placement.format(c=c)
            positive = r._found_in(CSV, text, ("a", Decimal("1500")), False, False)
            negative = r._found_in(CSV, text, ("a", Decimal("-1500")), False, False)
            if _misread(c, positive, negative):
                bad.append((hex(ord(c)), placement, positive, negative))
    assert bad == []


def test_allowlist_no_non_ascii_neighbour_is_read_as_an_amount_in_prose():
    bad = []
    for c in BROAD:
        for placement in PLACEMENTS:
            out = []
            try:
                r._scan_prose("Net: %s [S: %s]" % (placement.format(c=c), TXT), 1, out)
            except r.RecheckError:
                continue
            amounts = {value.amount for value in out}
            if _misread(c, Decimal("1500") in amounts, Decimal("-1500") in amounts):
                bad.append((hex(ord(c)), placement, sorted(amounts)))
    assert bad == []


@pytest.mark.parametrize("notation", ["EUR 1\u202f500", "USD -1\u202f500", "USD 1\u00a0500", "1\u2009500"])
def test_reviewer_round_12_space_grouped_amounts_support_no_fragment(ws, notation):
    _put(ws, TXT, "Amount: %s\n" % notation)
    _put(ws, CSV, 'item,amount\nnet,"%s"\n' % notation)
    for path in (TXT, CSV):
        for written in ("$500", "$-500", "$1", "$-1", "$1500", "$-1500"):
            assert len(_note(ws, "Net: %s [S: %s]" % (written, path))) == 1, (path, notation, written)
    _put(ws, TXT, "Amount: 500\n")
    assert len(_note(ws, "Net: %s [S: %s]" % (notation, TXT))) == 1, notation


@pytest.mark.parametrize(
    "source, written",
    [
        ("Wages: $1,500\n", "$1,500"),
        ("Amount: USD 1,500\n", "$1,500"),
        ("| Wages | 1,500.00 |\n", "$1,500"),
        ("**Total** 1,500.00.\n", "$1,500"),
        ("(see note) 1,500.00\n", "$1,500"),
        ("Wages 1,500.00 20,000.00\n", "$20,000"),
        ("Range 1,000-1,500\n", "$1,000"),
        ("Net loss: \u22121,500.00\n", "$-1500"),
        ('"1,500.00"; done!\n', "$1,500"),
    ],
)
def test_allowlist_keeps_ascii_neighbours(ws, source, written):
    _put(ws, TXT, source)
    assert _note(ws, "Value: %s [S: %s]" % (written, TXT)) == [], source


def test_prose_next_to_a_non_ascii_character_blocks_as_unreadable(ws):
    _put(ws, TXT, "Wages 1,500\n")
    for text in ("Wages \u2014 $1,500 [S: %s]", "Wages\u00a0$1,500 [S: %s]", "Wages $1,500\u00a0[S: %s]"):
        problems = _note(ws, text % TXT)
        assert len(problems) == 1 and "next to" in problems[0], (text, problems)
    assert _note(ws, "Wages: $1,500 [S: %s]" % TXT) == []


# === Round 14: leading-decimal amounts, and no currency marker left unread ======================

DIVIDEND = "03_TAX_YEARS/TY_2025/Investments/dividend.txt"


def test_reviewer_untraced_leading_decimal_dividend_blocks(ws):
    problems = _note(ws, "Quarterly dividend: $.75 per share.")
    assert len(problems) == 1 and "has no calculation tag" in problems[0], problems


def test_reviewer_traced_leading_decimal_dividend_needs_its_ready_entry(ws):
    _put(ws, DIVIDEND, "Quarterly dividend: $0.75 per share.\n")
    note = "# Notes\n\nQuarterly dividend: $.75 [S: %s dividend per share]\n" % DIVIDEND
    assert r.recheck(ws, [r.Change(NOTE, "content", content=note)]) == []
    _put(ws, NOTE, note)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY)])
    assert len(problems) == 1 and "$.75" in problems[0] and NOTE in problems[0], problems
    for shown in ("$0.75", "$.75"):
        listed = READY + _tick(shown, "%s dividend per share" % DIVIDEND)
        assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == [], shown


@pytest.mark.parametrize(
    "written, source_sign",
    [("$.75", "+"), ("USD .75", "+"), ("US$.75", "+"), (".75 USD", "+"), ("-$.75", "-"), ("($.75)", "-"), ("$-.75", "-"), ("USD -.75", "-")],
)
def test_leading_decimal_amounts_in_prose_carry_their_sign(ws, written, source_sign):
    _put(ws, TXT, "Price 0.75\nLoss -0.75\n" if source_sign == "-" else "Price 0.75\n")
    assert _note(ws, "Value: %s [S: %s]" % (written, TXT)) == [], written
    if source_sign == "-":
        _put(ws, TXT, "Price 0.75\n")
        assert len(_note(ws, "Value: %s [S: %s]" % (written, TXT))) == 1, written


@pytest.mark.parametrize(
    "source, good, bad",
    [
        ("Quarterly dividend: $.75 per share.\n", "$0.75", "$75"),
        ("Dividend USD .75 per share\n", "$0.75", "$-0.75"),
        ("Fee: -$.75\n", "$-0.75", "$0.75"),
        ("Fee: ($.75)\n", "$-0.75", "$0.75"),
    ],
)
def test_leading_decimal_amounts_in_a_text_source(ws, source, good, bad):
    _put(ws, TXT, source)
    assert _note(ws, "Value: %s [S: %s]" % (good, TXT)) == [], source
    assert len(_note(ws, "Value: %s [S: %s]" % (bad, TXT))) == 1, source


@pytest.mark.parametrize("cell, good, bad", [(".75", "$0.75", "$75"), ("$.75", "$0.75", "$-0.75"), ("(.75)", "$-0.75", "$0.75")])
def test_leading_decimal_amounts_in_a_csv_cell(ws, cell, good, bad):
    _put(ws, CSV, "item,amount\nfee,%s\n" % cell)
    assert _note(ws, "Value: %s [S: %s]" % (good, CSV)) == [], cell
    assert len(_note(ws, "Value: %s [S: %s]" % (bad, CSV))) == 1, cell


def test_bare_leading_decimals_follow_the_two_decimal_rules(ws):
    problems = _note(ws, "Rate .75 today.")
    assert len(problems) == 1 and "has no calculation tag" in problems[0], problems
    assert _note(ws, "See section 3.75 and section .75 of the regulations.") == []
    assert len(_note(ws, "Using version .75 here.")) == len(_note(ws, "Using version 0.75 here."))
    assert _note(ws, "Filed in 2025. Done.") == []


@pytest.mark.parametrize(
    "text, marker",
    [
        ("The $ amount is unknown.", "$"),
        ("Paid $ five.", "$"),
        ("Values in USD.", "USD"),
        ("Costs $.", "$"),
        ("Rate $.x per share.", "$"),
        ("Held in \u20ac only.", "\u20ac"),
        ("Paid US$ later.", "US$"),
    ],
)
def test_a_currency_marker_with_no_amount_blocks(ws, text, marker):
    _put(ws, TXT, "Wages 1,500\n")
    problems = _note(ws, text % TXT if "%s" in text else text)
    assert any("unreadable amount next to '%s'" % marker in p for p in problems), problems


@pytest.mark.parametrize(
    "text", ["Wages: $1,500 [S: %s]", "Wages: $ 1,500 [S: %s]", "Wages: US$1,500 [S: %s]", "Wages: 1,500 USD [S: %s]", "Wages: USD 1,500 [S: %s]"]
)
def test_currency_markers_read_into_amounts_pass(ws, text):
    _put(ws, TXT, "Wages 1,500\n")
    assert _note(ws, text % TXT) == []


CROSS_YEAR_SHEET = "03_TAX_YEARS/TY_2024/WORKING/CALCULATIONS.md"


def _cross_year_row():
    add = {"op": "add", "operands": ["132000"]}
    return HEADER + _row("C-2024-01", "arithmetic", add, {"operands[0]": "[S: %s box 1]" % W2})


def test_ready_covers_another_years_calculation_inputs_citing_this_year(ws):
    assert r.recheck(ws, [r.Change(CROSS_YEAR_SHEET, "content", content=_cross_year_row())]) == []
    _put(ws, CROSS_YEAR_SHEET, _cross_year_row())
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY)])
    assert len(problems) == 1 and "132000" in problems[0] and CROSS_YEAR_SHEET in problems[0], problems
    listed = READY + _tick("132000", "%s box 1" % W2)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []


def test_another_years_sheet_or_any_write_reruns_this_years_ready(ws):
    _put(ws, CHECKLIST, READY)
    problems = r.recheck(ws, [r.Change(CROSS_YEAR_SHEET, "content", content=_cross_year_row())])
    assert any(p.startswith(CHECKLIST + ":") and "132000" in p for p in problems), problems
    _put(ws, CROSS_YEAR_SHEET, _cross_year_row())
    problems = r.recheck(ws, [r.Change("CURRENT_STATE.md", "content", content="# State\n\nOrdinary update.\n")])
    assert any(p.startswith(CHECKLIST + ":") and "132000" in p for p in problems), problems


def test_semicolon_csv_block_says_it_is_unsupported(ws):
    _put(ws, CSV, "symbol;amount\nAAPL;1500\n")
    problems = _note(ws, "Proceeds: $1,500 [S: %s]" % CSV)
    assert len(problems) == 1 and "comma-separated" in problems[0], problems
