"""Exact decimal arithmetic for the tax calculator. Pure: no files, sockets or processes."""

from __future__ import annotations

import re
from decimal import (
    ROUND_DOWN,
    ROUND_HALF_UP,
    Decimal,
    DecimalException,
    Inexact,
    localcontext,
)
from typing import Dict, List, Optional

MAX_AMOUNT_CHARS = 32
MAX_INTEGER_DIGITS = 15
MAX_DECIMAL_PLACES = 6
WORKING_PRECISION = 100
MAX_OPERANDS = 50
EXACT_OPS = ("add", "subtract", "multiply")

ROUNDING_MODES = {"half_up": ROUND_HALF_UP, "down": ROUND_DOWN}

_AMOUNT_RE = re.compile(
    r"(?P<int>[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.(?P<frac>[0-9]{1,%d}))?" % MAX_DECIMAL_PLACES
)
_MINUS_SIGNS = ("-", "\u2212")


class CalcError(ValueError):
    pass


def parse_amount(value: object) -> Decimal:
    if not isinstance(value, str):
        raise CalcError("amount must be a string")
    if not value or len(value) > MAX_AMOUNT_CHARS:
        raise CalcError("amount must be 1 to %d characters" % MAX_AMOUNT_CHARS)
    text = value
    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]
    elif text[0] in _MINUS_SIGNS:
        negative = True
        text = text[1:]
    match = _AMOUNT_RE.fullmatch(text)
    if match is None:
        raise CalcError("not a valid amount: %r" % value)
    integer = match.group("int").replace(",", "")
    if len(integer) > MAX_INTEGER_DIGITS:
        raise CalcError("amount has more than %d integer digits" % MAX_INTEGER_DIGITS)
    fraction = match.group("frac")
    number = Decimal(integer + ("." + fraction if fraction else ""))
    return -number if negative else number


def format_amount(d: Decimal) -> str:
    if d.is_zero():
        d = d.copy_abs()
    return format(d, "f")


def _places(places: object) -> Decimal:
    if isinstance(places, bool) or not isinstance(places, int):
        raise CalcError("places must be an integer")
    if places < 0 or places > MAX_DECIMAL_PLACES:
        raise CalcError("places must be between 0 and %d" % MAX_DECIMAL_PLACES)
    return Decimal(1).scaleb(-places)


def _rounding(rounding: object) -> str:
    if not isinstance(rounding, str) or rounding not in ROUNDING_MODES:
        raise CalcError("rounding must be one of: %s" % ", ".join(sorted(ROUNDING_MODES)))
    return ROUNDING_MODES[rounding]


def arithmetic(
    op: str,
    operands: List[str],
    places: Optional[int] = None,
    rounding: Optional[str] = None,
) -> Dict[str, str]:
    if not isinstance(op, str):
        raise CalcError("op must be a string")
    if not isinstance(operands, list):
        raise CalcError("operands must be a list of amount strings")
    if len(operands) > MAX_OPERANDS:
        raise CalcError("at most %d operands are allowed" % MAX_OPERANDS)
    values = [parse_amount(item) for item in operands]
    count = len(values)

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        if op in EXACT_OPS:
            ctx.traps[Inexact] = True
        try:
            if op == "add":
                if count < 1:
                    raise CalcError("add needs at least 1 operand")
                result = values[0]
                for item in values[1:]:
                    result = result + item
            elif op == "subtract":
                if count < 2:
                    raise CalcError("subtract needs at least 2 operands")
                result = values[0]
                for item in values[1:]:
                    result = result - item
            elif op == "multiply":
                if count < 1:
                    raise CalcError("multiply needs at least 1 operand")
                result = values[0]
                for item in values[1:]:
                    result = result * item
            elif op == "divide":
                if count != 2:
                    raise CalcError("divide needs exactly 2 operands")
                quantum = _places(places)
                mode = _rounding(rounding)
                if values[1].is_zero():
                    raise CalcError("division by zero")
                result = (values[0] / values[1]).quantize(quantum, rounding=mode)
            elif op == "round":
                if count != 1:
                    raise CalcError("round needs exactly 1 operand")
                quantum = _places(places)
                mode = _rounding(rounding)
                result = values[0].quantize(quantum, rounding=mode)
            else:
                raise CalcError("unknown op: %r" % op)
        except DecimalException as exc:
            raise CalcError("arithmetic failed: %s" % type(exc).__name__)
    return {"result": _checked_result(result)}


def _checked_result(result: Decimal) -> str:
    text = format_amount(result)
    exponent = result.as_tuple().exponent
    if isinstance(exponent, int) and exponent < -MAX_DECIMAL_PLACES:
        raise CalcError(
            "result has more than %d decimal places; round explicitly: %s"
            % (MAX_DECIMAL_PLACES, text[:40])
        )
    try:
        parse_amount(text)
    except CalcError:
        raise CalcError("result out of range: %s" % text[:40])
    return text
