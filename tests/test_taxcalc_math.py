import ast
import re
from datetime import date, timedelta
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
        "0,500",
        "000,500",
        "012,345",
        "0,000,500",
        "-0,500",
        "(0,500)",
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


def test_parse_amount_thousands_groups_after_a_nonzero_lead():
    assert parse_amount("0") == Decimal("0")
    assert parse_amount("0.50") == Decimal("0.50")
    assert parse_amount("1,000,500") == Decimal("1000500")
    assert parse_amount("100,000") == Decimal("100000")
    assert parse_amount("(1,050)") == Decimal("-1050")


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
    with pytest.raises(CalcError, match="st_carryover_in"):
        _clc("100000", "0", "0", "-0.01", "0", "3000")


def test_clc_rejects_negative_limit():
    with pytest.raises(CalcError, match="limit"):
        _clc("100000", "0", "-5000", "0", "0", "-3000")


def test_clc_cents():
    # Line 16 = -3,234.81; line 11 = 3,000 - 1,234.56 = 1,765.44; line 13 = 2,000.25 - 1,765.44
    assert _clc("1000.50", "-1234.56", "-2000.25", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "234.81",
        "total_carryover_out": "234.81",
    }


def test_clc_net_loss_equal_to_limit():
    assert _clc("50000", "-1000", "-2000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "worksheet_line4": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_zero_limit_carries_everything():
    assert _clc("50000", "-500", "-5000", "0", "0", "0") == {
        "deduction_used": "0",
        "worksheet_line4": "0",
        "st_carryover_out": "500",
        "lt_carryover_out": "5000",
        "total_carryover_out": "5500",
    }


def test_clc_overall_gain_uses_up_carryovers():
    assert _clc("50000", "2000", "3000", "500", "1000", "3000") == {
        "deduction_used": "0",
        "worksheet_line4": "0",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_all_zeros():
    assert _clc("0", "0", "0", "0", "0", "0") == {
        "deduction_used": "0",
        "worksheet_line4": "0",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_out_of_range():
    big = "9" * 15
    with pytest.raises(CalcError, match="taxable_income"):
        _clc("1" * 16, "0", "0", "0", "0", "3000")
    # Short-term loss of twice the largest amount carries out more than 15 digits
    with pytest.raises(CalcError, match="result out of range"):
        _clc("0", "-" + big, "0", big, "0", "3000")


def _worksheet_reference(income, st_net, lt_net, st_in, lt_in, limit):
    """Independent Fraction version of Schedule D lines 7, 15, 16, 21 and the worksheet's branches."""
    from fractions import Fraction

    income, st_net, lt_net, st_in, lt_in, limit = (
        Fraction(v.replace(",", "")) for v in (income, st_net, lt_net, st_in, lt_in, limit)
    )
    line7 = st_net - st_in
    line15 = lt_net - lt_in
    line16 = line7 + line15
    line21 = min(limit, -line16) if line16 < 0 else Fraction(0)
    w1, w2 = income, line21
    w3 = w1 + w2 if w1 + w2 > 0 else Fraction(0)
    w4 = min(w2, w3)
    w5 = w8 = Fraction(0)
    if line7 < 0:  # "If line 7 of Schedule D is a loss, go to line 5; otherwise, skip lines 5 through 8"
        w5 = -line7
        w6 = line15 if line15 > 0 else Fraction(0)
        w7 = w4 + w6
        w8 = w5 - w7 if w5 - w7 > 0 else Fraction(0)
    w13 = Fraction(0)
    if line15 < 0:  # "If line 15 of Schedule D is a loss, go to line 9; otherwise, skip lines 9 through 13"
        w9 = -line15
        w10 = line7 if line7 > 0 else Fraction(0)
        w11 = w4 - w5 if w4 - w5 > 0 else Fraction(0)
        w12 = w10 + w11
        w13 = w9 - w12 if w9 - w12 > 0 else Fraction(0)
    return {
        "deduction_used": line21,
        "worksheet_line4": w4,
        "st_carryover_out": w8,
        "lt_carryover_out": w13,
        "total_carryover_out": w8 + w13,
    }


def test_clc_matches_independent_worksheet():
    import random
    from fractions import Fraction

    rng = random.Random(20261130)

    def amount(signed):
        cents = rng.choice([0, 0, rng.randint(1, 500000), rng.randint(1, 50000000)])
        text = "%d.%02d" % divmod(cents, 100) if rng.random() < 0.5 else str(cents // 100)
        return "-" + text if signed and rng.random() < 0.6 and text.strip("0.") else text

    for _ in range(2000):
        args = (
            amount(True),
            amount(True),
            amount(True),
            amount(False),
            amount(False),
            rng.choice(["3000", "1500", "0", "2999.99", amount(False)]),
        )
        got = _clc(*args)
        want = _worksheet_reference(*args)
        assert {k: Fraction(v) for k, v in got.items()} == want, args


def _item(date, label, amount):
    return {"date": date, "label": label, "amount": amount}


def test_basis_rollforward():
    result = taxcalc_math.basis_rollforward(
        "400000", [_item("2024-07-15", "closing costs", "1700")], []
    )
    assert result == {"closing": "401700"}


def test_basis_same_date_additions_before_reductions():
    result = taxcalc_math.basis_rollforward(
        "1000",
        [_item("2024-12-31", "improvement", "500")],
        [_item("2024-12-31", "depreciation", "1200"), _item("2024-12-31", "casualty", "300")],
    )
    assert result == {"closing": "0"}


def test_basis_applies_items_in_date_order():
    # Final review I2: in date order the 2023 reduction takes basis below zero
    # before the 2024 addition, so the call must fail and name 2023.
    with pytest.raises(CalcError) as info:
        taxcalc_math.basis_rollforward(
            "1,000",
            [_item("2024-03-01", "contribution", "2,000")],
            [_item("2023-06-30", "return of capital", "1,500")],
        )
    assert str(info.value) == "basis below zero by 500 at reduction 'return of capital' dated 2023-06-30"


def test_basis_date_order_ignores_list_order():
    # Listed out of date order: the 2022 addition still comes before the 2023 reduction
    result = taxcalc_math.basis_rollforward(
        "100",
        [_item("2024-01-10", "late", "5"), _item("2022-05-01", "early", "900")],
        [_item("2023-02-01", "loss", "1000")],
    )
    assert result == {"closing": "5"}


def test_basis_below_zero():
    with pytest.raises(CalcError, match="500") as info:
        taxcalc_math.basis_rollforward("1000", [], [_item("2024-12-31", "depreciation", "1500")])
    assert str(info.value) == "basis below zero by 500 at reduction 'depreciation' dated 2024-12-31"


def test_basis_rejects_bad_items():
    with pytest.raises(CalcError, match="repairs"):
        taxcalc_math.basis_rollforward("10", [_item("2024-01-01", "repairs", "-1")], [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [_item("2024-01-01", "", "1")], [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [{"amount": "1", "date": "2024-01-01"}], [])
    with pytest.raises(CalcError, match="date"):
        taxcalc_math.basis_rollforward("10", [{"label": "x", "amount": "1"}], [])
    with pytest.raises(CalcError, match=r"additions\[0\]\.date"):
        taxcalc_math.basis_rollforward("10", [_item("2024-02-30", "x", "1")], [])
    with pytest.raises(CalcError, match=r"reductions\[0\]\.date"):
        taxcalc_math.basis_rollforward("10", [], [_item("", "x", "1")])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", _item("2024-01-01", "x", "1"), [])
    with pytest.raises(CalcError):
        taxcalc_math.basis_rollforward("10", [], [_item("2024-01-01", "x", 1)])
    with pytest.raises(CalcError, match="opening"):
        taxcalc_math.basis_rollforward("-5", [], [])


def _deadline(filing, due, payments=(), holidays=(), flags=(), extended=""):
    return taxcalc_math.refund_deadline(
        filing, due, extended, list(payments), list(holidays), list(flags)
    )


def test_deadline_sample_household():
    result = _deadline(
        "2023-10-12",
        "2023-04-15",
        [{"date": "2023-01-15", "kind": "withholding"}],
        [{"date": "2026-10-12", "name": "Columbus Day"}],
        extended="2023-10-16",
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


@pytest.mark.parametrize("kind", ["estimated", "withholding"])
def test_deadline_estimated_and_withholding_are_deemed_paid_on_the_due_date(kind):
    # Final review 2 C1: 6513(b)(1) and (b)(2) deem withholding and estimated tax paid on
    # the due date whatever their own date
    result = _deadline("2023-03-01", "2023-04-15", [{"date": "2025-06-02", "kind": kind}])
    assert result == {
        "deemed_filing_date": "2023-04-15",
        "three_year_date": "2026-04-15",
        "latest_deemed_payment": "2023-04-15",
        "two_year_date": "2025-04-15",
        "unadjusted_deadline": "2026-04-15",
        "final_deadline": "2026-04-15",
        "status": "computed",
    }


def test_deadline_early_withholding_is_deemed_paid_on_the_due_date():
    result = _deadline("2018-03-01", "2018-04-15", [{"date": "2018-11-23", "kind": "withholding"}])
    assert result["latest_deemed_payment"] == "2018-04-15"
    assert result["unadjusted_deadline"] == "2021-04-15"
    assert result["status"] == "computed"


def test_deadline_other_payment_keeps_its_own_later_date():
    result = _deadline("2023-03-01", "2023-04-15", [{"date": "2023-09-01", "kind": "other"}])
    assert result["latest_deemed_payment"] == "2023-09-01"
    assert result["two_year_date"] == "2025-09-01"
    assert result["unadjusted_deadline"] == "2026-04-15"
    assert result["status"] == "computed"
    early = _deadline("2023-03-01", "2023-04-15", [{"date": "2023-01-10", "kind": "other"}])
    assert early["latest_deemed_payment"] == "2023-04-15"


def test_deadline_two_year_rule_needs_review():
    # Final review 2 I1: a claim after the 3-year date recovers only tax paid in the 2 years
    # before it (6511(b)(2)(B)), so the 2-year date never comes back as a final deadline
    result = _deadline("2023-03-01", "2023-04-15", [{"date": "2025-06-02", "kind": "other"}])
    assert result == {
        "deemed_filing_date": "2023-04-15",
        "three_year_date": "2026-04-15",
        "latest_deemed_payment": "2025-06-02",
        "two_year_date": "2027-06-02",
        "unadjusted_deadline": "2027-06-02",
        "final_deadline": "",
        "status": "needs_review",
    }


def test_deadline_two_year_date_equal_to_three_year_date_is_computed():
    result = _deadline("2023-03-01", "2023-04-15", [{"date": "2024-04-15", "kind": "other"}])
    assert result["two_year_date"] == "2026-04-15"
    assert result["status"] == "computed"
    assert result["final_deadline"] == "2026-04-15"


def test_deadline_filed_on_the_7503_day_is_timely():
    # Final review 2 C-I2: April 15, 2023 was a Saturday and April 17 a listed holiday, so a
    # return filed on April 18 is timely (7503). Rev. Rul. 2003-41 Situation 3 runs the 3-year
    # period from that actual filing date and counts the shift as an extension for 6511(b)(2)(A)
    holidays = [{"date": "2023-04-17", "name": "Emancipation Day observed"}]
    result = _deadline(
        "2023-04-18", "2023-04-15", [{"date": "2023-01-15", "kind": "withholding"}], holidays
    )
    assert result == {
        "deemed_filing_date": "2023-04-18",
        "three_year_date": "2026-04-18",
        "latest_deemed_payment": "2023-04-15",
        "two_year_date": "2025-04-15",
        "unadjusted_deadline": "2026-04-18",
        "final_deadline": "2026-04-20",
        "status": "computed",
    }


def test_deadline_7503_day_depends_on_the_listed_holidays():
    # Without the holiday the 7503 day is Monday April 17, so April 18 is late
    late = _deadline("2023-04-18", "2023-04-15")
    assert late["status"] == "needs_review"
    assert late["final_deadline"] == ""
    on_time = _deadline("2023-04-17", "2023-04-15")
    assert on_time["status"] == "computed"
    assert on_time["deemed_filing_date"] == "2023-04-17"


def test_deadline_7503_shift_is_capped_at_five_days():
    # Re-review A N2: a long made-up holiday list must not turn a late return into a timely one
    start = date(2023, 4, 17)
    many = [{"date": (start + timedelta(days=i)).isoformat(), "name": "Made-up %d" % i} for i in range(200)]
    late = _deadline("2023-11-02", "2023-04-15", [], many)
    assert late["status"] == "needs_review" and late["final_deadline"] == ""
    # Saturday 15th, holidays Monday to Wednesday: Thursday the 20th is 5 days on, still timely
    three = many[:3]
    on_time = _deadline("2023-04-20", "2023-04-15", [], three)
    assert on_time["status"] == "computed" and on_time["deemed_filing_date"] == "2023-04-20"
    # Four holidays push it to Friday the 21st, 6 days on: review
    assert _deadline("2023-04-21", "2023-04-15", [], many[:4])["status"] == "needs_review"
    # The same cap applies to the final deadline's roll
    final_many = [{"date": (date(2026, 4, 15) + timedelta(days=i)).isoformat(), "name": "x"} for i in range(10)]
    capped = _deadline("2023-03-01", "2023-04-15", [], final_many)
    assert capped["unadjusted_deadline"] == "2026-04-15"
    assert capped["status"] == "needs_review" and capped["final_deadline"] == ""


def test_deadline_filed_on_a_weekend_before_the_7503_day_needs_review():
    # 7503 makes timely only an act performed on the next day that is not a weekend or holiday
    result = _deadline("2023-04-16", "2023-04-15")
    assert result["status"] == "needs_review"
    assert result["final_deadline"] == ""


def test_deadline_filed_on_the_7503_day_after_an_extended_date():
    # The extended due date October 15, 2022 was a Saturday; filed Monday October 17
    result = _deadline("2022-10-17", "2022-04-15", extended="2022-10-15")
    assert result["status"] == "computed"
    assert result["deemed_filing_date"] == "2022-10-17"
    assert result["final_deadline"] == "2025-10-17"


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
    # Filed on extension after the due date, so deemed filing 2023-04-18 gives a Saturday
    # three-year date (2026-04-18); the Monday after is a listed holiday
    result = _deadline(
        "2023-04-18",
        "2023-04-15",
        [],
        [{"date": "2026-04-20", "name": "Observance"}],
        extended="2023-10-16",
    )
    assert result["unadjusted_deadline"] == "2026-04-18"
    assert result["final_deadline"] == "2026-04-21"


def test_deadline_weekend_without_holiday():
    result = _deadline("2023-04-18", "2023-04-15", extended="2023-10-16")
    assert result["unadjusted_deadline"] == "2026-04-18"
    assert result["final_deadline"] == "2026-04-20"


def test_deadline_late_without_extension_needs_review():
    # Final review I1: withholding is deemed paid on the due date, which can fall outside
    # the 6511(b)(2)(A) lookback of a claim made near the 3-year date.
    result = _deadline("2025-06-01", "2023-04-15", [{"date": "2023-01-15", "kind": "withholding"}])
    assert result == {
        "deemed_filing_date": "2025-06-01",
        "three_year_date": "2028-06-01",
        "latest_deemed_payment": "2023-04-15",
        "two_year_date": "2025-04-15",
        "unadjusted_deadline": "2028-06-01",
        "final_deadline": "",
        "status": "needs_review",
    }


def test_deadline_filed_after_the_extension_needs_review():
    result = _deadline("2023-10-17", "2023-04-15", extended="2023-10-16")
    assert result["status"] == "needs_review"
    assert result["final_deadline"] == ""
    assert result["unadjusted_deadline"] == "2026-10-17"


def test_deadline_filed_on_the_extended_date_is_computed():
    result = _deadline("2023-10-16", "2023-04-15", extended="2023-10-16")
    assert result["status"] == "computed"
    assert result["final_deadline"] == "2026-10-16"


def test_deadline_extension_does_not_matter_for_timely_returns():
    plain = _deadline("2023-04-10", "2023-04-15")
    extended = _deadline("2023-04-10", "2023-04-15", extended="2023-10-16")
    assert plain == extended
    assert plain["final_deadline"] == "2026-04-15"


def test_deadline_rejects_bad_extended_due_date():
    with pytest.raises(CalcError, match="extended_due_date"):
        _deadline("2023-10-12", "2023-04-15", extended="2023-04-15")
    with pytest.raises(CalcError, match="extended_due_date"):
        _deadline("2023-10-12", "2023-04-15", extended="2023-03-01")
    with pytest.raises(CalcError, match="extended_due_date"):
        _deadline("2023-10-12", "2023-04-15", extended="2023-10-32")
    with pytest.raises(CalcError, match="extended_due_date"):
        _deadline("2023-10-12", "2023-04-15", extended="October 16")
    with pytest.raises(CalcError, match="extended_due_date"):
        _deadline("2023-10-12", "2023-04-15", extended=None)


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


@pytest.mark.parametrize("due", ["2024-10-15", "2025-10-15", "2023-05-15", "2024-06-15", "2024-01-15"])
def test_deadline_due_date_must_be_april_15(due):
    # Final review C1: the Form 4868 extended date (October 15) passed a day-only check
    with pytest.raises(CalcError) as info:
        _deadline("2024-08-01", due, [{"date": "2024-03-01", "kind": "withholding"}])
    assert str(info.value) == (
        "due_date must be April 15 (the statutory due date for a calendar-year individual return), "
        "without extension and not moved by \u00a77503; fiscal-year returns are not supported"
    )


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
        taxcalc_math.refund_deadline(good[0], good[1], "", None, [], [])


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
        "additions[*].date",
        "additions[*].amount",
        "reductions[*].date",
        "reductions[*].amount",
    ]
    assert taxcalc_math.INPUT_SOURCE_KEYS["refund_deadline"] == [
        "filing_date",
        "due_date",
        "extended_due_date",
        "payments[*].date",
        "holidays[*].date",
    ]
    assert len(taxcalc_math.INPUT_SOURCE_KEYS["capital_loss_carryover"]) == 6
