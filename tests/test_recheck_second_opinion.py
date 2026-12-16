"""Second-opinion review (2026-12-13): wrong numbers that passed and correct work that was blocked.

Every case is built from the reviewer's reproduced inputs, run against a copy of the sample household."""

import json
import shutil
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


@pytest.mark.parametrize(
    "text",
    [
        "Wages: $20,000 [S: %s box 1]" % W2,
        "Wages: $2025 [S: %s box 1]" % W2,
        "Wages: $2025 [S: %s]" % W2,
        "Taxable income: 188,800 [S: %s line 16]" % F1040_2024,
        "Proceeds: 5,000.00 [S: %s box 1d]" % B_2025,
        "Wages: $132,000 [S: %s box 9]" % W2,
    ],
)
def test_locators_block_a_value_from_another_box_or_line(ws, text):
    problems = _note(ws, text)
    assert len(problems) == 1 and ("not found in " in problems[0] or "is not verified" in problems[0]), problems


def test_locator_block_message_names_the_box(ws):
    problems = _note(ws, "Wages: $20,000 [S: %s box 1]" % W2)
    assert "box 1" in problems[0], problems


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
    _put(ws, CHECKLIST, READY + "- $132,000 [S: %s box 1]\n" % W2)
    assert _note(ws, wages) == []


def test_long_term_record_write_while_ready_reruns_readiness(ws):
    _put(ws, CHECKLIST, READY)
    problems = _note(ws, "Wages: $132,000 [S: %s box 1]" % W2, path="04_LONG_TERM_RECORDS/NOTES.md")
    assert any(p.startswith(CHECKLIST + ":") for p in problems), problems


def test_value_cited_on_the_checklist_itself_must_be_listed(ws):
    text = READY.replace("## Inputs to verify", "Wages: $132,000 [S: %s box 1]\n\n## Inputs to verify" % W2)
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=text)])
    assert len(problems) == 1 and "$132,000" in problems[0] and "is not under ## Inputs to verify" in problems[0], problems
    listed = text + "- $132,000 [S: %s box 1]\n" % W2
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
    listed = READY + '- 132,000 [S: "%s" box 1]\n- 20,000 [S: "%s" box 2]\n' % (SPACED, SPACED)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=READY + '- 132,000 [S: "%s" box 1]\n' % SPACED)])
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

# --- R1. A box or line locator binds to the row's label and its value cells ----------------------


@pytest.mark.parametrize(
    "source, text",
    [
        (None, "Box 1 wages $15,000 [S: %s box 1]" % W2_2024),
        ("| 1 | 132000 | 2 | 20000 |\n", "Wages: $20,000 [S: %s box 1]" % TXT),
        ("Line 15: 750\n", "Amount: $750 [S: %s box 15]" % TXT),
        ("Box 15: 750\n", "Amount: $750 [S: %s line 15]" % TXT),
        (None, "Taxable income: 188,800 [S: %s box 15]" % F1040_2024),
        ("| Box | Value |\n|---|---|\n| 3 Other | see box 1: 500 |\n", "Wages: $500 [S: %s box 1]" % TXT),
        ("RSU income included in Box 1: 15,000.00\n", "RSU: $15,000 [S: %s box 1]" % TXT),
        ("| 1 | 132000 | 2 |\n", "Wages: $132,000 [S: %s box 2]" % TXT),
    ],
)
def test_locator_binds_to_the_labelled_value(ws, source, text):
    if source is not None:
        _put(ws, TXT, source)
    problems = _note(ws, text)
    assert len(problems) == 1 and ("not found in " in problems[0] or "is not verified" in problems[0]), problems


@pytest.mark.parametrize(
    "source, text",
    [
        (None, "Wages: $143,000 [S: %s box 1]" % W2_2024),
        ("| 1 | 132000 | 2 | 20000 |\n", "Wages: $132,000 [S: %s box 1]" % TXT),
        ("| 1 | 132000 | 2 | 20000 |\n", "Withheld: $20,000 [S: %s box 2]" % TXT),
        ("Line 15: 750\n", "Amount: $750 [S: %s line 15]" % TXT),
        ("Box 1: 2000\n", "Wages: $2000 [S: %s box 1]" % TXT),
        ("Wages for the year, box 1: 4,000; withholding, box 2: 500\n", "Withheld: $500 [S: %s box 2]" % TXT),
    ],
)
def test_locator_accepts_the_labelled_value(ws, source, text):
    if source is not None:
        _put(ws, TXT, source)
    assert _note(ws, text) == []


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
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=head + "- $132,000 [S: %s box 1]\n" % W2)])
    assert len(problems) == 1 and "box 3" in problems[0], problems
    both = head + "- $132,000 [S: %s box 1]\n- $132,000 [S: %s box 3]\n" % (W2, W2)
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=both)]) == []


def test_cited_value_inside_a_list_section_that_is_not_an_entry_must_be_listed(ws):
    text = READY + "### Filing summary\n\nWages: $132,000 [S: %s box 1]\n" % W2
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=text)])
    assert len(problems) == 1 and "$132,000" in problems[0], problems
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=text + "- $132,000 [S: %s box 1]\n" % W2)]) == []


# --- R4/R5. Currency whitespace, and "in 2025 dollars" --------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["Wages: USD  12345", "Wages: $  500", "Wages: USD\u00a012345", "Wages: 12345\u00a0dollars", "Wages: 12345  USD", "Fee: $\t\t75"],
)
def test_currency_with_extra_or_nonbreaking_space_is_money(ws, text):
    problems = _note(ws, text)
    assert len(problems) == 1 and "has no calculation tag" in problems[0], problems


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
        (None, "Filed loss: $3,000 [S: %s Schedule D line 21]" % F1040_2024),
        (SCHED_D_TABLE, "Filed loss: $3000 [S: %s line 21]" % TXT),
        ("| 21 | limit 3,000 | (750) |\n", "Filed loss: $3,000 [S: %s line 21]" % TXT),
        ("Line 21 loss allowed, smaller of the loss or 3,000: (750)\n", "Filed loss: $3,000 [S: %s line 21]" % TXT),
        ("Line 21 smaller of the loss or 3,000 (750)\n", "Filed loss: $3,000 [S: %s line 21]" % TXT),
        (None, "RSU income: 15,000.00 [S: %s box 14]" % W2_2024),
        ("| Box | Value |\n|---|---|\n| 1 | 1,000 wages, 500 tips |\n", "Wages: $500 [S: %s box 1]" % TXT),
    ],
)
def test_a_number_in_descriptive_text_never_satisfies_a_box_or_line(ws, source, text):
    if source is not None:
        _put(ws, TXT, source)
    problems = _note(ws, text)
    assert len(problems) == 1 and ("not found in " in problems[0] or "is not verified" in problems[0]), problems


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


def test_a_date_must_be_the_whole_value_cell(ws):
    _put(ws, TXT, "| Box | Value |\n|---|---|\n| 3 | vested 2024-03-01 |\n")
    assert len(_note(ws, "Vested 2024-03-01 [S: %s box 3]" % TXT)) == 1
    assert _note(ws, "Originated 2024-07-15 [S: %s box 3]" % F1098) == []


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
    "text, needle",
    [
        ("Taxable income: $-6000 [S: %s Form 1040 line 15]" % F1040_2024, "not found"),
        ("Net long-term gain: $188800 [S: %s Schedule D line 15]" % F1040_2024, "not found"),
        ("Taxable income: 188,800 [S: %s line 15]" % F1040_2024, "more than one form"),
        ("Tax: 31,642 [S: %s line 16]" % F1040_2024, "more than one form"),
    ],
)
def test_a_line_binds_to_the_named_form(ws, text, needle):
    problems = _note(ws, text)
    assert len(problems) == 1 and needle in problems[0], problems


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
        ("Line 21: (750); annual limit: 3,000\n", "Filed loss: $3,000 [S: %s line 21]", "not found"),
        ("Line 21: (750) [1]\n", "Filed loss: $1 [S: %s line 21]", "not found"),
        ("Line 21: 2024-03-01\n", "Filed: $2,024 [S: %s line 21]", "not found"),
        ("Line 4: 12.5%\n", "Rate: $12.50 [S: %s line 4]", "not found"),
        ("Line 9: §1211\n", "Limit: $1211 [S: %s line 9]", "not found"),
        ("Line 21 smaller of the loss or 3,000 (750)\n", "Filed loss: (750) [S: %s line 21]", "Line N: value"),
        ("Line 21: (750) 3,000\n", "Filed loss: (750) [S: %s line 21]", "more than one number"),
        ("| Line | 2024 | 2023 |\n|---|---|---|\n| 15 | 100 | 200 |\n", "Income: $100 [S: %s line 15]", "more than one number"),
        ("| Box | Value |\n|---|---|\n| 1 | 500 |\n| 1 | 600 |\n", "Wages: $500 [S: %s box 1]", "different values"),
        (None, "Proceeds: 16,000.00 [S: %s box 1d]", "different values"),
    ],
)
def test_ambiguous_or_non_value_numbers_block(ws, source, text, needle):
    path = B_2025 if source is None else TXT
    if source is not None:
        _put(ws, TXT, source)
    problems = _note(ws, text % path)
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


def test_readiness_field_includes_the_form(ws):
    head = READY.replace(
        "## Inputs to verify", "Income: $188,800 [S: %s Form 1040 line 15]\n\n## Inputs to verify" % F1040_2024
    )
    problems = r.recheck(ws, [r.Change(CHECKLIST, "content", content=head + "- $188,800 [S: %s line 25a]\n" % F1040_2024)])
    assert any("Form 1040 line 15" in p for p in problems), problems
    listed = head + "- $188,800 [S: %s Form 1040 line 15]\n" % F1040_2024
    assert r.recheck(ws, [r.Change(CHECKLIST, "content", content=listed)]) == []


# === Re-review of round 4: block when unsure ======================================================


@pytest.mark.parametrize(
    "source, text",
    [
        ("# Form 1099-DIV\n\nBox 1: 500\n", "Interest: $500 [S: %s Form 1099-INT box 1]"),
        ("# Form 1040\n\nLine 15: 188800\n", "Taxable income: $188800 [S: %s Form 1040-X line 15]"),
        ("Line 15: 750\n", "Taxable income: $750 [S: %s Form 1040 line 15]"),
        (None, "Taxable income: $188,800 [S: %s Form 1040 Schedule C line 15]"),
    ],
)
def test_a_named_form_without_a_section_blocks(ws, source, text):
    path = F1040_2024 if source is None else TXT
    if source is not None:
        _put(ws, TXT, source)
    problems = _note(ws, text % path)
    assert len(problems) == 1 and "has no section for" in problems[0], problems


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


@pytest.mark.parametrize(
    "source, text",
    [
        ("Line 21 limit 3,000\n", "Filed loss: $3000 [S: %s line 21]"),
        ("Line 15 taxable income 50,000\n", "Income: $50,000 [S: %s line 15]"),
        ("Box 1 wages 99,999\n", "Wages: $99,999 [S: %s box 1]"),
        ("Line 21 loss allowed, smaller of the loss or 3,000: (750)\n", "Filed loss: (750) [S: %s line 21]"),
    ],
)
def test_a_prose_label_without_a_colon_is_unverifiable(ws, source, text):
    _put(ws, TXT, source)
    problems = _note(ws, text % TXT)
    assert len(problems) == 1 and "Line N: value" in problems[0], problems


def test_semicolon_csv_block_says_it_is_unsupported(ws):
    _put(ws, CSV, "symbol;amount\nAAPL;1500\n")
    problems = _note(ws, "Proceeds: $1,500 [S: %s]" % CSV)
    assert len(problems) == 1 and "comma-separated" in problems[0], problems
