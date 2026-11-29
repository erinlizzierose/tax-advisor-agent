import ast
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
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_plain_lt_loss():
    assert _clc("100000", "0", "-10000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "7000",
        "total_carryover_out": "7000",
    }


def test_clc_negative_taxable_income():
    assert _clc("-2000", "0", "-10000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "9000",
        "total_carryover_out": "9000",
    }


def test_clc_st_loss_lt_gain():
    assert _clc("50000", "-4000", "1000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "st_carryover_out": "0",
        "lt_carryover_out": "0",
        "total_carryover_out": "0",
    }


def test_clc_both_losses():
    assert _clc("80000", "-6000", "-2000", "0", "0", "3000") == {
        "deduction_used": "3000",
        "st_carryover_out": "3000",
        "lt_carryover_out": "2000",
        "total_carryover_out": "5000",
    }


def test_clc_separate_return_limit():
    assert _clc("80000", "0", "-5000", "0", "0", "1500") == {
        "deduction_used": "1500",
        "st_carryover_out": "0",
        "lt_carryover_out": "3500",
        "total_carryover_out": "3500",
    }


def test_clc_rejects_negative_carryover_in():
    with pytest.raises(CalcError, match="lt_carryover_in"):
        _clc("100000", "0", "0", "0", "-1", "3000")
