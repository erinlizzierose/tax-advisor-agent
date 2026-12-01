import ast
import re
from decimal import Decimal
from pathlib import Path

import pytest

import taxcalc_math
from taxcalc_math import CalcError, arithmetic, capital_loss_carryover, parse_amount

ALLOWED_IMPORTS = {"decimal", "json", "re", "datetime", "sys", "typing", "__future__"}
FORBIDDEN_NAMES = {"open", "socket", "subprocess", "os"}


def test_parse_amount_forms():
    assert parse_amount("1,500") == Decimal("1500")
    assert parse_amount("-1,000") == Decimal("-1000")
    assert parse_amount("\u22121,000") == Decimal("-1000")
    assert parse_amount("(1,000)") == Decimal("-1000")
    assert parse_amount("0.75") == Decimal("0.75")


@pytest.mark.parametrize(
    "value",
    [
        1500,
        1500.0,
        True,
        None,
        "15,00",
        "1.5k",
        "$1,500",
        "1e5",
        "1" * 16,
        "0.1234567",
        "",
        "1" * 33,
        "0." + "1" * 31,
        "+5",
        " 5",
        "5 ",
        "5\n",
        ".5",
        "5.",
        "1,50",
        ",500",
        "-(5)",
        "(5",
        "\u0665",
    ],
)
def test_parse_amount_rejects(value):
    with pytest.raises(CalcError):
        parse_amount(value)


def test_parse_amount_limits_accepted():
    assert parse_amount("9" * 15) == Decimal("9" * 15)
    assert parse_amount("0.123456") == Decimal("0.123456")


def test_arithmetic_exact():
    assert arithmetic("add", ["1500.25", "0.75"]) == {"result": "1501.00"}
    assert arithmetic("subtract", ["2000", "500", "1500"]) == {"result": "0"}
    assert arithmetic("multiply", ["1.5", "2"]) == {"result": "3.0"}
    assert arithmetic("add", ["0.1", "0.2"]) == {"result": "0.3"}


def test_arithmetic_never_exponent_or_negative_zero():
    assert arithmetic("multiply", ["0.001", "0.001"]) == {"result": "0.000001"}
    assert arithmetic("subtract", ["1.00", "1.00"]) == {"result": "0.00"}
    assert arithmetic("multiply", ["-1", "0"]) == {"result": "0"}


def test_results_must_fit_amount_rules():
    big = "9" * 15
    with pytest.raises(CalcError, match="result out of range"):
        arithmetic("multiply", [big, big])
    with pytest.raises(CalcError, match="result out of range"):
        arithmetic("add", [big, "1"])
    with pytest.raises(CalcError, match="result out of range"):
        arithmetic("subtract", ["-" + big, "1"])
    with pytest.raises(CalcError, match="result out of range"):
        arithmetic("round", [big + ".5"], places=0, rounding="half_up")
    with pytest.raises(CalcError, match="result out of range"):
        arithmetic("divide", [big, "0.000001"], places=2, rounding="down")
    assert arithmetic("add", [big, "0"]) == {"result": big}


def test_results_over_six_decimals_ask_for_explicit_rounding():
    with pytest.raises(CalcError, match="round explicitly"):
        arithmetic("multiply", ["0.0001", "0.0001"])
    with pytest.raises(CalcError, match="round explicitly"):
        arithmetic("multiply", ["0.0001", "0.0001", "100"])


def test_multiply_never_rounds_silently():
    big = "9" * 15
    with pytest.raises(CalcError):
        arithmetic("multiply", [big] * 7)
    with pytest.raises(CalcError):
        arithmetic("multiply", [big] * 50)


def test_operand_cap():
    assert arithmetic("add", ["1"] * 50) == {"result": "50"}
    with pytest.raises(CalcError, match="at most 50"):
        arithmetic("add", ["1"] * 51)


def test_arithmetic_operand_counts_and_unknown_op():
    with pytest.raises(CalcError):
        arithmetic("subtract", ["1"])
    with pytest.raises(CalcError):
        arithmetic("add", [])
    with pytest.raises(CalcError):
        arithmetic("multiply", [])
    with pytest.raises(CalcError):
        arithmetic("power", ["1", "2"])
    with pytest.raises(CalcError):
        arithmetic("round", ["1", "2"], places=0, rounding="down")
    with pytest.raises(CalcError):
        arithmetic("add", "1,2")
    with pytest.raises(CalcError):
        arithmetic("add", [1, 2])


def test_round_half_up():
    assert arithmetic("round", ["2.50"], places=0, rounding="half_up") == {"result": "3"}
    assert arithmetic("round", ["-2.50"], places=0, rounding="half_up") == {"result": "-3"}
    assert arithmetic("round", ["2.99"], places=0, rounding="down") == {"result": "2"}
    assert arithmetic("round", ["-2.99"], places=0, rounding="down") == {"result": "-2"}


def test_divide_rounds():
    assert arithmetic("divide", ["1", "3"], places=2, rounding="half_up") == {"result": "0.33"}
    assert arithmetic("divide", ["2", "3"], places=2, rounding="down") == {"result": "0.66"}
    assert arithmetic("divide", ["2", "3"], places=2, rounding="half_up") == {"result": "0.67"}
    assert arithmetic("divide", ["1", "8"], places=2, rounding="half_up") == {"result": "0.13"}


def test_divide_requires_rounding():
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "3"])
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "3"], places=2)
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "3"], rounding="down")
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "0"], places=2, rounding="down")
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "3", "2"], places=2, rounding="down")


def test_round_requires_valid_places_and_rounding():
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"])
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"], places=0, rounding="half_even")
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"], places=-1, rounding="down")
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"], places=7, rounding="down")
    with pytest.raises(CalcError):
        arithmetic("divide", ["1", "3"], places=7, rounding="down")
    assert arithmetic("round", ["2.5"], places=6, rounding="down") == {"result": "2.500000"}
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"], places=True, rounding="down")
    with pytest.raises(CalcError):
        arithmetic("round", ["2.5"], places="0", rounding="down")


def _module_tree():
    return ast.parse(Path(taxcalc_math.__file__).read_text(encoding="utf-8"))


def test_module_is_pure():
    imported = set()
    names = set()
    for node in ast.walk(_module_tree()):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            imported.add((node.module or "").split(".")[0])
        elif isinstance(node, ast.Name):
            names.add(node.id)
        elif isinstance(node, ast.Attribute):
            names.add(node.attr)
    assert imported <= ALLOWED_IMPORTS
    assert not names & FORBIDDEN_NAMES


def test_no_hardcoded_limits():
    source = Path(taxcalc_math.__file__).read_text(encoding="utf-8")
    assert "3000" not in source
    assert "1500" not in source


def _clc(*args):
    return capital_loss_carryover(*args)


def test_clc_gain_absorbs_carryover():
    assert _clc("150000", "0", "500", "0", "2000", "3000") == {
        "deduction_used": "1500",
        "worksheet_line4": "1500",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_plain_lt_loss():
    assert _clc("100000", "0", "-10000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "7000",
        "total_carryover_out": "7000",
    }


def test_clc_negative_taxable_income():
    # Net loss with negative taxable income: worksheet line 4 (1,000) is below the
    # Schedule D line 21 deduction (3,000), so more carries forward.
    assert _clc("-2000", "0", "-10000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "1000",
        "st_carryover_out": "0",
        "lt_carryover_out": "9000",
        "total_carryover_out": "9000",
    }


def test_clc_st_loss_lt_gain():
    assert _clc("50000", "-4000", "1000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_both_losses():
    assert _clc("80000", "-6000", "-2000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "3000",
        "st_carryover_out": "3000",
        "lt_carryover_out": "2000",
        "total_carryover_out": "5000",
    }


def test_clc_separate_return_limit():
    assert _clc("80000", "0", "-5000", "0", "0", "1500") == {
        "deduction_used": "1500",
        "worksheet_line4": "1500",
        "st_carryover_out": "0",
        "lt_carryover_out": "3500",
        "total_carryover_out": "3500",
    }


def test_clc_negative_taxable_income_with_net_gain():
    assert _clc("-11195", "1325", "5884", "0", "0", "3000") == {
        "deduction_used": "0",
        "worksheet_line4": "0",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_worksheet_line4_is_capped_by_line3():
    # Line 3 = max(0, -500 + 3,000) = 2,500; line 4 = min(3,000, 2,500).
    result = _clc("-500", "-1000", "-4000", "0", "0", "3000")
    assert result["deduction_used"] == "3000"
    assert result["worksheet_line4"] == "2500"
    assert result["total_carryover_out"] == "2500"


def test_clc_rejects_negative_carryover_in():
    with pytest.raises(CalcError, match="lt_carryover_in"):
        _clc("100000", "0", "0", "0", "-1", "3000")


def test_basis_rollforward():
    result = taxcalc_math.basis_rollforward(
        "400000", [{"label": "closing costs", "amount": "1700"}], []
    )
    assert result == {"closing": "401700"}


def test_basis_additions_first_then_reductions():
    result = taxcalc_math.basis_rollforward(
        "1000",
        [{"label": "improvement", "amount": "500"}],
        [{"label": "depreciation", "amount": "1200"}, {"label": "casualty", "amount": "300"}],
    )
    assert result == {"closing": "0"}


def test_basis_below_zero():
    with pytest.raises(CalcError, match="500") as info:
        taxcalc_math.basis_rollforward("1000", [], [{"label": "depreciation", "amount": "1500"}])
    assert str(info.value) == "basis below zero by 500 at reduction 'depreciation'"


def test_basis_rejects_bad_items():
    with pytest.raises(CalcError, match="repairs"):
        taxcalc_math.basis_rollforward("10", [{"label": "repairs", "amount": "-1"}], [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [{"label": "", "amount": "1"}], [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [{"amount": "1"}], [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", {"label": "x", "amount": "1"}, [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [], [{"label": "x", "amount": 1}])
    with pytest.raises(CalcError, match="opening"):
        taxcalc_math.basis_rollforward("-5", [], [])


def _deadline(filing, due, payments=(), holidays=(), flags=()):
    return taxcalc_math.refund_deadline(
        filing, due, list(payments), list(holidays), list(flags)
    )


def test_deadline_sample_household():
    result = _deadline(
        "2023-10-12",
        "2023-04-15",
        [{"date": "2023-01-15", "kind": "withholding"}],
        [{"date": "2026-10-12", "name": "Columbus Day"}],
    )
    assert result == {
        "deemed_filing_date": "2023-10-12",
        "three_year_date": "2026-10-12",
        "latest_deemed_payment": "2023-04-15",
        "two_year_date": "2025-04-15",
        "unadjusted_deadline": "2026-10-12",
        "final_deadline": "2026-10-13",
        "status": "computed",
    }


def test_deadline_early_return_6513a():
    result = _deadline("2023-02-01", "2023-04-15")
    assert result["deemed_filing_date"] == "2023-04-15"
    assert result["three_year_date"] == "2026-04-15"
    assert result["unadjusted_deadline"] == "2026-04-15"
    assert result["final_deadline"] == "2026-04-15"
    assert result["latest_deemed_payment"] == ""
    assert result["two_year_date"] == ""
    assert result["status"] == "computed"


def test_deadline_two_year_rule_wins():
    result = _deadline(
        "2023-03-01", "2023-04-15", [{"date": "2025-06-02", "kind": "estimated"}]
    )
    assert result["two_year_date"] == "2027-06-02"
    assert result["unadjusted_deadline"] == "2027-06-02"
    assert result["final_deadline"] == "2027-06-02"


def test_deadline_latest_payment_is_used():
    result = _deadline(
        "2023-03-01",
        "2023-04-15",
        [
            {"date": "2025-01-10", "kind": "other"},
            {"date": "2025-06-02", "kind": "other"},
            {"date": "2023-02-01", "kind": "withholding"},
        ],
    )
    assert result["latest_deemed_payment"] == "2025-06-02"


def test_deadline_holiday_after_weekend():
    # Filed late (after the due date), so deemed filing 2023-04-18 gives a Saturday
    # three-year date (2026-04-18); the Monday after is a listed holiday
    result = _deadline(
        "2023-04-18", "2023-04-15", [], [{"date": "2026-04-20", "name": "Observance"}]
    )
    assert result["unadjusted_deadline"] == "2026-04-18"
    assert result["final_deadline"] == "2026-04-21"


def test_deadline_weekend_without_holiday():
    result = _deadline("2023-04-18", "2023-04-15")
    assert result["unadjusted_deadline"] == "2026-04-18"
    assert result["final_deadline"] == "2026-04-20"


def test_deadline_flags_need_review():
    result = _deadline("2023-02-01", "2023-04-15", flags=["timely_mailing"])
    assert result["status"] == "needs_review"
    assert result["final_deadline"] == ""
    assert result["unadjusted_deadline"] == "2026-04-15"


def test_deadline_feb29_needs_review():
    result = _deadline("2024-02-29", "2023-04-15")
    assert result["status"] == "needs_review"
    assert result["deemed_filing_date"] == "2024-02-29"
    assert result["three_year_date"] == ""
    assert result["final_deadline"] == ""


def test_deadline_rejects_non_statutory_due_date():
    with pytest.raises(CalcError, match="statutory due date"):
        _deadline("2023-02-01", "2023-04-18")
    with pytest.raises(CalcError, match="statutory due date"):
        _deadline("2023-02-01", "2023-10-16")
    assert _deadline("2023-02-01", "2023-04-15")["status"] == "computed"


def test_deadline_rejects_bad_input():
    good = ("2023-02-01", "2023-04-15")
    with pytest.raises(CalcError, match="filing_date"):
        _deadline("2023-13-01", good[1])
    with pytest.raises(CalcError, match="due_date"):
        _deadline(good[0], "2023-02-30")
    with pytest.raises(CalcError, match="filing_date"):
        _deadline("2023-2-1", good[1])
    with pytest.raises(CalcError, match="filing_date"):
        _deadline(20230201, good[1])
    with pytest.raises(CalcError, match="payments"):
        _deadline(*good, payments=[{"date": "2023-01-15", "kind": "gift"}])
    with pytest.raises(CalcError, match="payments"):
        _deadline(*good, payments=[{"date": "bad", "kind": "other"}])
    with pytest.raises(CalcError, match="holidays"):
        _deadline(*good, holidays=[{"date": "2026-10-12", "name": ""}])
    with pytest.raises(CalcError, match="holidays"):
        _deadline(*good, holidays=[{"date": "2026-10-32", "name": "x"}])
    with pytest.raises(CalcError, match="flags"):
        _deadline(*good, flags=["made_up"])
    with pytest.raises(CalcError, match="flags"):
        _deadline(*good, flags="timely_mailing")
    with pytest.raises(CalcError, match="payments"):
        taxcalc_math.refund_deadline(good[0], good[1], None, [], [])


def test_no_holiday_dates_in_source():
    source = Path(taxcalc_math.__file__).read_text(encoding="utf-8")
    assert not re.search(r"\d{4}-\d{2}-\d{2}", source)
    assert "YYYY-MM-DD" not in source


def test_registries():
    assert set(taxcalc_math.FUNCTIONS) == {
        "arithmetic",
        "capital_loss_carryover",
        "basis_rollforward",
        "refund_deadline",
    }
    assert taxcalc_math.FUNCTIONS["arithmetic"] is arithmetic
    assert taxcalc_math.FUNCTIONS["refund_deadline"] is taxcalc_math.refund_deadline
    assert set(taxcalc_math.INPUT_SOURCE_KEYS) == set(taxcalc_math.FUNCTIONS)
    assert taxcalc_math.INPUT_SOURCE_KEYS["arithmetic"] == ["operands[*]"]
    assert taxcalc_math.INPUT_SOURCE_KEYS["basis_rollforward"] == [
        "opening",
        "additions[*].amount",
        "reductions[*].amount",
    ]
    assert taxcalc_math.INPUT_SOURCE_KEYS["refund_deadline"] == [
        "filing_date",
        "due_date",
        "payments[*].date",
        "holidays[*].date",
    ]
    assert len(taxcalc_math.INPUT_SOURCE_KEYS["capital_loss_carryover"]) == 6
