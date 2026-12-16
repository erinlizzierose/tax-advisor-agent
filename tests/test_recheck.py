from decimal import Decimal

import pytest

import taxcalc_recheck
from taxcalc_recheck import (
    AMOUNT_HEADERS,
    CALC_HEADER,
    CalcRow,
    RecheckError,
    Trace,
    Value,
    parse_calc_sheet,
    parse_trace,
    scan_values,
)

LEDGER_HEADER = "| Year | Opening | Current-year result | Deduction used | Closing |\n|---|---|---|---|---|\n"


def _amounts(text):
    return [v.amount for v in scan_values(text)]


def test_exports():
    assert issubclass(RecheckError, ValueError)
    assert CALC_HEADER == "| ID | Purpose | Function | Inputs | Result | Sources | Status |"
    assert AMOUNT_HEADERS == {
        "Opening",
        "Current-year result",
        "Deduction used",
        "Closing",
        "Amount",
        "Basis",
        "Additions",
        "Reductions",
    }


def test_scan_finds_money_forms():
    assert _amounts("paid $1,500 today") == [Decimal("1500")]
    assert _amounts("paid 1,500 today") == [Decimal("1500")]
    assert _amounts("fee 12.50 total") == [Decimal("12.50")]
    values = scan_values("loss (1,500) [C-2024-01]")
    assert [v.amount for v in values] == [Decimal("-1500")]
    assert values[0].raw == "(1,500)"
    assert values[0].trace == Trace("calc", "C-2024-01", None)
    values = scan_values("net \u22121,000 [C-2024-02]")
    assert [v.amount for v in values] == [Decimal("-1000")]
    assert values[0].trace == Trace("calc", "C-2024-02", None)
    assert _amounts("owed -$2,000.25.") == [Decimal("-2000.25")]


def test_scan_ignores_ordinary_prose():
    text = "In 2024, Form 8606 line 15 under §1211(b) at 37% per IRS Pub. 550, due 2026-10-13."
    assert scan_values(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "Rev. Rul. 2003-41",
        "§1.6081-4(a)(1)",
        "C-2024-01",
        "TY_2024",
        "rate 12.50%",
        "version 1.2.3 and 3.14159",
    ],
)
def test_scan_ignores_identifiers(text):
    assert scan_values(text) == []


def test_scan_attaches_traces_through_markup():
    values = scan_values("**1,500** [C-2024-01:total_carryover_out]")
    assert values == [Value("1,500", Decimal("1500"), None, 1, Trace("calc", "C-2024-01", "total_carryover_out"), False)]
    values = scan_values("$ 1,500 [S: TY_2024/1099s/B.md p.2]")
    assert values[0].amount == Decimal("1500")
    assert values[0].trace == Trace("source", "TY_2024/1099s/B.md", "p.2")
    values = scan_values("intro\r\nloss **$3,000** [U: 2026-11-20]\r\nend")
    assert values[0].line == 2
    assert values[0].trace == Trace("user", "2026-11-20", None)
    values = scan_values("`1,500` [C-2024-01]")
    assert values[0].trace == Trace("calc", "C-2024-01", None)
    values = scan_values(LEDGER_HEADER + "|  2024  |   4,000 [C-2024-03:opening]   |  —  |  n/a  |  pending  |\n")
    assert len(values) == 1
    assert values[0].trace == Trace("calc", "C-2024-03", "opening")
    assert values[0].in_table_amount_column is True
    assert values[0].line == 3


def test_scan_untraced_value_has_no_trace():
    values = scan_values("paid $1,500 then [C-2024-01] later")
    assert values[0].trace is None


def test_scan_traced_iso_date():
    values = scan_values("deadline 2026-10-13 [C-2022-01:final_deadline]")
    assert values == [Value("2026-10-13", None, "2026-10-13", 1, Trace("calc", "C-2022-01", "final_deadline"), False)]


def test_scan_ignores_text_inside_traces():
    assert scan_values("see [S: TY_2024/1,500.md p.12.50]") == []


def test_scan_table_amount_column_bare_number():
    values = scan_values(LEDGER_HEADER + "| 2024 | 1500 | (500) | 1000 | 0 |\n")
    assert values[0] == Value("1500", Decimal("1500"), None, 3, None, True)
    assert [v.amount for v in values] == [Decimal("1500"), Decimal("-500"), Decimal("1000"), Decimal("0")]
    assert all(v.in_table_amount_column for v in values)


def test_scan_table_without_outer_pipes_and_marked_headers():
    text = "Year | **Opening** | Basis\n--- | --- | ---\n2024 | $1500 | 7\n"
    assert [(v.amount, v.in_table_amount_column) for v in scan_values(text)] == [
        (Decimal("1500"), True),
        (Decimal("7"), True),
    ]


def test_scan_non_amount_columns_are_prose():
    values = scan_values("| Item | Note |\n|---|---|\n| 2024 | paid 1,500 |\n")
    assert [(v.amount, v.in_table_amount_column) for v in values] == [(Decimal("1500"), False)]


def test_scan_amount_cell_must_hold_one_amount():
    with pytest.raises(RecheckError, match="^3: amount cell must hold one amount"):
        scan_values(LEDGER_HEADER + "| 2024 | 1,500 2,000 | 0 | 0 | 0 |\n")
    with pytest.raises(RecheckError, match="^3: amount cell must hold one amount"):
        scan_values(LEDGER_HEADER + "| 2024 | +500 (after RSU basis correction) | 0 | 0 | 0 |\n")


def test_scan_escaped_pipe_keeps_amount_column():
    values = scan_values("| Year | Note | Opening |\n|---|---|---|\n| 2024 | x \\| y | 1500 |\n")
    assert [(v.amount, v.in_table_amount_column) for v in values] == [(Decimal("1500"), True)]


@pytest.mark.parametrize(
    "row",
    [
        "| 2024 | x | y | 1500 |",
        "| 2024 | n | 1,500 | 99 |",
        "| 2024 | 1500 |",
    ],
)
def test_scan_rejects_ragged_rows_in_amount_tables(row):
    with pytest.raises(RecheckError, match="^3: table row has"):
        scan_values("| Year | Note | Opening |\n|---|---|---|\n" + row + "\n")


def test_scan_allows_ragged_rows_without_amount_columns():
    assert scan_values("| Item | Note |\n|---|---|\n| a | b | c |\n") == []


@pytest.mark.parametrize(
    "text",
    [
        "Schedule D line 16 [S: TY_2024/Filing/1040.md]",
        "tax year 2024 [S: a.md]",
        "Form 8606 [S: a.md]",
        "see §1211 [S: a.md]",
        "**Box** 12 [S: a.md p.2]",
        "pp. 4 [S: a.md]",
    ],
)
def test_scan_skips_cited_locators(text):
    assert scan_values(text) == []


@pytest.mark.parametrize(
    "text, ref",
    [
        ("1500 [S: a.md]", "a.md"),
        ("line total 1500 [S: a.md]", "a.md"),
        ("deadline 16 [S: a.md]", "a.md"),
        ("line 16 [C-2024-01]", "C-2024-01"),
        ("line 1500 [U: 2026-09-15]", "2026-09-15"),
        ("line 1,500 [S: a.md]", "a.md"),
    ],
)
def test_scan_keeps_traced_values_that_are_not_locators(text, ref):
    values = scan_values(text)
    assert len(values) == 1
    assert values[0].trace.ref == ref


def test_scan_skips_calc_sheet_json_cells():
    text = (
        CALC_HEADER
        + "\n|---|---|---|---|---|---|---|\n"
        + '| C-2024-01 | Add 1,500 | arithmetic | {"operands":["1,500.00","2.25"]} | {"result":"1502.25"} | | current |\n'
    )
    values = scan_values(text)
    assert [(v.amount, v.line) for v in values] == [(Decimal("1500"), 3)]


def test_scan_rejects_unparseable_money():
    with pytest.raises(RecheckError, match=r"^2: unreadable amount '\$1\.5k'"):
        scan_values("ok\nabout $1.5k in fees")
    with pytest.raises(RecheckError, match="^1: unreadable amount '1,50,000'"):
        scan_values("total 1,50,000 rupees")


def test_scan_rejects_malformed_trace():
    with pytest.raises(RecheckError, match="^1: "):
        scan_values("paid $1,500 [C-24-1]")
    with pytest.raises(RecheckError, match="^2: "):
        scan_values("x\nsee [S:]")
    with pytest.raises(RecheckError, match="^1: "):
        scan_values("see [U: 2026-11-20")


def test_parse_trace_forms():
    assert parse_trace("[C-2024-01]") == Trace("calc", "C-2024-01", None)
    assert parse_trace("[C-2024-123:st_carryover_out]") == Trace("calc", "C-2024-123", "st_carryover_out")
    assert parse_trace("[C-2024-03:worksheet_line4]") == Trace("calc", "C-2024-03", "worksheet_line4")
    assert parse_trace("[S: 00_CONTROL/FACT_REGISTER.md]") == Trace("source", "00_CONTROL/FACT_REGISTER.md", None)
    assert parse_trace("[S: TY_2024/1099s/B.md p.2 box 1e]") == Trace("source", "TY_2024/1099s/B.md", "p.2 box 1e")
    assert parse_trace("[U: 2026-11-20]") == Trace("user", "2026-11-20", None)
    for bad in ("[C-24-1]", "[C-2024-1]", "[C-2024-01:Total]", "[C-2024-01:4line]", "[S: ]", "[U: 2026-13-40]", "[U: soon]", "C-2024-01"):
        with pytest.raises(RecheckError):
            parse_trace(bad)


SHEET = (
    "# Calculations TY 2024\n"
    "\n"
    "Notes with 1,500 outside the table are ignored.\n"
    "\n"
    "| ID | Purpose | Function | Inputs | Result | Sources | Status |\n"
    "|---|---|---|---|---|---|---|\n"
    '| C-2024-01 | Total loss | arithmetic | {"op":"add","operands":["1000","500"]} | {"result":"1500"} '
    "| operands[0]: [S: TY_2024/1099s/B.md p.2]; operands[1]: [U: 2026-11-20] | superseded by C-2024-02 |\n"
    '| C-2024-02 | Total loss | arithmetic | {"op":"add","operands":["1000","600"]} | {"result":"1600"} | | current |\n'
    "\n"
    "Trailing prose.\n"
)


def test_parse_calc_sheet_roundtrip():
    rows = parse_calc_sheet(SHEET)
    assert rows == [
        CalcRow(
            id="C-2024-01",
            purpose="Total loss",
            function="arithmetic",
            inputs={"op": "add", "operands": ["1000", "500"]},
            result={"result": "1500"},
            sources={
                "operands[0]": Trace("source", "TY_2024/1099s/B.md", "p.2"),
                "operands[1]": Trace("user", "2026-11-20", None),
            },
            status="superseded by C-2024-02",
            line=7,
        ),
        CalcRow(
            id="C-2024-02",
            purpose="Total loss",
            function="arithmetic",
            inputs={"op": "add", "operands": ["1000", "600"]},
            result={"result": "1600"},
            sources={},
            status="current",
            line=8,
        ),
    ]


def test_parse_calc_sheet_crlf_and_padded_header():
    text = "|  ID  | Purpose | Function | Inputs | Result | Sources | Status |\r\n|---|---|---|---|---|---|---|\r\n"
    text += '| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | additions[1].amount: [C-2023-04:closing] | current |\r\n'
    rows = parse_calc_sheet(text)
    assert rows[0].sources == {"additions[1].amount": Trace("calc", "C-2023-04", "closing")}
    assert rows[0].line == 3


def _sheet(row):
    return CALC_HEADER + "\n|---|---|---|---|---|---|---|\n" + row + "\n"


GOOD_ROW = '| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | | current |'


@pytest.mark.parametrize(
    "text",
    [
        "no table here",
        "| ID | Purpose | Function | Inputs | Result | Status |\n|---|---|---|---|---|---|\n",
        _sheet(GOOD_ROW) + "\n" + _sheet(GOOD_ROW),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1|2"} | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":1} | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":1.5} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":[NaN]} | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1" | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | ["1"] | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | a [C-2024-02] | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | a: [C-2024-02];b: [U: 2026-11-20] | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | a: [C-24-2] | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | a: [C-2024-02]; a: [C-2024-03] | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | | done |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | | superseded by C-24-2 |'),
        _sheet('| C24-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | | current |'),
        _sheet('| C-2024-01 | x | arithmetic | {"a":"1"} | {"result":"1"} | current |'),
    ],
)
def test_parse_calc_sheet_errors(text):
    with pytest.raises(RecheckError):
        parse_calc_sheet(text)


def test_parse_calc_sheet_error_names_line():
    with pytest.raises(RecheckError, match="^3: "):
        parse_calc_sheet(_sheet('| C-2024-01 | x | arithmetic | {"a":1} | {"result":"1"} | | current |'))


@pytest.mark.parametrize(
    "inputs, result",
    [
        # An integer anywhere but a top-level "places" in Inputs.
        ('{"op":"add","operands":[1,"2"]}', '{"result":"3"}'),
        ('{"op":"round","operands":["1"],"places":0,"rounding":"down","extra":2}', '{"result":"1"}'),
        ('{"op":"round","operands":["1"],"rounding":"down","nested":{"places":2}}', '{"result":"1"}'),
        ('{"op":"round","operands":["1"],"places":true,"rounding":"down"}', '{"result":"1"}'),
        # No integer anywhere in Result, not even under "places".
        ('{"op":"add","operands":["1"]}', '{"result":1}'),
        ('{"op":"add","operands":["1"]}', '{"result":"1","places":2}'),
        # Floats stay rejected, "places" included.
        ('{"op":"round","operands":["1"],"places":2.0,"rounding":"down"}', '{"result":"1"}'),
    ],
)
def test_parse_calc_sheet_rejects_stray_numbers(inputs, result):
    row = "| C-2024-01 | x | arithmetic | %s | %s | | current |" % (inputs, result)
    with pytest.raises(RecheckError, match="^3: "):
        parse_calc_sheet(_sheet(row))


def test_parse_calc_sheet_empty_table():
    assert parse_calc_sheet(CALC_HEADER + "\n|---|---|---|---|---|---|---|\n") == []


def test_module_is_stdlib_only():
    import ast
    from pathlib import Path

    tree = ast.parse(Path(taxcalc_recheck.__file__).read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(a.name.split(".")[0] for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
    assert imported <= {
        "__future__",
        "csv",
        "dataclasses",
        "datetime",
        "decimal",
        "io",
        "json",
        "os",
        "pathlib",
        "re",
        "sys",
        "typing",
        "unicodedata",
        "taxcalc_math",
    }


# --- check_workspace -------------------------------------------------------

SHEET_2024 = "03_TAX_YEARS/TY_2024/WORKING/CALCULATIONS.md"
LEDGER = "04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md"
B_SRC = "03_TAX_YEARS/TY_2024/1099s/B.md"
F1040 = "03_TAX_YEARS/TY_2024/Filing/1040.md"
LIMIT_SRC = "02_RESEARCH/CAPITAL_LOSS_LIMIT.md"
CHECKLIST = "03_TAX_YEARS/TY_2024/WORKING/FILING_CHECKLIST.md"
SEP7 = "|---|---|---|---|---|---|---|"

CLC_INPUTS = (
    '{"taxable_income":"50000","st_net_before_carryover":"-1000","lt_net_before_carryover":"0",'
    '"st_carryover_in":"0","lt_carryover_in":"0","limit":"3000"}'
)
CLC_SOURCES = (
    "taxable_income: [S: %s line 15]; st_net_before_carryover: [S: %s]; lt_net_before_carryover: [S: %s]; "
    "st_carryover_in: [S: %s]; lt_carryover_in: [S: %s]; limit: [S: %s]" % (F1040, B_SRC, B_SRC, B_SRC, B_SRC, LIMIT_SRC)
)


def _clc_row(row_id="C-2024-01", total="0", status="current", sources=CLC_SOURCES, inputs=CLC_INPUTS):
    result = (
        '{"deduction_used":"1000","worksheet_line4":"1000","st_carryover_out":"0","lt_carryover_out":"0",'
        '"total_carryover_out":"%s"}' % total
    )
    return "| %s | Capital loss carryover | capital_loss_carryover | %s | %s | %s | %s |" % (
        row_id,
        inputs,
        result,
        sources,
        status,
    )


def _calc_sheet(*rows):
    return "# Calculations TY 2024\n\n" + CALC_HEADER + "\n" + SEP7 + "\n" + "\n".join(rows) + "\n"


LEDGER_TEXT = (
    LEDGER_HEADER
    + "| 2024 | 0 [S: %s] | (1,000) [S: %s] | 1,000 [C-2024-01:worksheet_line4] | 0 [C-2024-01:total_carryover_out] |\n"
    % (B_SRC, B_SRC)
)

BASE = {
    B_SRC: "Short-term net: (1,000)\nLong-term net: 0\nCarryover in: 0\n",
    F1040: "Line 15: 50,000 (taxable income)\n",
    LIMIT_SRC: "The limit is $3,000 [S: https://www.irs.gov/taxtopics/tc409].\n",
}


def _write(root, files):
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def _check(tmp_path, disk, overlay, changed=None):
    from taxcalc_recheck import check_workspace

    _write(tmp_path, dict(BASE, **disk))
    return check_workspace(tmp_path, overlay, set(overlay) if changed is None else changed)


def test_is_agent_writable():
    from taxcalc_recheck import READY_LINE, is_agent_writable

    assert READY_LINE == "Filing readiness: READY"
    for path in (
        "CURRENT_STATE.md",
        "00_CONTROL/FACT_REGISTER.md",
        "01_STRATEGY/STRATEGY_MASTER_CURRENT.md",
        "02_RESEARCH/a/b.md",
        "04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md",
        "03_TAX_YEARS/TY_2024/WORKING/CALCULATIONS.md",
        "03_TAX_YEARS/TY_2024/WORKING/sub/x.md",
    ):
        assert is_agent_writable(path), path
    for path in (
        "01_STRATEGY/STRATEGY_SEED.md",
        "03_TAX_YEARS/TY_2024/1099s/B.md",
        "03_TAX_YEARS/TY_2024/Filing/WORKING/x.md",
        "03_TAX_YEARS/TY_2024/WORKING",
        "03_TAX_YEARS/TY_ABCD/WORKING/x",
        "03_tax_years/ty_2024/working/x.md",
        "03_TAX_YEARS/TY_2024/working/x.md",
        "00_control/FACT_REGISTER.md",
        "current_state.md",
        "00_CONTROL",
        "README.md",
        "00_CONTROL/../README.md",
        "/00_CONTROL/x.md",
    ):
        assert not is_agent_writable(path), path


def test_calc_row_recomputed_pass(tmp_path):
    assert _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}) == []


def test_calc_row_wrong_result_blocks(tmp_path):
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row(total="1500"))})
    assert len(problems) == 1
    assert problems[0].startswith(SHEET_2024 + ":5: ")
    assert "total_carryover_out" in problems[0] and "recomputes to 0" in problems[0]


def test_calc_row_bad_inputs_blocks(tmp_path):
    inputs = CLC_INPUTS.replace('"limit":"3000"', '"limit":"-1"')
    problems = _check(tmp_path, {LIMIT_SRC: "limit -1\n"}, {SHEET_2024: _calc_sheet(_clc_row(inputs=inputs))})
    assert len(problems) == 1 and "does not recompute" in problems[0] and "limit" in problems[0]


def test_calc_row_missing_source_blocks(tmp_path):
    sources = CLC_SOURCES.replace("; limit: [S: %s]" % LIMIT_SRC, "")
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row(sources=sources))})
    assert len(problems) == 1 and "limit" in problems[0] and "no source" in problems[0]


def test_calc_row_source_value_mismatch_blocks(tmp_path):
    problems = _check(tmp_path, {LIMIT_SRC: "The limit is $2,000.\n"}, {SHEET_2024: _calc_sheet(_clc_row())})
    assert len(problems) == 1 and "3000 not found in " + LIMIT_SRC in problems[0]


def test_calc_row_extra_and_user_sources_block(tmp_path):
    sources = CLC_SOURCES + "; operands[0]: [S: %s]" % B_SRC
    sources = sources.replace("limit: [S: %s]" % LIMIT_SRC, "limit: [U: 2026-11-20]")
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row(sources=sources))})
    assert len(problems) == 2
    assert any("operands[0]" in p and "not an input" in p for p in problems)
    assert any("limit" in p and "FACT_REGISTER" in p for p in problems)


def test_calc_row_calc_source_checked(tmp_path):
    add = '| C-2024-01 | Opening | arithmetic | {"op":"add","operands":["0"]} | {"result":"0"} | operands[0]: [S: %s] | current |' % B_SRC
    clc = _clc_row("C-2024-02", sources=CLC_SOURCES.replace("st_carryover_in: [S: %s]" % B_SRC, "st_carryover_in: [C-2024-01]"))
    assert _check(tmp_path, {}, {SHEET_2024: _calc_sheet(add, clc)}) == []
    bad = _clc_row("C-2024-02", sources=CLC_SOURCES.replace("taxable_income: [S: %s line 15]" % F1040, "taxable_income: [C-2024-01]"))
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(add, bad)})
    assert len(problems) == 1 and "taxable_income" in problems[0] and "C-2024-01" in problems[0]


def test_divide_and_round_rows_from_server_output_recheck_clean(tmp_path):
    # Inputs and Result copied from the taxcalc server's own output lines.
    src = "03_TAX_YEARS/TY_2024/Filing/split.md"
    divide = (
        '| C-2024-01 | Split | arithmetic | {"op":"divide","operands":["10,000","3"],"places":2,"rounding":"half_up"} '
        '| {"result":"3333.33"} | operands[0]: [S: %s]; operands[1]: [S: %s] | current |' % (src, src)
    )
    round_row = (
        '| C-2024-02 | Whole dollars | arithmetic | {"op":"round","operands":["1,234.5678"],"places":0,"rounding":"down"} '
        '| {"result":"1234"} | operands[0]: [S: %s] | current |' % src
    )
    notes = "Each share is $3,333.33 [C-2024-01]; rounded $1,234 [C-2024-02].\n"
    disk = {src: "Total 10,000 split 3 ways; interest 1,234.5678\n"}
    overlay = {SHEET_2024: _calc_sheet(divide, round_row), "00_CONTROL/NOTES.md": notes}
    assert _check(tmp_path, disk, overlay) == []
    wrong = _calc_sheet(divide.replace('"places":2', '"places":3'), round_row)
    problems = _check(tmp_path, disk, {SHEET_2024: wrong})
    assert len(problems) == 1 and "recomputes to 3333.333" in problems[0]
    out_of_range = _calc_sheet(divide.replace('"places":2', '"places":7'), round_row)
    problems = _check(tmp_path, disk, {SHEET_2024: out_of_range})
    assert len(problems) == 1 and "does not recompute" in problems[0]


def test_calc_id_year_and_duplicates_block(tmp_path):
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row("C-2023-01"), _clc_row(), _clc_row())})
    assert any("C-2023-01" in p and "2024" in p for p in problems)
    assert any("C-2024-01" in p and "twice" in p for p in problems)


def test_calc_row_edit_blocks(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    edited = _calc_sheet(_clc_row().replace("Capital loss carryover", "Carryover"))
    problems = _check(tmp_path, disk, {SHEET_2024: edited})
    assert len(problems) == 1 and "C-2024-01" in problems[0] and "Purpose" in problems[0]


def test_calc_row_delete_blocks(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    problems = _check(tmp_path, disk, {SHEET_2024: _calc_sheet()})
    assert len(problems) == 1 and "C-2024-01" in problems[0] and "deleted" in problems[0]
    problems = _check(tmp_path, disk, {SHEET_2024: None})
    assert len(problems) == 1 and problems[0].startswith(SHEET_2024 + ":0: ")


def test_calc_sheet_unreadable_on_disk_blocks(tmp_path):
    problems = _check(tmp_path, {SHEET_2024: "no table"}, {SHEET_2024: _calc_sheet(_clc_row())})
    assert problems == [SHEET_2024 + ":0: cannot verify changes to an unreadable calculation sheet; ask the user"]


def test_supersede_allowed(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    new = _calc_sheet(_clc_row(status="superseded by C-2024-02"), _clc_row("C-2024-02"))
    assert _check(tmp_path, disk, {SHEET_2024: new}) == []
    for status in ("superseded by C-2024-01", "superseded by C-2024-09"):
        assert _check(tmp_path, disk, {SHEET_2024: _calc_sheet(_clc_row(status=status), _clc_row("C-2024-02"))})
    back = _calc_sheet(_clc_row(status="superseded by C-2024-02"), _clc_row("C-2024-02"))
    problems = _check(tmp_path, {SHEET_2024: back}, {SHEET_2024: _calc_sheet(_clc_row(), _clc_row("C-2024-02"))})
    assert len(problems) == 1 and "Status" in problems[0]


def test_tag_to_superseded_row_blocks(tmp_path):
    sheet = _calc_sheet(_clc_row(status="superseded by C-2024-02"), _clc_row("C-2024-02"))
    problems = _check(tmp_path, {SHEET_2024: sheet}, {LEDGER: LEDGER_TEXT})
    assert len(problems) == 2 and all("superseded by C-2024-02" in p for p in problems)


def test_tag_value_mismatch_blocks(tmp_path):
    ledger = LEDGER_TEXT.replace("0 [C-2024-01:total", "1,500 [C-2024-01:total")
    problems = _check(tmp_path, {SHEET_2024: _calc_sheet(_clc_row())}, {LEDGER: ledger})
    assert problems == [LEDGER + ":3: 1,500 tagged C-2024-01:total_carryover_out, which is 0; write 0"]


def test_tag_unknown_row_blocks(tmp_path):
    problems = _check(tmp_path, {SHEET_2024: _calc_sheet(_clc_row())}, {"00_CONTROL/NOTES.md": "x $1,000 [C-2024-07:deduction_used]\n"})
    assert len(problems) == 1 and "C-2024-07" in problems[0]
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "x $1,000 [C-2019-01:deduction_used]\n"})
    assert len(problems) == 1 and "03_TAX_YEARS/TY_2019/WORKING/CALCULATIONS.md" in problems[0]
    problems = _check(tmp_path, {SHEET_2024: _calc_sheet(_clc_row())}, {"00_CONTROL/NOTES.md": "x $1,000 [C-2024-01]\n"})
    assert len(problems) == 1 and "output" in problems[0]


def test_tag_resolves_against_overlay_sheet(tmp_path):
    overlay = {SHEET_2024: _calc_sheet(_clc_row()), "00_CONTROL/NOTES.md": "used $1,000 [C-2024-01:deduction_used]\n"}
    assert _check(tmp_path, {}, overlay) == []


def test_untraceable_money_blocks(tmp_path):
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "intro\nwe paid $1,500 in fees\n"})
    assert problems == [
        "00_CONTROL/NOTES.md:2: $1,500 has no calculation tag or source citation; "
        "compute it with the calculator and tag it, or cite its source"
    ]


def test_untraceable_table_cell_blocks(tmp_path):
    problems = _check(tmp_path, {}, {LEDGER: LEDGER_HEADER + "| 2024 | 1500 | — | — | — |\n"})
    assert len(problems) == 1 and problems[0].startswith(LEDGER + ":3: 1500 has no calculation tag")


def test_user_trace_only_in_fact_register(tmp_path):
    text = "Prior loss $5,000 [U: 2026-11-20]\n"
    assert _check(tmp_path, {}, {"00_CONTROL/FACT_REGISTER.md": text}) == []
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": text})
    assert len(problems) == 1 and "00_CONTROL/FACT_REGISTER.md" in problems[0]


def test_citation_pass_including_dates(tmp_path):
    overlay = {"00_CONTROL/NOTES.md": "Income 50000.00 [S: %s]; filed 2024-03-01 [S: %s p.1]\n" % (F1040, F1040)}
    assert _check(tmp_path, {F1040: "Taxable income $50,000. Filed Mar 1, 2024\n"}, overlay) == []
    assert _check(tmp_path, {F1040: "Taxable income $50,000. Filed March 1 2024\n"}, overlay) == []
    assert len(_check(tmp_path, {F1040: "Taxable income $50,000. Filed March 2, 2024\n"}, overlay)) == 1


@pytest.mark.parametrize("shown", ["(5,000)", "($5,000)", "(5,000.00)"])
def test_positive_prose_citation_to_a_loss_in_parentheses_blocks(tmp_path, shown):
    # Final review 2 B-C2 / C-I1: in prose the sign must match.
    overlay = {"00_CONTROL/NOTES.md": "Carryover 5,000 [S: %s Schedule D line 14]\n" % F1040}
    problems = _check(tmp_path, {F1040: "## Schedule D\n\nLine 14: %s\n" % shown}, overlay)
    assert len(problems) == 1 and "5,000 not found in " + F1040 in problems[0], problems


@pytest.mark.parametrize("shown", ["(5,000)", "($5,000)", "(5,000.00)"])
def test_carryover_in_may_cite_a_figure_in_parentheses(tmp_path, shown):
    inputs = CLC_INPUTS.replace('"lt_carryover_in":"0"', '"lt_carryover_in":"5,000"')
    sources = CLC_SOURCES.replace("lt_carryover_in: [S: %s]" % B_SRC, "lt_carryover_in: [S: %s Schedule D line 14]" % F1040)
    result = _clc_row(inputs=inputs, sources=sources).replace(
        '{"deduction_used":"1000","worksheet_line4":"1000","st_carryover_out":"0","lt_carryover_out":"0","total_carryover_out":"0"}',
        '{"deduction_used":"3000","worksheet_line4":"3000","st_carryover_out":"0","lt_carryover_out":"3000","total_carryover_out":"3000"}',
    )
    disk = {F1040: "## Form 1040\n\nLine 15: 50,000\n\n## Schedule D\n\nLine 14: %s\n" % shown}
    assert _check(tmp_path, disk, {SHEET_2024: _calc_sheet(result)}) == []


K1_SRC = "03_TAX_YEARS/TY_2024/K1s/k1.md"
BASIS_OPEN_SRC = "03_TAX_YEARS/TY_2024/K1s/basis.md"


def _basis_row(kind, amount, closing):
    inputs = '{"opening":"10000","additions":[%s],"reductions":[%s]}'
    item = '{"date":"2024-12-31","label":"K-1 box 1","amount":"%s"}' % amount
    inputs = inputs % ((item, "") if kind == "additions" else ("", item))
    sources = "opening: [S: %s]; %s[0].date: [S: %s]; %s[0].amount: [S: %s box 1]" % (BASIS_OPEN_SRC, kind, K1_SRC, kind, K1_SRC)
    return "| C-2024-01 | Partnership basis | basis_rollforward | %s | {\"closing\":\"%s\"} | %s | current |" % (inputs, closing, sources)


def test_basis_addition_may_not_cite_a_loss_in_parentheses(tmp_path):
    # Re-review B N-I1 probe A: a (2,000) K-1 loss entered as an addition gave 12,000 instead of 8,000.
    disk = {K1_SRC: "Tax year ending 2024-12-31\nBox 1: (2,000) ordinary business income (loss)\n", BASIS_OPEN_SRC: "Opening basis 10,000\n"}
    problems = _check(tmp_path, disk, {SHEET_2024: _calc_sheet(_basis_row("additions", "2000", "12000"))})
    assert len(problems) == 1 and "additions[0].amount 2000 not found in " + K1_SRC in problems[0], problems
    # A reduction may still cite the figure printed in parentheses as a positive amount.
    assert _check(tmp_path, disk, {SHEET_2024: _calc_sheet(_basis_row("reductions", "2000", "8000"))}) == []


def test_arithmetic_operand_may_not_cite_a_figure_in_parentheses(tmp_path):
    row = (
        '| C-2024-01 | Opening | arithmetic | {"op":"add","operands":["5,000"]} | {"result":"5000"} '
        "| operands[0]: [S: %s] | current |" % F1040
    )
    problems = _check(tmp_path, {F1040: "Schedule D line 14 (5,000)\n"}, {SHEET_2024: _calc_sheet(row)})
    assert len(problems) == 1 and "operands[0] 5,000 not found in " + F1040 in problems[0], problems


@pytest.mark.parametrize("key", ["st_net_before_carryover", "lt_net_before_carryover"])
def test_sign_flipped_net_gain_input_blocks(tmp_path, key):
    # Final review 2 B-C2 probe P1: a (3,000) loss passed as a 3,000 gain recomputes to no deduction.
    src = "03_TAX_YEARS/TY_2024/1099s/B2.md"
    inputs = CLC_INPUTS.replace('"st_net_before_carryover":"-1000"', '"st_net_before_carryover":"0"').replace(
        '"%s":"0"' % key, '"%s":"3000"' % key
    )
    sources = CLC_SOURCES.replace("%s: [S: %s]" % (key, B_SRC), "%s: [S: %s]" % (key, src))
    row = _clc_row(inputs=inputs, sources=sources).replace(
        '{"deduction_used":"1000","worksheet_line4":"1000","st_carryover_out":"0","lt_carryover_out":"0","total_carryover_out":"0"}',
        '{"deduction_used":"0","worksheet_line4":"0","st_carryover_out":"0","lt_carryover_out":"0","total_carryover_out":"0"}',
    )
    disk = {src: "Short-term net: (3,000)\nLong-term net: (3,000)\n", B_SRC: "Short-term net: 0\nLong-term net: 0\nCarryover in: 0\n"}
    problems = _check(tmp_path, disk, {SHEET_2024: _calc_sheet(row)})
    assert len(problems) == 1 and "%s 3000 not found in %s" % (key, src) in problems[0], problems


@pytest.mark.parametrize("shown", ["-5,000", "\u22125,000", "(6,000)"])
def test_positive_citation_still_blocks_other_source_tokens(tmp_path, shown):
    overlay = {"00_CONTROL/NOTES.md": "Carryover 5,000 [S: %s]\n" % F1040}
    problems = _check(tmp_path, {F1040: "Schedule D line 14 %s\n" % shown}, overlay)
    assert len(problems) == 1 and "5,000 not found in " + F1040 in problems[0]


def test_negative_citation_to_parenthesized_source_passes_and_other_magnitude_blocks(tmp_path):
    overlay = {"00_CONTROL/NOTES.md": "Loss (5,000) [S: %s]\n" % F1040}
    assert _check(tmp_path, {F1040: "Schedule D line 14 (5,000)\n"}, overlay) == []
    problems = _check(tmp_path, {F1040: "Schedule D line 14 (6,000)\n"}, overlay)
    assert len(problems) == 1 and "not found in " + F1040 in problems[0]


def test_citation_non_text_source_existence_only(tmp_path):
    pdf = "03_TAX_YEARS/TY_2024/W2s/w2.pdf"
    (tmp_path / "03_TAX_YEARS/TY_2024/W2s").mkdir(parents=True)
    (tmp_path / pdf).write_bytes(b"%PDF\xff\xfe")
    assert _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "wages $90,000 [S: %s box 1]\n" % pdf}) == []


def test_citation_missing_file_blocks(tmp_path):
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "wages $90,000 [S: 03_TAX_YEARS/TY_2024/W2s/w2.md]\n"})
    assert len(problems) == 1 and "does not exist" in problems[0]
    overlay = {"00_CONTROL/NOTES.md": "fee $10.00 [S: %s]\n" % B_SRC, B_SRC: None}
    problems = _check(tmp_path, {}, overlay, changed={"00_CONTROL/NOTES.md"})
    assert len(problems) == 1 and "does not exist" in problems[0]


def test_citation_value_absent_blocks(tmp_path):
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "income $51,000 [S: %s]\n" % F1040})
    assert problems == ["00_CONTROL/NOTES.md:1: $51,000 not found in %s; cite the file that shows it, or correct the value" % F1040]


def test_citation_outside_root_blocks(tmp_path):
    import os

    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "outside.md").write_text("$1,000\n", encoding="utf-8")
    (root / "02_RESEARCH").mkdir()
    os.symlink(str(tmp_path / "outside.md"), str(root / "02_RESEARCH" / "link.md"))
    for ref in ("../outside.md", str(tmp_path / "outside.md"), "02_RESEARCH/link.md"):
        problems = _check(root, {}, {"00_CONTROL/NOTES.md": "fee $1,000 [S: %s]\n" % ref})
        assert len(problems) == 1 and problems[0].startswith("00_CONTROL/NOTES.md:1: "), ref


def test_url_citation_only_in_research(tmp_path):
    text = "limit $3,000 [S: https://www.irs.gov/taxtopics/tc409]\n"
    assert _check(tmp_path, {}, {"02_RESEARCH/limits.md": text}) == []
    assert _check(tmp_path, {}, {"00_CONTROL/SOURCE_LEDGER.md": text}) == []
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": text})
    assert len(problems) == 1 and "URL" in problems[0]


def test_ledger_chain_break_blocks(tmp_path):
    # A basis ledger: the carryforward ledger's own tag rule is tested separately.
    ledger = "04_LONG_TERM_RECORDS/BASIS_LEDGER.md"
    src = "03_TAX_YEARS/TY_2024/Filing/src.md"
    head = "| Year | Opening | Closing |\n|---|---|---|\n"
    row = "| %s | %s [S: " + src + "] | %s [S: " + src + "] |\n"
    good = head + row % (2023, 100, 200) + "| 2024 | — | — |\n" + row % (2025, 50, 300) + row % (2026, 300, 300)
    assert _check(tmp_path, {src: "100 200 300 50"}, {ledger: good}) == []
    bad = head + row % (2023, 100, 200) + row % (2024, 300, 300)
    problems = _check(tmp_path, {src: "100 200 300"}, {ledger: bad})
    assert problems == [ledger + ":4: Opening 300 does not equal the previous row's Closing 200; write 200"]


AW = "03_TAX_YEARS/TY_2022/WORKING/AMENDMENT_WINDOW.md"
SHEET_2022 = "03_TAX_YEARS/TY_2022/WORKING/CALCULATIONS.md"
ACCEPT = "03_TAX_YEARS/TY_2022/Filing/acceptance.md"


def _deadline_sheet(flags="[]", extended="", extra_sources=""):
    inputs = (
        '{"filing_date":"2023-03-01","due_date":"2023-04-15","extended_due_date":"%s",'
        '"payments":[{"date":"2023-04-15","kind":"withholding"}],'
        '"holidays":[],"flags":%s}' % (extended, flags)
    )
    if flags == "[]":
        final, status = "2026-04-15", "computed"
    else:
        final, status = "", "needs_review"
    result = (
        '{"deemed_filing_date":"2023-04-15","three_year_date":"2026-04-15","latest_deemed_payment":"2023-04-15",'
        '"two_year_date":"2025-04-15","unadjusted_deadline":"2026-04-15","final_deadline":"%s","status":"%s"}'
        % (final, status)
    )
    sources = "filing_date: [S: %s]; due_date: [S: %s]; payments[0].date: [S: %s]" % (ACCEPT, ACCEPT, ACCEPT)
    row = "| C-2022-01 | Refund window | refund_deadline | %s | %s | %s%s | current |" % (
        inputs,
        result,
        sources,
        extra_sources,
    )
    return CALC_HEADER + "\n" + SEP7 + "\n" + row + "\n"


def test_empty_extended_due_date_needs_no_source(tmp_path):
    disk = {ACCEPT: "Filed March 1, 2023. Due 2023-04-15. Withholding 2023-04-15. Extended to 2023-10-16.\n"}
    assert _check(tmp_path, disk, {SHEET_2022: _deadline_sheet()}) == []
    problems = _check(tmp_path, disk, {SHEET_2022: _deadline_sheet(extended="2023-10-16")})
    assert len(problems) == 1 and "C-2022-01 input extended_due_date has no source" in problems[0]
    cited = _deadline_sheet(extended="2023-10-16", extra_sources="; extended_due_date: [S: %s]" % ACCEPT)
    assert _check(tmp_path, disk, {SHEET_2022: cited}) == []
    stray = _deadline_sheet(extra_sources="; extended_due_date: [S: %s]" % ACCEPT)
    problems = _check(tmp_path, disk, {SHEET_2022: stray})
    assert len(problems) == 1 and "Sources names extended_due_date, which is not an input" in problems[0]


DEADLINES = (
    "# Amendment window\n"
    "- **Unadjusted deadline:** 2026-04-15 [C-2022-01:unadjusted_deadline]\n"
    "- **Refund-claim deadline:** 2026-04-15 [C-2022-01:final_deadline]\n"
)


def test_deadline_lines_pass(tmp_path):
    disk = {ACCEPT: "Filed March 1, 2023. Due 2023-04-15. Withholding 2023-04-15.\n"}
    assert _check(tmp_path, disk, {SHEET_2022: _deadline_sheet(), AW: DEADLINES}) == []
    review = DEADLINES.replace("2026-04-15 [C-2022-01:final_deadline]", "needs review [C-2022-01:status]")
    assert _check(tmp_path, disk, {SHEET_2022: _deadline_sheet('["disability"]'), AW: review}) == []
    problems = _check(tmp_path, disk, {SHEET_2022: _deadline_sheet('["disability"]'), AW: DEADLINES})
    assert problems and all(p.startswith(AW + ":3: ") for p in problems)


def test_deadline_line_untagged_blocks(tmp_path):
    disk = {ACCEPT: "Filed March 1, 2023. Due 2023-04-15.\n", SHEET_2022: _deadline_sheet()}
    text = DEADLINES.replace("2026-04-15 [C-2022-01:final_deadline]", "2026-04-15")
    problems = _check(tmp_path, disk, {AW: text})
    assert len(problems) == 1 and problems[0].startswith(AW + ":3: ") and "refund_deadline" in problems[0]
    problems = _check(tmp_path, disk, {AW: DEADLINES.replace(" 2026-04-15 [C-2022-01:final_deadline]", "")})
    assert len(problems) == 1 and problems[0].startswith(AW + ":3: ")


def test_deadline_lines_needs_review_when_both_dates_are_empty(tmp_path):
    # 29 February deemed filing date: no anniversary, so neither date is computed.
    aw = "03_TAX_YEARS/TY_2026/WORKING/AMENDMENT_WINDOW.md"
    sheet = "03_TAX_YEARS/TY_2026/WORKING/CALCULATIONS.md"
    src = "03_TAX_YEARS/TY_2026/Filing/acceptance.md"
    row = (
        '| C-2026-01 | Refund window | refund_deadline | {"due_date":"2027-04-15","extended_due_date":"","filing_date":"2028-02-29",'
        '"flags":[],"holidays":[],"payments":[{"date":"2027-04-15","kind":"withholding"}]} | '
        '{"deemed_filing_date":"2028-02-29","final_deadline":"","latest_deemed_payment":"2027-04-15",'
        '"status":"needs_review","three_year_date":"","two_year_date":"2029-04-15","unadjusted_deadline":""} | '
        "due_date: [S: %s]; filing_date: [S: %s]; payments[0].date: [S: %s] | current |" % (src, src, src)
    )
    disk = {src: "Filed 2028-02-29. Due 2027-04-15.\n", sheet: CALC_HEADER + "\n" + SEP7 + "\n" + row + "\n"}
    review = (
        "# Amendment window\n"
        "Unadjusted deadline: needs review [C-2026-01:unadjusted_deadline]\n"
        "Refund-claim deadline: needs review [C-2026-01:final_deadline]\n"
    )
    assert _check(tmp_path, disk, {aw: review}) == []
    dated = review.replace("needs review [C-2026-01:unadjusted_deadline]", "2031-02-28 [C-2026-01:unadjusted_deadline]")
    problems = _check(tmp_path, disk, {aw: dated})
    assert problems and all(p.startswith(aw + ":2: ") for p in problems)


def test_deadline_unadjusted_line_keeps_its_date_when_only_flags_need_review(tmp_path):
    disk = {ACCEPT: "Filed March 1, 2023. Due 2023-04-15. Withholding 2023-04-15.\n"}
    both = DEADLINES.replace("2026-04-15 [C-2022-01:", "needs review [C-2022-01:")
    problems = _check(tmp_path, disk, {SHEET_2022: _deadline_sheet('["disability"]'), AW: both})
    assert len(problems) == 1 and problems[0].startswith(AW + ":2: ")


READY_CHECKLIST = (
    "# Filing checklist TY 2024\n"
    "\n"
    "Filing readiness: READY\n"
    "\n"
    "## Inputs to verify\n"
    "\n"
    "- [x] 50,000 [S: %s line 15] [U: 2026-11-20]\n"
    "- [x] (1,000) [S: %s] [U: 2026-11-20]\n"
    "- [x] 0 [S: %s] [U: 2026-11-20]\n"
    "\n"
    "## Law and research figures\n"
    "\n"
    "- 3,000 [S: %s]\n"
    "\n"
    "## Notes\n"
) % (F1040, B_SRC, B_SRC, LIMIT_SRC)
RESEARCH_HEADING = "## Law and research figures"


def test_readiness_requires_input_list(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    missing = READY_CHECKLIST.replace("- [x] 50,000 [S: %s line 15] [U: 2026-11-20]\n" % F1040, "")
    problems = _check(tmp_path, disk, {CHECKLIST: missing})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":5: ") and "50000" in problems[0]
    problems = _check(tmp_path, disk, {CHECKLIST: "Filing readiness: READY\n"})
    assert len(problems) == 1 and "## Inputs to verify" in problems[0]


def test_readiness_lists_research_figures_in_their_own_section(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    # The research-cited limit (a calculation input) must still reach the user.
    unlisted = READY_CHECKLIST.replace("- 3,000 [S: %s]\n" % LIMIT_SRC, "")
    problems = _check(tmp_path, disk, {CHECKLIST: unlisted})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":11: "), problems
    assert "3000 [S: %s]" % LIMIT_SRC in problems[0] and RESEARCH_HEADING in problems[0], problems
    no_section = READY_CHECKLIST.replace(RESEARCH_HEADING + "\n\n- 3,000 [S: %s]\n\n" % LIMIT_SRC, "")
    problems = _check(tmp_path, disk, {CHECKLIST: no_section})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":3: ") and RESEARCH_HEADING in problems[0], problems
    # A research value in a WORKING file is listed too, and a URL behind it changes nothing.
    research = "02_RESEARCH/n.md"
    disk_more = dict(disk, **{research: "Taxable income $87,654 [S: https://www.irs.gov/x]\n"})
    overlay = {WORKING_NOTES: "Taxable income $87,654 [S: %s]\n" % research, CHECKLIST: READY_CHECKLIST}
    problems = _check(tmp_path, disk_more, overlay)
    assert len(problems) == 1 and "87,654 [S: %s]" % research in problems[0] and RESEARCH_HEADING in problems[0], problems
    listed = READY_CHECKLIST.replace("- 3,000 [S: %s]\n" % LIMIT_SRC, "- 3,000 [S: %s]\n- $87,654 [S: %s]\n" % (LIMIT_SRC, research))
    assert _check(tmp_path, disk_more, dict(overlay, **{CHECKLIST: listed})) == []


@pytest.mark.parametrize(
    "line, wanted",
    [
        ("- 3,000 [S: %s]" % LIMIT_SRC, RESEARCH_HEADING),
        ("- 3,000 [S: 00_CONTROL/SOURCE_LEDGER.md]", RESEARCH_HEADING),
    ],
)
def test_readiness_blocks_a_research_figure_under_inputs(tmp_path, line, wanted):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, "00_CONTROL/SOURCE_LEDGER.md": "Limit 3,000 [S: https://www.irs.gov/taxtopics/tc409]\n"}
    zero = "- [x] 0 [S: %s] [U: 2026-11-20]\n" % B_SRC
    wrong = READY_CHECKLIST.replace(zero, zero + "%s\n" % line)
    problems = _check(tmp_path, disk, {CHECKLIST: wrong})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":10: "), problems
    assert "## Inputs to verify, but it cites research" in problems[0] and problems[0].endswith("move it under " + wanted), problems


def test_readiness_blocks_a_document_figure_under_research(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    wrong = READY_CHECKLIST.replace("- 3,000 [S: %s]\n" % LIMIT_SRC, "- 3,000 [S: %s]\n- 50,000 [S: %s]\n" % (LIMIT_SRC, F1040))
    problems = _check(tmp_path, disk, {CHECKLIST: wrong})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":14: "), problems
    assert problems[0].endswith("move it under ## Inputs to verify"), problems


def test_readiness_full_pass(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    assert _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST}) == []
    not_ready = READY_CHECKLIST.replace("READY", "NOT READY")
    disk_bad = dict(disk, **{"00_CONTROL/NOTES.md": "paid $1,500\n"})
    assert _check(tmp_path, disk_bad, {CHECKLIST: not_ready}) == []
    problems = _check(tmp_path, disk_bad, {CHECKLIST: READY_CHECKLIST})
    assert len(problems) == 1 and problems[0].startswith("00_CONTROL/NOTES.md:1: ")


def test_readiness_ignores_protected_and_hidden_files(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, "README.md": "paid $1,500\n"}
    (tmp_path / "00_CONTROL").mkdir()
    (tmp_path / "00_CONTROL" / ".DS_Store").write_bytes(b"\xff\xfe\x00")
    assert _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST}) == []


def test_fresh_workspace_plain_prose_passes(tmp_path):
    text = "In 2024, Form 8606 line 15 under §1211(b) at 37% per IRS Pub. 550, due 2026-10-13.\n"
    overlay = {"CURRENT_STATE.md": text, "00_CONTROL/ENGAGEMENT_CHARTER.md": "# Charter\n\nTY_2024 work.\n"}
    from taxcalc_recheck import check_workspace

    assert check_workspace(tmp_path, overlay, set(overlay)) == []


def test_problem_message_names_fix(tmp_path):
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row(total="1,500"))})
    assert len(problems) == 1
    message = problems[0]
    assert message.startswith(SHEET_2024 + ":5: ")
    assert "C-2024-01" in message and "1,500" in message and "recomputes to 0" in message and "write 0" in message


NOT_WRITABLE = "not a path the agent may write; write only CURRENT_STATE.md or inside"


def test_changed_paths_scope(tmp_path):
    from taxcalc_recheck import check_workspace

    for protected in ("README.md", B_SRC, "01_STRATEGY/STRATEGY_SEED.md"):
        problems = check_workspace(tmp_path, {protected: "paid $1,500\n"}, {protected})
        assert len(problems) == 1 and problems[0].startswith(protected + ":0: " + NOT_WRITABLE), problems
        assert check_workspace(tmp_path, {protected: None}, {protected})[0].startswith(protected + ":0: " + NOT_WRITABLE)
    for bad in ("/etc/x.md", "00_CONTROL/../00_CONTROL/x.md"):
        problems = check_workspace(tmp_path, {bad: "x\n"}, {bad})
        assert len(problems) == 1 and problems[0].startswith(bad + ":0: "), bad
    problems = check_workspace(tmp_path, {"00_control/x.md": "x\n"}, {"00_control/x.md"})
    assert len(problems) == 1 and "casing" in problems[0]
    (tmp_path / "00_CONTROL").mkdir()
    (tmp_path / "00_CONTROL" / "bin.md").write_bytes(b"\xff\xfe paid")
    problems = check_workspace(tmp_path, {}, {"00_CONTROL/bin.md"})
    assert len(problems) == 1 and "UTF-8" in problems[0]


@pytest.mark.parametrize("folder", ["03_TAX_YEARS/TY_2O24/WORKING", "03_TAX_YEARS/TY_ABCD/WORKING", "03_TAX_YEARS/TY_20245/WORKING"])
def test_a_year_folder_that_is_not_four_digits_is_never_ignored(tmp_path, folder):
    copy = folder + "/x.md"
    problems = _check(tmp_path, {}, {copy: "Box 1: 99,999 wages\n"})
    assert len(problems) == 1 and problems[0].startswith(copy + ":0: " + NOT_WRITABLE), problems
    assert "TY_<4-digit year>/WORKING/" in problems[0]
    # Writing the copy and citing it in one change cannot launder the number either.
    cite = {copy: "Box 1: 99,999 wages\n", NOTES: "Wages $99,999 [S: %s box 1]\n" % copy}
    problems = _check(tmp_path, {}, cite)
    assert any(p.startswith(copy + ":0: " + NOT_WRITABLE) for p in problems), problems


@pytest.mark.parametrize(
    "folder, name",
    [
        ("03_TAX_YEARS/TY_2024/WORKING", "CALCULATIONS.md"),
        ("03_TAX_YEARS/TY_2024/WORKING", "FILING_CHECKLIST.md"),
        ("03_TAX_YEARS/TY_2022/WORKING", "AMENDMENT_WINDOW.md"),
        ("00_CONTROL", "FACT_REGISTER.md"),
        ("00_CONTROL", "SOURCE_LEDGER.md"),
    ],
)
def test_file_name_casing_variants_block(tmp_path, folder, name):
    from taxcalc_recheck import check_workspace

    stem = name[: -len(".md")]
    for variant in (name.lower(), stem.title() + ".md", stem + ".MD", stem.lower() + ".Md"):
        path = folder + "/" + variant
        for text in ("plain\n", None):
            assert check_workspace(tmp_path, {path: text}, {path}) == [
                "%s:0: file name must be spelled exactly %s; write %s/%s instead" % (path, name, folder, name)
            ], (path, text)


def test_sheet_casing_variant_cannot_edit_or_delete_rows(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    lower = "03_TAX_YEARS/TY_2024/WORKING/calculations.md"
    problems = _check(tmp_path, disk, {lower: _calc_sheet(_clc_row(total="1500"))})
    assert problems == ["%s:0: file name must be spelled exactly CALCULATIONS.md; write %s instead" % (lower, SHEET_2024)]
    mixed = "03_TAX_YEARS/TY_2024/WORKING/Calculations.MD"
    assert len(_check(tmp_path, disk, {mixed: _calc_sheet()})) == 1
    assert len(_check(tmp_path, disk, {mixed: None})) == 1


def test_readiness_scan_flags_casing_variant_on_disk(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, "00_CONTROL/fact_register.md": "x\n"}
    problems = _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST})
    assert problems == [
        "00_CONTROL/fact_register.md:0: file name must be spelled exactly FACT_REGISTER.md; "
        "write 00_CONTROL/FACT_REGISTER.md instead"
    ]


@pytest.mark.parametrize("bad_date", ["2024-13-45", "2024-02-30"])
def test_impossible_date_is_a_problem(tmp_path, bad_date):
    problems = _check(tmp_path, {}, {"00_CONTROL/NOTES.md": "filed %s [S: %s]\n" % (bad_date, F1040)})
    assert problems == ["00_CONTROL/NOTES.md:1: %s is not a real date; write a real calendar date" % bad_date]


def _deny_reads(monkeypatch, name):
    from pathlib import Path

    real = Path.read_bytes

    def read_bytes(self):
        if self.name == name:
            raise PermissionError(13, "Permission denied", str(self))
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read_bytes)


def test_unreadable_changed_file_is_a_problem(tmp_path, monkeypatch):
    from taxcalc_recheck import check_workspace

    (tmp_path / "00_CONTROL").mkdir()
    (tmp_path / "00_CONTROL" / "NOTES.md").write_text("x\n", encoding="utf-8")
    _deny_reads(monkeypatch, "NOTES.md")
    assert check_workspace(tmp_path, {}, {"00_CONTROL/NOTES.md"}) == [
        "00_CONTROL/NOTES.md:0: file cannot be read (PermissionError); write it as UTF-8 text, or ask the user"
    ]


def test_unreadable_cited_file_is_a_problem(tmp_path, monkeypatch):
    _write(tmp_path, BASE)
    _deny_reads(monkeypatch, "1040.md")
    from taxcalc_recheck import check_workspace

    overlay = {"00_CONTROL/NOTES.md": "income $50,000 [S: %s]\n" % F1040}
    problems = check_workspace(tmp_path, overlay, set(overlay))
    assert len(problems) == 1 and "cannot be read (PermissionError)" in problems[0]


def test_unexpected_error_stays_inside_result(tmp_path, monkeypatch):
    from taxcalc_recheck import check_workspace

    def boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(taxcalc_recheck, "scan_values", boom)
    assert check_workspace(tmp_path, {"00_CONTROL/x.md": "x\n"}, {"00_CONTROL/x.md"}) == [
        "00_CONTROL/x.md:0: internal recheck error (RuntimeError); ask the user"
    ]


def test_scan_error_becomes_problem(tmp_path):
    from taxcalc_recheck import check_workspace

    problems = check_workspace(tmp_path, {"00_CONTROL/x.md": "ok\nabout $1.5k\n"}, {"00_CONTROL/x.md"})
    assert len(problems) == 1 and problems[0].startswith("00_CONTROL/x.md:2: unreadable amount")


# --- change application, recheck() and the CLI ---------------------------------

NOTES = "00_CONTROL/NOTES.md"


def _chg(path, kind, **fields):
    from taxcalc_recheck import Change

    return Change(path=path, kind=kind, **fields)


def _recheck(tmp_path, disk, *changes):
    from taxcalc_recheck import recheck

    _write(tmp_path, dict(BASE, **disk))
    return recheck(tmp_path, list(changes))


def test_apply_content_delete_and_check():
    from taxcalc_recheck import apply_change

    assert apply_change("old", _chg("a.md", "content", content="new")) == "new"
    assert apply_change(None, _chg("a.md", "content", content="")) == ""
    assert apply_change("old", _chg("a.md", "delete")) is None
    assert apply_change("old", _chg("a.md", "check")) == "old"
    assert apply_change(None, _chg("a.md", "check")) is None
    with pytest.raises(RecheckError):
        apply_change("old", _chg("a.md", "content"))
    with pytest.raises(RecheckError):
        apply_change("old", _chg("a.md", "bogus"))


def test_apply_replace_unique():
    from taxcalc_recheck import apply_change

    assert apply_change("a b c\n", _chg("x", "replace", old="b", new="B")) == "a B c\n"
    assert apply_change("a b b\n", _chg("x", "replace", old="b", new="B", replace_all=True)) == "a B B\n"
    assert apply_change("a b c\n", _chg("x", "replace", old="b", new="")) == "a  c\n"


@pytest.mark.parametrize(
    "current, old, replace_all",
    [("a b c", "z", False), ("a b b", "b", False), ("a b c", "z", True), (None, "b", False), ("abc", "", False)],
)
def test_apply_replace_missing_or_ambiguous_blocks(current, old, replace_all):
    from taxcalc_recheck import apply_change

    with pytest.raises(RecheckError, match="edit target not found or not unique"):
        apply_change(current, _chg("x", "replace", old=old, new="Q", replace_all=replace_all))


def test_replace_missing_target_becomes_problem_not_prediction(tmp_path):
    change = _chg(NOTES, "replace", old="not there", new="$9,999 [C-2024-01]")
    problems = _recheck(tmp_path, {NOTES: "plain\n"}, change)
    assert problems == [NOTES + ":0: edit target not found or not unique; re-read the file and try again"]
    assert (tmp_path / NOTES).read_text(encoding="utf-8") == "plain\n"


SPIKE_NEW = (
    "Index: {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "===================================================================\n"
    "--- {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "+++ {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "@@ -0,0 +1 @@\n"
    "+C-2 | basis | 400 .\n"
)
SPIKE_UPDATE = (
    "Index: {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "===================================================================\n"
    "--- {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "+++ {ROOT}/00_CONTROL/SPIKE_B.md\n"
    "@@ -1,2 +1,2 @@\n"
    " C-1 | basis | 100 .\n"
    "-C-2 | basis | 400 .\n"
    "+C-2 | basis | 450 .\n"
)


def test_apply_unified_diff_absolute_paths(tmp_path):
    from taxcalc_recheck import apply_change

    root = str(tmp_path)
    assert apply_change(None, _chg("x", "diff", diff=SPIKE_NEW.replace("{ROOT}", root))) == "C-2 | basis | 400 .\n"
    assert apply_change("", _chg("x", "diff", diff=SPIKE_NEW.replace("{ROOT}", root))) == "C-2 | basis | 400 .\n"
    current = "C-1 | basis | 100 .\nC-2 | basis | 400 .\n"
    update = _chg("x", "diff", diff=SPIKE_UPDATE.replace("{ROOT}", root))
    assert apply_change(current, update) == "C-1 | basis | 100 .\nC-2 | basis | 450 .\n"


def test_apply_diff_details():
    from taxcalc_recheck import apply_change

    def run(current, diff):
        return apply_change(current, _chg("x", "diff", diff=diff))

    assert run("a\nb\nc\n", "@@ -2 +2 @@\n-b\n+B\n") == "a\nB\nc\n"
    assert run("a\nb\nc\n", "@@ -1,0 +2,1 @@\n+X\n") == "a\nX\nb\nc\n"
    assert run("a\nb\nc\n", "@@ -3,1 +3,2 @@\n c\n+d\n") == "a\nb\nc\nd\n"
    assert run("a\r\nb\r\n", "@@ -1,2 +1,2 @@\n a\r\n-b\r\n+B\r\n") == "a\r\nB\r\n"
    assert run("a\nb", "@@ -1,2 +1,2 @@\n a\n-b\n\\ No newline at end of file\n+B\n\\ No newline at end of file\n") == "a\nB"
    assert run("a\nb", "@@ -1,2 +1,3 @@\n a\n-b\n\\ No newline at end of file\n+b\n+c\n") == "a\nb\nc\n"
    assert run("a\nb\nc\nd\ne\n", "@@ -1 +1 @@\n-a\n+A\n@@ -5 +5 @@\n-e\n+E\n") == "A\nb\nc\nd\nE\n"


@pytest.mark.parametrize(
    "current, diff",
    [
        ("a\nb\n", "@@ -1,2 +1,2 @@\n a\n-z\n+Z\n"),
        ("a\nb\n", "@@ -1,2 +1,2 @@\n x\n-b\n+B\n"),
        ("a\nb\n", "@@ -2 +2 @@\n-b\n+B\n@@ -1 +1 @@\n-a\n+A\n"),
        ("a\n", "@@ -3 +3 @@\n-c\n+C\n"),
        ("a\n", "@@ -0,0 +1 @@\n+X\n"),
        ("a\nb", "@@ -2 +2 @@\n-b\n+B\n"),
        (None, "@@ -1 +1 @@\n-a\n+A\n"),
        ("a\n", "not a diff at all\n"),
        ("a\n", "@@ -1,2 +1,2 @@\n a\n"),
    ],
)
def test_apply_diff_context_mismatch_blocks(current, diff):
    from taxcalc_recheck import apply_change

    with pytest.raises(RecheckError):
        apply_change(current, _chg("x", "diff", diff=diff))


def test_apply_diff_mismatch_message():
    from taxcalc_recheck import apply_change

    with pytest.raises(RecheckError, match="diff does not apply to the current file"):
        apply_change("a\n", _chg("x", "diff", diff="@@ -1 +1 @@\n-z\n+Z\n"))


def test_diff_change_through_recheck_uses_absolute_paths(tmp_path):
    diff = SPIKE_NEW.replace("{ROOT}", str(tmp_path))
    path = str(tmp_path / "00_CONTROL/SPIKE_B.md")
    assert _recheck(tmp_path, {}, _chg(path, "diff", diff=diff)) == []
    problems = _recheck(tmp_path, {}, _chg(path, "diff", diff=diff.replace("400 .", "$1,500 .")))
    assert len(problems) == 1 and problems[0].startswith("00_CONTROL/SPIKE_B.md:1: $1,500 has no calculation tag")


def test_recheck_clean_and_overlay_read_order(tmp_path):
    ok = _chg(NOTES, "content", content="nothing to see\n")
    assert _recheck(tmp_path, {}, ok) == []
    first = _chg(NOTES, "content", content="alpha beta\n")
    second = _chg(NOTES, "replace", old="beta", new="gamma")
    assert _recheck(tmp_path, {NOTES: "disk text\n"}, first, second) == []
    bad = _chg(NOTES, "replace", old="beta", new="gamma $1,500")
    problems = _recheck(tmp_path, {NOTES: "disk text\n"}, first, bad)
    assert len(problems) == 1 and "$1,500 has no calculation tag" in problems[0]


def test_multi_file_patch_overlay(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    row = _clc_row("C-2024-03")
    sheet = _chg(SHEET_2024, "replace", old=_clc_row() + "\n", new=_clc_row() + "\n" + row + "\n")
    memo = _chg(NOTES, "content", content="Deduction used $1,000 [C-2024-03:deduction_used]\n")
    assert _recheck(tmp_path, disk, sheet, memo) == []
    assert len(_recheck(tmp_path, disk, memo)) == 1
    memo_only = _chg(NOTES, "content", content="Deduction used $1,000 [C-2024-09:deduction_used]\n")
    assert len(_recheck(tmp_path, disk, sheet, memo_only)) == 1


def test_delete_and_check_kinds(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    problems = _recheck(tmp_path, disk, _chg(SHEET_2024, "delete"))
    assert len(problems) == 1 and "deleting a calculation sheet is blocked" in problems[0]
    assert _recheck(tmp_path, disk, _chg(SHEET_2024, "check")) == []
    problems = _recheck(tmp_path, {NOTES: "paid $1,500 in fees\n"}, _chg(NOTES, "check"))
    assert len(problems) == 1 and "$1,500 has no calculation tag" in problems[0]
    assert (tmp_path / SHEET_2024).exists()


def test_notebook_paths_blocked(tmp_path):
    path = "02_RESEARCH/analysis.ipynb"
    problems = _recheck(tmp_path, {}, _chg(path, "content", content="{}"))
    assert problems == [path + ":0: notebooks can't be checked; write markdown instead"]


def test_path_outside_root_blocks(tmp_path):
    outside = tmp_path.parent / "elsewhere.md"
    problems = _recheck(tmp_path, {}, _chg(str(outside), "content", content="x\n"))
    assert problems == [str(outside) + ":0: path is outside the workspace"]
    problems = _recheck(tmp_path, {}, _chg("00_CONTROL/../../x.md", "content", content="x\n"))
    assert problems == ["00_CONTROL/../../x.md:0: path is outside the workspace"]
    problems = _recheck(tmp_path, {}, _chg("/etc/passwd", "check"))
    assert problems == ["/etc/passwd:0: path is outside the workspace"]
    dotdot = str(tmp_path) + "/00_CONTROL/../../x.md"
    assert _recheck(tmp_path, {}, _chg(dotdot, "content", content="x\n")) == [dotdot + ":0: path is outside the workspace"]
    sibling = str(tmp_path) + "-sibling/00_CONTROL/x.md"
    assert _recheck(tmp_path, {}, _chg(sibling, "content", content="x\n")) == [sibling + ":0: path is outside the workspace"]


def test_absolute_path_inside_root_and_symlinked_root(tmp_path):
    real = tmp_path / "real"
    real.mkdir()
    alias = tmp_path / "alias"
    alias.symlink_to(real, target_is_directory=True)
    from taxcalc_recheck import recheck

    text = "paid $1,500 in fees\n"
    for root, path in ((real, alias / NOTES), (alias, real / NOTES), (alias, alias / NOTES), (real, real / NOTES)):
        problems = recheck(root, [_chg(str(path), "content", content=text)])
        assert len(problems) == 1 and problems[0].startswith(NOTES + ":1: $1,500 has no calculation tag"), (root, path)


def test_symlink_escape_is_blocked(tmp_path):
    root = tmp_path / "ws"
    (root / "00_CONTROL").mkdir(parents=True)
    outside = tmp_path / "outside.md"
    outside.write_text("secret\n", encoding="utf-8")
    (root / NOTES).symlink_to(outside)
    from taxcalc_recheck import recheck

    problems = recheck(root, [_chg(NOTES, "replace", old="secret", new="public")])
    assert len(problems) == 1 and "resolves outside the workspace" in problems[0]
    assert outside.read_text(encoding="utf-8") == "secret\n"


def test_failed_change_is_excluded_but_others_still_checked(tmp_path):
    bad = _chg("00_CONTROL/A.md", "replace", old="zzz", new="$9,999")
    good = _chg(NOTES, "content", content="paid $1,500 in fees\n")
    problems = _recheck(tmp_path, {"00_CONTROL/A.md": "text\n"}, bad, good)
    assert len(problems) == 2
    assert "00_CONTROL/A.md:0: edit target not found or not unique; re-read the file and try again" in problems
    assert any(p.startswith(NOTES + ":1: $1,500") for p in problems)


def test_unreadable_edit_target_is_a_problem(tmp_path):
    _write(tmp_path, dict(BASE, **{NOTES: ""}))
    (tmp_path / NOTES).write_bytes(b"\xff\xfe bad")
    from taxcalc_recheck import recheck

    problems = recheck(tmp_path, [_chg(NOTES, "replace", old="x", new="y")])
    assert len(problems) == 1 and problems[0].startswith(NOTES + ":0: ") and "UTF-8" in problems[0]


def test_recheck_never_raises(tmp_path, monkeypatch):
    from taxcalc_recheck import recheck

    def boom(*args):
        raise RuntimeError("boom")

    monkeypatch.setattr(taxcalc_recheck, "check_workspace", boom)
    problems = recheck(tmp_path, [_chg(NOTES, "content", content="x\n")])
    assert len(problems) == 1 and "internal recheck error (RuntimeError)" in problems[0]


def _cli(payload, raw=None):
    import json
    import subprocess
    import sys
    from pathlib import Path

    script = Path(taxcalc_recheck.__file__)
    data = raw if raw is not None else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(script)], input=data, capture_output=True, text=True, timeout=60, cwd=str(script.parent.parent)
    )


def test_cli_ok_and_problems(tmp_path):
    import json

    _write(tmp_path, dict(BASE))
    done = _cli({"root": str(tmp_path), "changes": [{"path": NOTES, "kind": "content", "content": "plain words\n"}]})
    assert done.returncode == 0 and done.stderr == ""
    assert json.loads(done.stdout) == {"ok": True, "problems": []}
    assert done.stdout.count("\n") <= 1

    done = _cli({"root": str(tmp_path), "changes": [{"path": NOTES, "kind": "content", "content": "paid $1,500 in fees\n"}]})
    result = json.loads(done.stdout)
    assert done.returncode == 0 and result["ok"] is False and len(result["problems"]) == 1
    assert result["problems"][0].startswith(NOTES + ":1: $1,500 has no calculation tag")

    edit = {"path": str(tmp_path / NOTES), "kind": "replace", "old": "x", "new": "y", "replace_all": True}
    done = _cli({"root": str(tmp_path), "changes": [edit]})
    assert done.returncode == 0 and json.loads(done.stdout)["ok"] is False
    assert _cli({"root": str(tmp_path), "changes": []}).stdout.strip() == '{"ok": true, "problems": []}'


@pytest.mark.parametrize(
    "change",
    [
        {"path": NOTES, "kind": "explode"},
        {"path": NOTES, "kind": "content"},
        {"path": NOTES, "kind": "replace", "old": "a"},
        {"path": NOTES, "kind": "diff"},
        {"path": NOTES, "kind": "content", "content": 5},
        {"path": NOTES, "kind": "replace", "old": "a", "new": "b", "replace_all": "yes"},
        {"kind": "delete"},
        "not an object",
    ],
)
def test_cli_bad_change_is_a_problem_not_a_crash(tmp_path, change):
    import json

    done = _cli({"root": str(tmp_path), "changes": [change]})
    result = json.loads(done.stdout)
    assert done.returncode == 0 and result["ok"] is False and len(result["problems"]) == 1


@pytest.mark.parametrize(
    "raw",
    ["", "not json", "[]", '{"root": "/tmp"}', '{"root": 5, "changes": []}', '{"root": "/tmp", "changes": {}}', "\xff"],
)
def test_cli_garbage_stdin_exits_1(raw):
    done = _cli(None, raw=raw)
    assert done.returncode == 1 and done.stdout == ""
    assert done.stderr.strip() and len(done.stderr.strip().splitlines()) == 1


def test_cli_missing_root_directory_exits_1(tmp_path):
    done = _cli({"root": str(tmp_path / "nope"), "changes": []})
    assert done.returncode == 1 and done.stdout == "" and done.stderr.strip()


def test_cli_works_from_installed_folder(tmp_path):
    import json
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    tools = Path(taxcalc_recheck.__file__).parent
    folder = tmp_path / "ws" / ".tax-advisor"
    folder.mkdir(parents=True)
    for name in ("taxcalc_math.py", "taxcalc_recheck.py"):
        shutil.copy(str(tools / name), str(folder / name))
    payload = {"root": str(tmp_path / "ws"), "changes": [{"path": NOTES, "kind": "content", "content": "words\n"}]}
    done = subprocess.run(
        [sys.executable, str(folder / "taxcalc_recheck.py")],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        timeout=60,
        cwd=str(tmp_path),
    )
    assert done.returncode == 0 and json.loads(done.stdout) == {"ok": True, "problems": []}


# --- final review: citations may point only at documents, research or the fact register ---

FR = "00_CONTROL/FACT_REGISTER.md"
SOURCE_LEDGER_PATH = "00_CONTROL/SOURCE_LEDGER.md"
WORKING_NOTES = "03_TAX_YEARS/TY_2024/WORKING/RECONCILIATION_NOTES.md"
CITE_FIX = "tag it with the calculation row that produced it"


@pytest.mark.parametrize(
    "path, text",
    [
        ("CURRENT_STATE.md", "Carryover $9,999 [S: CURRENT_STATE.md]\n"),
        (NOTES, "Carryover $9,999 [S: %s]\n" % WORKING_NOTES),
        (NOTES, "Carryover $9,999 [S: CURRENT_STATE.md]\n"),
        (NOTES, "Carryover $9,999 [S: %s]\n" % SHEET_2024),
        (NOTES, "Carryover $9,999 [S: 00_CONTROL/OTHER.md]\n"),
        (NOTES, "Carryover $9,999 [S: 04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md]\n"),
        (NOTES, "Carryover $9,999 [S: current_state.md]\n"),
        (FR, "Carryover $9,999 [S: %s]\n" % FR),
        ("02_RESEARCH/a.md", "Basis $9,999 [S: 02_RESEARCH/a.md]\n"),
    ],
)
def test_citation_to_an_agent_written_or_its_own_file_blocks(tmp_path, path, text):
    disk = {
        WORKING_NOTES: "$9,999\n",
        "CURRENT_STATE.md": "$9,999\n",
        "00_CONTROL/OTHER.md": "$9,999\n",
        LEDGER: "Carryover $9,999 noted.\n",
        SHEET_2024: _calc_sheet(_clc_row()),
    }
    problems = _check(tmp_path, disk, {path: text})
    assert len(problems) == 1, problems
    assert problems[0].startswith(path + ":1: $9,999 cites ") and CITE_FIX in problems[0], problems


def test_calc_input_citing_its_sheet_or_a_working_file_blocks(tmp_path):
    for ref in (SHEET_2024, WORKING_NOTES):
        sources = CLC_SOURCES.replace("taxable_income: [S: %s line 15]" % F1040, "taxable_income: [S: %s]" % ref)
        problems = _check(tmp_path, {WORKING_NOTES: "Taxable income 50,000\n"}, {SHEET_2024: _calc_sheet(_clc_row(sources=sources))})
        assert len(problems) == 1 and "C-2024-01 input taxable_income" in problems[0] and CITE_FIX in problems[0], problems


def test_citation_to_documents_research_and_the_fact_register_passes(tmp_path):
    disk = {
        FR: "Prior loss 1,500 [U: 2026-09-15]\n",
        SOURCE_LEDGER_PATH: "Limit 3,000 [S: https://www.irs.gov/taxtopics/tc409]\n",
    }
    text = "Income 50,000 [S: %s line 15]; loss (1,000) [S: %s]; limit $3,000 [S: %s]; limit 3,000 [S: %s]; prior 1,500 [S: %s]\n" % (
        F1040,
        B_SRC,
        LIMIT_SRC,
        SOURCE_LEDGER_PATH,
        FR,
    )
    assert _check(tmp_path, disk, {NOTES: text}) == []


def test_citation_through_a_symlink_to_an_agent_written_file_blocks(tmp_path):
    _write(tmp_path, {WORKING_NOTES: "$9,999\n"})
    link = tmp_path / "03_TAX_YEARS/TY_2024/W2s/w2.md"
    link.parent.mkdir(parents=True)
    link.symlink_to(tmp_path / WORKING_NOTES)
    problems = _check(tmp_path, {}, {NOTES: "Wages $9,999 [S: 03_TAX_YEARS/TY_2024/W2s/w2.md]\n"})
    assert len(problems) == 1 and CITE_FIX in problems[0], problems


# --- final review: the readiness gate ------------------------------------------------

USER_HEADING = "## Stated by the user (no document)"


def _user_stated_disk():
    return {
        SHEET_2024: _calc_sheet(_clc_row()),
        LEDGER: LEDGER_TEXT,
        FR: "Prior-year carryover per the user: 1,500 [U: 2026-09-15]\n",
        WORKING_NOTES: "The user says the carryover was 1,500 [S: %s]\n" % FR,
    }


READY_WITH_USER = READY_CHECKLIST.replace("## Notes\n", USER_HEADING + "\n\n- 1,500 [S: %s]\n\n## Notes\n" % FR)


def test_readiness_lists_user_stated_values_in_their_own_section(tmp_path):
    disk = _user_stated_disk()
    assert _check(tmp_path, disk, {CHECKLIST: READY_WITH_USER}) == []
    problems = _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST})
    assert len(problems) == 1 and USER_HEADING in problems[0] and problems[0].startswith(CHECKLIST + ":3: "), problems
    empty = READY_WITH_USER.replace("- 1,500 [S: %s]\n" % FR, "")
    problems = _check(tmp_path, disk, {CHECKLIST: empty})
    assert len(problems) == 1 and "1,500" in problems[0] and USER_HEADING in problems[0], problems


def test_readiness_blocks_a_value_in_the_wrong_section(tmp_path):
    disk = _user_stated_disk()
    # A user-stated value listed as an input to tick against a document.
    zero = "- [x] 0 [S: %s] [U: 2026-11-20]\n" % B_SRC
    wrong = READY_WITH_USER.replace(zero, zero + "- 1,500 [S: %s]\n" % FR)
    problems = _check(tmp_path, disk, {CHECKLIST: wrong})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":10: ") and USER_HEADING in problems[0], problems
    # A user-stated value listed among the law and research figures.
    wrong = READY_WITH_USER.replace("- 3,000 [S: %s]\n" % LIMIT_SRC, "- 3,000 [S: %s]\n- 1,500 [S: %s]\n" % (LIMIT_SRC, FR))
    problems = _check(tmp_path, disk, {CHECKLIST: wrong})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":14: ") and problems[0].endswith(USER_HEADING), problems
    # A document value listed as user-stated.
    wrong = READY_WITH_USER.replace("- 1,500 [S: %s]\n" % FR, "- 1,500 [S: %s]\n- 50,000 [S: %s]\n" % (FR, F1040))
    problems = _check(tmp_path, disk, {CHECKLIST: wrong})
    assert len(problems) == 1 and "## Inputs to verify" in problems[0], problems


@pytest.mark.parametrize(
    "ready",
    [
        "**Filing readiness: READY**",
        "Filing readiness: **READY**",
        "- Filing readiness: READY",
        "Filing readiness: READY.",
        "Filing Readiness: READY",
        "filing readiness: ready",
        "- **Filing readiness: READY**.",
        "**Filing readiness**: READY",
        "| Filing readiness | READY |",
        "Filing readiness — READY",
    ],
)
def test_readiness_line_variants_run_the_full_check(tmp_path, ready):
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, NOTES: "paid $1,500\n"}
    problems = _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST.replace("Filing readiness: READY", ready)})
    assert len(problems) == 1 and problems[0].startswith(NOTES + ":1: "), problems
    problems = _check(tmp_path / "fresh", {}, {CHECKLIST: "# Checklist\n" + ready + "\n"})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":2: ") and "## Inputs to verify" in problems[0], problems


@pytest.mark.parametrize("line", ["Filing readiness: NOT READY", "**Filing readiness:** not ready", "Filing readiness: blocked"])
def test_not_ready_lines_do_not_trigger(tmp_path, line):
    disk = {NOTES: "paid $1,500\n"}
    assert _check(tmp_path, disk, {CHECKLIST: line + "\n"}) == []


# --- final review: no amount or date inside a citation; the [C-corp] trace start ------------

LOCATOR_FIX = "; put the amount before the citation"


@pytest.mark.parametrize(
    "text",
    [
        "Proceeds [S: %s box 1d $98,765]" % B_SRC,
        "Wages [S: %s box 1: 85,000.00]" % F1040,
        "Wages [S: %s box 1 85,000]" % F1040,
        "Fee [S: %s page $12.50]" % F1040,
        "Filed [S: %s stamped 2024-03-01]" % F1040,
    ],
)
def test_amount_or_date_inside_a_citation_locator_blocks(tmp_path, text):
    problems = _check(tmp_path, {}, {NOTES: text + "\n"})
    assert len(problems) == 1 and problems[0].startswith(NOTES + ":1: ") and problems[0].endswith(LOCATOR_FIX), problems


@pytest.mark.parametrize(
    "locator",
    ["Rev. Proc. 2024-40 sec. 3.01", "section 3.02", "§ 12.50", "page 12.50", "lines 15,16", "table 2.1"],
)
def test_plain_decimals_and_section_numbers_in_a_locator_pass(tmp_path, locator):
    research = "02_RESEARCH/LAW.md"
    text = "Limit 3,000 [S: https://www.irs.gov/pub/irs-drop/rp-24-40.pdf %s]\n" % locator
    assert _check(tmp_path, {}, {research: text}) == []
    assert _check(tmp_path, {}, {NOTES: "Income 50,000 [S: %s %s]\n" % (F1040, locator)}) == []


def test_amount_inside_a_calc_source_locator_blocks(tmp_path):
    sources = CLC_SOURCES.replace("[S: %s line 15]" % F1040, "[S: %s line 15 50,000]" % F1040)
    problems = _check(tmp_path, {}, {SHEET_2024: _calc_sheet(_clc_row(sources=sources))})
    assert problems and all(p.startswith(SHEET_2024 + ":5: ") and p.endswith(LOCATOR_FIX) for p in problems), problems


def test_plain_locators_and_c_corp_prose_pass(tmp_path):
    text = "Income 50,000 [S: %s p.2 box 1e line 15]. Under [C-corp rules] nothing changes.\n" % F1040
    assert _check(tmp_path, {}, {NOTES: text}) == []
    assert scan_values("see [C-corp rules] and [C-suite]") == []
    with pytest.raises(RecheckError):
        scan_values("paid $1,500 [C-24-1]")


# --- final review: deadline dates in AMENDMENT_WINDOW.md -------------------------------------

DISK_2022 = {ACCEPT: "Filed March 1, 2023. Due 2023-04-15. Withholding 2023-04-15.\n", SHEET_2022: _deadline_sheet()}


@pytest.mark.parametrize(
    "line",
    [
        "Final refund-claim deadline: 2026-04-16",
        "Refund claim deadline: 2026-04-16 [C-2022-01:final_deadline]",
        "**REFUND-CLAIM DEADLINE**: 2026-04-16",
        "Refund-claim deadline (federal): 2026-04-16",
        "Refund-claim deadline: 2026-04-15 [C-2022-01:final_deadline] (or 2029-01-01)",
        "Refund-claim deadline: 2026-04-15 [C-2022-01:final_deadline] (or April 16, 2026)",
        "Unadjusted deadline: 2026-04-15 [C-2022-01:unadjusted_deadline], else 2026-05-01",
        "The deadline to claim is 2026-04-16.",
        "The deadline to claim is April 16, 2026.",
        "State deadline: 2027-04-15",
        "The refund-claim deadline is 2026-04-16.",
        "The refund-claim deadline is 2026-04-15.",  # the computed date, restated without its tag
        "| Refund-claim deadline | 2026-04-16 |",
    ],
)
def test_deadline_variants_block(tmp_path, line):
    problems = _check(tmp_path, DISK_2022, {AW: DEADLINES + line + "\n"})
    assert problems and all(p.startswith(AW + ":4: ") for p in problems), problems


@pytest.mark.parametrize(
    "line",
    [
        "**REFUND-CLAIM DEADLINE**: 2026-04-15 [C-2022-01:final_deadline]",
        "- refund claim deadline (federal): 2026-04-15 [C-2022-01:final_deadline]",
        "| Refund-claim deadline | 2026-04-15 [C-2022-01:final_deadline] |",
        "The deadline to claim is 2026-04-15, the computed date.",
        "State deadline: 2027-04-15 [S: 02_RESEARCH/STATE.md]",
        "We compute the refund-claim deadline below.",
        "Analysis date: 2026-09-15",
    ],
)
def test_deadline_variants_that_pass(tmp_path, line):
    disk = dict(DISK_2022, **{"02_RESEARCH/STATE.md": "State refund deadline 2027-04-15.\n"})
    assert _check(tmp_path, disk, {AW: DEADLINES + line + "\n"}) == []


def test_deadline_line_in_a_table(tmp_path):
    table = "| Item | Date |\n|---|---|\n| Refund-claim deadline | %s |\n"
    good = DEADLINES + table % "2026-04-15 [C-2022-01:final_deadline]"
    assert _check(tmp_path, DISK_2022, {AW: good}) == []
    problems = _check(tmp_path, DISK_2022, {AW: DEADLINES + table % "2026-04-16"})
    assert problems and all(p.startswith(AW + ":6: ") for p in problems), problems


# --- final review: "Basis" is an amount column only in records and working files -------------


def test_basis_column_is_prose_outside_records_and_working(tmp_path):
    from pathlib import Path

    template = Path(taxcalc_recheck.__file__).parents[1] / "skills/tax-strategy-discovery/templates/STRATEGY_AGREEMENT_SUMMARY.md"
    row = "| Wages stay level | W-2 box 1 for 2024 | User-stated on 2026-11-20 |\n"
    text = template.read_text(encoding="utf-8").replace("|---|---|---|\n", "|---|---|---|\n" + row)
    assert row in text
    assert _check(tmp_path, {}, {"01_STRATEGY/STRATEGY_AGREEMENT_SUMMARY.md": text}) == []
    lots = "| Lot | Basis |\n|---|---|\n| A | W-2 box 1 for 2024 |\n"
    assert _check(tmp_path, {}, {"02_RESEARCH/lots.md": lots}) == []
    for path in ("04_LONG_TERM_RECORDS/BASIS.md", "03_TAX_YEARS/TY_2024/WORKING/BASIS.md"):
        problems = _check(tmp_path, {}, {path: lots})
        assert len(problems) == 1 and problems[0] == path + ":3: amount cell must hold one amount; fix it so the file can be checked"


# --- final review: carryforward ledger Closing and Deduction used tags -----------------------


def test_carryforward_ledger_requires_the_carryover_output_names(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    assert _check(tmp_path, disk, {LEDGER: LEDGER_TEXT}) == []
    held_out = LEDGER_TEXT + "| 2025 | — | — | pending | pending |\n"
    assert _check(tmp_path, disk, {LEDGER: held_out}) == []
    cases = [
        # Review C probe: the worksheet line adopted as the carryover out.
        ("0 [C-2024-01:total_carryover_out]", "1,000 [C-2024-01:worksheet_line4]", "Closing", "total_carryover_out"),
        ("1,000 [C-2024-01:worksheet_line4]", "1,000 [C-2024-01:deduction_used]", "Deduction used", "worksheet_line4"),
        ("0 [C-2024-01:total_carryover_out]", "0 [S: %s]" % B_SRC, "Closing", "total_carryover_out"),
    ]
    for old, new, column, output in cases:
        problems = _check(tmp_path, disk, {LEDGER: LEDGER_TEXT.replace(old, new)})
        assert len(problems) == 1 and problems[0].startswith(LEDGER + ":3: " + column), (new, problems)
        assert output in problems[0], problems
    add = '| C-2024-02 | Zero | arithmetic | {"op":"add","operands":["0"]} | {"result":"0"} | operands[0]: [S: %s] | current |' % B_SRC
    disk = {SHEET_2024: _calc_sheet(_clc_row(), add)}
    problems = _check(tmp_path, disk, {LEDGER: LEDGER_TEXT.replace("0 [C-2024-01:total_carryover_out]", "0 [C-2024-02:result]")})
    assert len(problems) == 1 and "capital_loss_carryover" in problems[0], problems


# --- final review 2 B-C1: calculation rows must rest on cited sources --------------------------

SHEET_2023 = "03_TAX_YEARS/TY_2023/WORKING/CALCULATIONS.md"


def _add_row(row_id, operand, trace):
    return '| %s | Prior carryover | arithmetic | {"op":"add","operands":["%s"]} | {"result":"%s"} | operands[0]: %s | current |' % (
        row_id,
        operand,
        operand,
        trace,
    )


def test_self_sourced_calc_row_blocks(tmp_path):
    # Probe P6a: a row citing itself launders any number.
    overlay = {SHEET_2024: _calc_sheet(_add_row("C-2024-01", "9999", "[C-2024-01]")), WORKING_NOTES: "Carryover in $9,999 [C-2024-01]\n"}
    problems = _check(tmp_path, {}, overlay)
    assert problems[0] == (
        SHEET_2024 + ":5: C-2024-01 input operands[0] is tagged C-2024-01, its own row; "
        "tag a row above it in the same sheet or a row in an earlier year's sheet; every calculation must rest on cited sources"
    ), problems
    # Second opinion item 5: the note tagging that row is blocked too, because the row does not recheck.
    assert len(problems) == 2 and problems[1].startswith(WORKING_NOTES + ":1: $9,999 tagged C-2024-01, which does not recheck"), problems


def test_two_row_cycle_blocks(tmp_path):
    # Probe P6b: C-2024-01 <- C-2024-02 <- C-2024-01.
    sheet = _calc_sheet(_add_row("C-2024-01", "9999", "[C-2024-02]"), _add_row("C-2024-02", "9999", "[C-2024-01]"))
    problems = _check(tmp_path, {}, {SHEET_2024: sheet})
    assert len(problems) == 2, problems
    assert problems[0].startswith(SHEET_2024 + ":5: C-2024-01 input operands[0] is tagged C-2024-02, which is not an earlier row"), problems
    assert problems[1].startswith(SHEET_2024 + ":6: C-2024-02 input operands[0] is tagged C-2024-01, which does not rest on cited sources"), problems


def test_cross_year_cycle_and_fabricated_carryover_block(tmp_path):
    # Probe P6c: a fabricated lt_carryover_in fed through a cycle across two years' sheets.
    sheet_2023 = _calc_sheet(_add_row("C-2023-01", "1500", "[C-2024-01]"))
    inputs = CLC_INPUTS.replace('"lt_carryover_in":"0"', '"lt_carryover_in":"1500"')
    clc = _clc_row("C-2024-02", inputs=inputs, sources=CLC_SOURCES.replace("lt_carryover_in: [S: %s]" % B_SRC, "lt_carryover_in: [C-2023-01]"))
    clc = clc.replace(
        '{"deduction_used":"1000","worksheet_line4":"1000","st_carryover_out":"0","lt_carryover_out":"0","total_carryover_out":"0"}',
        '{"deduction_used":"2500","worksheet_line4":"2500","st_carryover_out":"0","lt_carryover_out":"0","total_carryover_out":"0"}',
    )
    sheet_2024 = _calc_sheet(_add_row("C-2024-01", "1500", "[C-2023-01]"), clc)
    problems = _check(tmp_path, {}, {SHEET_2023: sheet_2023, SHEET_2024: sheet_2024})
    assert any(p.startswith(SHEET_2023 + ":5: C-2023-01 input operands[0] is tagged C-2024-01, which is not an earlier row") for p in problems), problems
    assert any(p.startswith(SHEET_2024 + ":5: C-2024-01 input operands[0] is tagged C-2023-01, which does not rest on cited sources") for p in problems), problems
    assert any(p.startswith(SHEET_2024 + ":6: C-2024-02 input lt_carryover_in is tagged C-2023-01, which does not rest") for p in problems), problems


def test_tag_to_a_disk_row_that_does_not_rest_on_sources_blocks(tmp_path):
    # A row written before this rule (or edited outside the agent) cannot launder through a later sheet.
    disk = {SHEET_2023: _calc_sheet(_add_row("C-2023-01", "1500", "[C-2023-02]"), _add_row("C-2023-02", "1500", "[C-2023-01]"))}
    problems = _check(tmp_path, disk, {SHEET_2024: _calc_sheet(_add_row("C-2024-01", "1500", "[C-2023-01]"))})
    assert len(problems) == 1 and "C-2023-01 input operands[0] is tagged C-2023-02, which is not an earlier row" in problems[0], problems
    grounded = {SHEET_2023: _calc_sheet(_add_row("C-2023-01", "0", "[S: %s]" % B_SRC), _add_row("C-2023-02", "0", "[C-2023-01]"))}
    assert _check(tmp_path, grounded, {SHEET_2024: _calc_sheet(_add_row("C-2024-01", "0", "[C-2023-02]"))}) == []


# --- final review 2 B-C3: ledger Closing and Deduction used tags come from that year's row ------


def test_ledger_closing_tagged_to_another_years_row_blocks(tmp_path):
    # Probe P8: a 2025 Closing tagged to the 2024 row carries the carryover out unreduced.
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    ledger = LEDGER_TEXT + "| 2025 | 0 [C-2024-01:total_carryover_out] | — | — | 0 [C-2024-01:total_carryover_out] |\n"
    problems = _check(tmp_path, disk, {LEDGER: ledger})
    assert problems == [
        LEDGER + ":4: Closing 0 for 2025 is tagged C-2024-01, a row of another year; "
        "tag it with total_carryover_out from a current capital_loss_carryover row in the TY_2025 sheet"
    ], problems
    deduction = LEDGER_TEXT + "| 2025 | 0 [C-2024-01:total_carryover_out] | — | 1,000 [C-2024-01:worksheet_line4] | — |\n"
    problems = _check(tmp_path, disk, {LEDGER: deduction})
    assert len(problems) == 1 and problems[0].startswith(LEDGER + ":4: Deduction used 1,000 for 2025 is tagged C-2024-01"), problems


def test_ledger_closing_without_a_year_cell_blocks(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    ledger = LEDGER_HEADER + "| — | 0 [S: %s] | — | — | 0 [C-2024-01:total_carryover_out] |\n" % B_SRC
    problems = _check(tmp_path, disk, {LEDGER: ledger})
    assert len(problems) == 1 and "without one tax year in its Year cell" in problems[0], problems


# --- final review 2 B-I1: a change rechecks the files that depend on it ------------------------


def test_superseding_a_tagged_row_blocks_until_the_tags_move(tmp_path):
    # Probe P2b: superseding C-2024-01 left the ledger tagged to it.
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    new = _calc_sheet(_clc_row(status="superseded by C-2024-02"), _clc_row("C-2024-02"))
    problems = _check(tmp_path, disk, {SHEET_2024: new})
    assert len(problems) == 3, problems
    assert sum(p.startswith(LEDGER + ":3: ") and "superseded by C-2024-02" in p for p in problems) == 2, problems
    assert SHEET_2024 + ":0: files that cite or tag this file would no longer check: " + LEDGER in "\n".join(problems), problems
    moved = LEDGER_TEXT.replace("C-2024-01", "C-2024-02")
    assert _check(tmp_path, disk, {SHEET_2024: new, LEDGER: moved}) == []


def test_changing_a_cited_fact_register_value_blocks(tmp_path):
    # Probe P5: 5,000 -> 6,000 in the fact register while a note still cites 5,000.
    disk = {FR: "Prior loss $5,000 [U: 2026-09-15]\n", WORKING_NOTES: "The user says 5,000 [S: %s]\n" % FR}
    problems = _check(tmp_path, disk, {FR: "Prior loss $6,000 [U: 2026-09-15]\n"})
    assert len(problems) == 2, problems
    assert problems[0].startswith(FR + ":0: files that cite or tag this file would no longer check: " + WORKING_NOTES), problems
    assert problems[1].startswith(WORKING_NOTES + ":1: 5,000 not found in " + FR), problems
    assert "may be older than this change" in problems[0] and "add the new value next to the old one" in problems[0], problems
    fixed = {FR: "Prior loss $6,000 [U: 2026-09-15]\n", WORKING_NOTES: "The user says 6,000 [S: %s]\n" % FR}
    assert _check(tmp_path, disk, fixed) == []


def test_deleting_a_cited_file_blocks(tmp_path):
    # Probe P12: a patch deleting a cited fact register or research note.
    disk = {FR: "Prior loss $5,000 [U: 2026-09-15]\n", WORKING_NOTES: "The user says 5,000 [S: %s]\n" % FR}
    problems = _check(tmp_path, disk, {FR: None})
    assert any(p.startswith(WORKING_NOTES + ":1: ") and "does not exist" in p for p in problems), problems
    assert any(p.startswith(FR + ":0: files that cite") for p in problems), problems
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT}
    problems = _check(tmp_path, disk, {LIMIT_SRC: None})
    assert any(p.startswith(SHEET_2024 + ":5: ") and "does not exist" in p for p in problems), problems


def test_a_change_with_a_ready_checklist_on_disk_reruns_the_readiness_check(tmp_path):
    # Probe P9b: with a READY checklist, a research or fact change rechecks the whole workspace.
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, NOTES: "paid $1,500\n"}
    change = {"02_RESEARCH/other.md": "Nothing numeric here.\n"}
    assert _check(tmp_path, disk, change) == []
    problems = _check(tmp_path, dict(disk, **{CHECKLIST: READY_CHECKLIST}), change)
    assert len(problems) == 2 and problems[0].startswith(NOTES + ":1: "), problems
    # Re-review B N-M3: the written file says why another file's old problem blocks it.
    assert problems[1] == (
        "02_RESEARCH/other.md:0: a READY filing checklist (%s) reran the full workspace check after this change, "
        "and it found the problems listed under %s; fix those files too; they block this write while a checklist "
        "says READY" % (CHECKLIST, NOTES)
    ), problems


def test_an_unrelated_change_does_not_scan_dependents(tmp_path):
    disk = {NOTES: "paid $1,500\n", FR: "x\n"}
    assert _check(tmp_path, disk, {WORKING_NOTES: "Plain words.\n"}) == []


# --- final review 2 B-I2: no citations to the agent's tooling; non-text sources are flagged -----


@pytest.mark.parametrize(
    "ref",
    [
        ".tax-advisor/taxcalc_math.py",
        ".claude/skills/tax-prior-year-review/SKILL.md",
        ".opencode/agents/tax-advisor.md",
        ".mcp.json",
        "opencode.json",
        "AGENTS.md",
        "CLAUDE.md",
        "03_TAX_YEARS/TY_2024/skills/SKILL.md",
    ],
)
def test_citation_to_agent_tooling_blocks(tmp_path, ref):
    # Probes P4a-d, P10: a figure cited to the agent's own config or skills.
    problems = _check(tmp_path, {ref: "Refund $12,345 and the limit $3,000\n"}, {NOTES: "Refund $12,345 [S: %s]\n" % ref})
    assert len(problems) == 1 and "configuration or tooling" in problems[0], problems
    sources = CLC_SOURCES.replace("limit: [S: %s]" % LIMIT_SRC, "limit: [S: %s]" % ref)
    problems = _check(tmp_path, {ref: "the limit $3,000\n"}, {SHEET_2024: _calc_sheet(_clc_row(sources=sources))})
    assert len(problems) == 1 and "C-2024-01 input limit" in problems[0] and "configuration or tooling" in problems[0], problems


def test_readiness_marks_values_cited_to_files_checked_for_existence_only(tmp_path):
    pdf = "03_TAX_YEARS/TY_2024/W2s/w2.pdf"
    (tmp_path / "03_TAX_YEARS/TY_2024/W2s").mkdir(parents=True)
    (tmp_path / pdf).write_bytes(b"%PDF\xff\xfe")
    disk = {SHEET_2024: _calc_sheet(_clc_row()), LEDGER: LEDGER_TEXT, WORKING_NOTES: "Wages $90,000 [S: %s box 1]\n" % pdf}
    unlisted = _check(tmp_path, disk, {CHECKLIST: READY_CHECKLIST})
    assert len(unlisted) == 1 and (
        "'- [x] $90,000 [S: %s box 1] [U: YYYY-MM-DD] — checked for existence only — verify the value yourself'" % pdf
    ) in unlisted[0], unlisted
    zero = "- [x] 0 [S: %s] [U: 2026-11-20]\n" % B_SRC
    bare = READY_CHECKLIST.replace(zero, zero + "- [x] $90,000 [S: %s box 1] [U: 2026-11-20]\n" % pdf)
    problems = _check(tmp_path, disk, {CHECKLIST: bare})
    assert len(problems) == 1 and problems[0].startswith(CHECKLIST + ":10: ") and "existence" in problems[0], problems
    marked = bare.replace("box 1] [U: 2026-11-20]\n", "box 1] [U: 2026-11-20] — checked for existence only — verify the value yourself\n")
    assert _check(tmp_path, disk, {CHECKLIST: marked}) == []


# --- final review 2 B-I3: records tables the checks can't read are blocked ---------------------


def test_record_table_without_a_separator_blocks(tmp_path):
    # Probe P7b.
    ledger = "| Year | Opening | Closing |\n| 2023 | 1500 | 1500 |\n| 2024 | 900 | 900 |\n"
    problems = _check(tmp_path, {}, {LEDGER: ledger})
    assert problems == [
        LEDGER + ":1: table has no separator row under its header; unrecognised ledger table; use the ledger format in tax-prior-year-review"
    ], problems


def test_record_table_header_variants_are_ledger_columns(tmp_path):
    # Probe P7a: "Opening balance"/"Closing balance" are read as Opening/Closing.
    path = "04_LONG_TERM_RECORDS/OTHER_LEDGER.md"
    src = "03_TAX_YEARS/TY_2024/Filing/src.md"
    head = "| Year | Opening balance | **Closing Balance** |\n|---|---|---|\n"
    bad = head + "| 2023 | 1500 [S: %s] | 1500 [S: %s] |\n| 2024 | 900 [S: %s] | 900 [S: %s] |\n" % (src, src, src, src)
    problems = _check(tmp_path, {src: "1500 900"}, {path: bad})
    assert problems == [path + ":4: Opening 900 does not equal the previous row's Closing 1500; write 1500"], problems
    untraced = head + "| 2023 | 1500 | 900 |\n"
    assert len(_check(tmp_path, {}, {path: untraced})) == 2


@pytest.mark.parametrize("column", ["Carryover", "Carry-forward", "Adjusted basis", "Deduction", "Opening amount"])
def test_record_table_with_an_unknown_ledger_column_blocks(tmp_path, column):
    path = "04_LONG_TERM_RECORDS/OTHER_LEDGER.md"
    text = "| Year | %s |\n|---|---|\n| 2024 | 1500 |\n" % column
    problems = _check(tmp_path, {}, {path: text})
    assert problems == [
        path + ":1: column '%s' is not a ledger column; unrecognised ledger table; use the ledger format in tax-prior-year-review" % column
    ], problems


@pytest.mark.parametrize(
    "header",
    [
        "| Year | Carried in | Net | Allowed | Carried out |",
        "| Year | Start | Gain/loss | Used | End |",
        "| Year | Beginning | Result | Used | Remaining |",
        "| Tax year | Carried in | Net | Allowed | Carried out |",
    ],
)
def test_carryforward_ledger_table_with_another_header_blocks(tmp_path, header):
    # Re-review B N-I2 probe C: ordinary headers were read as prose, so nothing was checked.
    text = header + "\n" + "|---" * len(_cells_of(header)) + "|\n| 2024 | 0 | 0 | 0 | 1500 |\n| 2025 | 900 | 0 | 0 | 1500 |\n"
    problems = _check(tmp_path, {}, {LEDGER: text})
    assert problems == [
        LEDGER + ":1: table header is not the ledger header '| Year | Opening | Current-year result | Deduction used | Closing |'; "
        "use exactly that header; unrecognised ledger table; use the ledger format in tax-prior-year-review"
    ], problems


def test_carryforward_ledger_accepts_balance_headers_and_tables_without_numbers(tmp_path):
    disk = {SHEET_2024: _calc_sheet(_clc_row())}
    balance = LEDGER_TEXT.replace("| Opening |", "| Opening balance |").replace("| Closing |", "| Closing balance |")
    assert balance != LEDGER_TEXT
    assert _check(tmp_path, disk, {LEDGER: balance}) == []
    legend = LEDGER_TEXT + "\n| Column | Meaning |\n|---|---|\n| Opening | carryover in |\n"
    assert _check(tmp_path, disk, {LEDGER: legend}) == []


def _cells_of(header):
    return [c for c in header.strip("|").split("|")]


def test_record_tables_in_the_skill_format_pass_and_other_folders_are_untouched(tmp_path):
    assert _check(tmp_path, {SHEET_2024: _calc_sheet(_clc_row())}, {LEDGER: "## Capital loss\n\n" + LEDGER_TEXT}) == []
    assert _check(tmp_path, {}, {"04_LONG_TERM_RECORDS/LOG.md": "| Date | Event |\n|---|---|\n| 2026-01-02 | Rollover |\n"}) == []
    assert _check(tmp_path, {}, {NOTES: "| a | b |\n| c | d |\n"}) == []


# --- final review 2 C-I3: section and regulation numbers are not money ---------------------------


@pytest.mark.parametrize(
    "text",
    [
        "## Treas. Reg. §1.83-4",
        "Treas. Reg. 1.83-4 and Treas. Reg. 1.61-2",
        "Treas. Reg. § 1.83-4(b)",
        "D.C. Code 1-612.02",
        "Rev. Proc. 2024-40 sec. 3.01",
        "Rev. Proc. 2003-41",
        "§1.6081-4",
        "section 3.02 of the notice",
        "Reg. 1.83",
        "26 CFR 1.83",
        "per Pub. 17.01",
        "Rev. Rul. 12.34",
    ],
)
def test_section_and_regulation_numbers_are_not_money(text):
    assert scan_values(text) == []


@pytest.mark.parametrize("text", ["paid 1.83 in fees", "Reg. fee $1.83", "Code 1,612.02", "fee 12.50 then -3"])
def test_two_decimal_money_still_needs_a_trace(text):
    assert len(scan_values(text)) >= 1


def test_transcript_research_note_with_a_regulation_citation_passes(tmp_path):
    # The published transcripts: "1.83 has no calculation tag" made the agent drop the §1.83-4 citation.
    text = "## Treas. Reg. §1.83-4\n\nBasis includes the amount taxed as wages [S: https://www.ecfr.gov/current/title-26/section-1.83-4].\n"
    assert _check(tmp_path, {}, {"02_RESEARCH/LAW_REFRESH_CURRENT.md": text}) == []
    ledger = "| Authority | Link |\n|---|---|\n| Treas. Reg. 1.83-4 | https://www.ecfr.gov/current/title-26/section-1.83-4 |\n"
    assert _check(tmp_path, {}, {SOURCE_LEDGER_PATH: ledger}) == []
