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
    assert parse_trace("[S: 00_CONTROL/FACT_REGISTER.md]") == Trace("source", "00_CONTROL/FACT_REGISTER.md", None)
    assert parse_trace("[S: TY_2024/1099s/B.md p.2 box 1e]") == Trace("source", "TY_2024/1099s/B.md", "p.2 box 1e")
    assert parse_trace("[U: 2026-11-20]") == Trace("user", "2026-11-20", None)
    for bad in ("[C-24-1]", "[C-2024-1]", "[C-2024-01:Total]", "[S: ]", "[U: 2026-13-40]", "[U: soon]", "C-2024-01"):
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
    assert imported <= {"__future__", "dataclasses", "datetime", "decimal", "json", "re", "typing", "taxcalc_math"}
