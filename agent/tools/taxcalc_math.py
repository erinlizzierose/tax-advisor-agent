"""Exact decimal arithmetic for the tax calculator. Pure: no files, sockets or processes."""

from __future__ import annotations

import re
from datetime import date, timedelta
from decimal import (
    ROUND_DOWN,
    ROUND_HALF_UP,
    Decimal,
    DecimalException,
    Inexact,
    localcontext,
)
from typing import Any, Callable, Dict, List, Optional

MAX_AMOUNT_CHARS = 32
MAX_INTEGER_DIGITS = 15
MAX_DECIMAL_PLACES = 6
WORKING_PRECISION = 100
MAX_OPERANDS = 50
EXACT_OPS = ("add", "subtract", "multiply")

ROUNDING_MODES = {"half_up": ROUND_HALF_UP, "down": ROUND_DOWN}

# A grouped amount starts with a nonzero digit: "0,500" is most likely a decimal comma
_AMOUNT_RE = re.compile(
    r"(?P<int>[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+)(?:\.(?P<frac>[0-9]{1,%d}))?" % MAX_DECIMAL_PLACES
)
_MINUS_SIGNS = ("-", "\u2212")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
PAYMENT_KINDS = ("withholding", "estimated", "other")
DUE_DATE_PAYMENT_KINDS = ("withholding", "estimated")
REVIEW_FLAGS = ("timely_mailing", "disaster_postponement", "disability")
FILING_YEARS = 3
PAYMENT_YEARS = 2
STATUTORY_DUE_MONTH = 4
STATUTORY_DUE_DAY = 15
SATURDAY = 5
SUNDAY = 6
# A weekend plus listed holidays never moves a 7503 day further than this; a longer
# shift means the holiday list is wrong, so the result goes to review
MAX_7503_SHIFT_DAYS = 5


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


def _named_amount(name: str, value: object, non_negative: bool = False) -> Decimal:
    try:
        amount = parse_amount(value)
    except CalcError as exc:
        raise CalcError("%s: %s" % (name, exc))
    if non_negative and amount < 0:
        raise CalcError("%s must be >= 0" % name)
    return amount


def capital_loss_carryover(
    taxable_income: str,
    st_net_before_carryover: str,
    lt_net_before_carryover: str,
    st_carryover_in: str,
    lt_carryover_in: str,
    limit: str,
) -> Dict[str, str]:
    income = _named_amount("taxable_income", taxable_income)
    st_net = _named_amount("st_net_before_carryover", st_net_before_carryover)
    lt_net = _named_amount("lt_net_before_carryover", lt_net_before_carryover)
    st_in = _named_amount("st_carryover_in", st_carryover_in, non_negative=True)
    lt_in = _named_amount("lt_carryover_in", lt_carryover_in, non_negative=True)
    cap = _named_amount("limit", limit, non_negative=True)
    zero = Decimal(0)

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.traps[Inexact] = True
        try:
            # Schedule D line 7: net short-term gain or loss, including the carryover in
            line7 = st_net - st_in
            # Schedule D line 15: net long-term gain or loss, including the carryover in
            line15 = lt_net - lt_in
            # Schedule D line 16: combined net gain or loss
            line16 = line7 + line15
            # Schedule D line 21: allowed loss deduction, capped at the limit
            deduction = min(cap, -line16) if line16 < 0 else zero
            # Worksheet line 1: taxable income as figured on the return, may be negative; for 2017
            # and earlier, Form 1040 line 41, before the exemption deduction (1212(b)(2)(B))
            # Worksheet line 2: the Schedule D line 21 deduction
            w2 = deduction
            # Worksheet line 3: taxable income plus the deduction, not below zero
            w3 = max(zero, income + w2)
            # Worksheet line 4: the smaller of line 2 or line 3
            w4 = min(w2, w3)
            # Worksheet line 5: short-term loss, as a positive amount
            w5 = -line7 if line7 < 0 else zero
            # Worksheet line 6: long-term gain, not below zero
            w6 = max(zero, line15)
            # Worksheet line 8: short-term carryover out
            w8 = max(zero, w5 - (w4 + w6))
            # Worksheet line 9: long-term loss, as a positive amount
            w9 = -line15 if line15 < 0 else zero
            # Worksheet line 10: short-term gain, not below zero
            w10 = max(zero, line7)
            # Worksheet line 11: line 4 less line 5, not below zero
            w11 = max(zero, w4 - w5)
            # Worksheet line 13: long-term carryover out
            w13 = max(zero, w9 - (w10 + w11))
            total = w8 + w13
        except DecimalException as exc:
            raise CalcError("arithmetic failed: %s" % type(exc).__name__)
    return {
        "deduction_used": _checked_result(deduction),
        "worksheet_line4": _checked_result(w4),
        "st_carryover_out": _checked_result(w8),
        "lt_carryover_out": _checked_result(w13),
        "total_carryover_out": _checked_result(total),
    }


_ADDITION = 0
_REDUCTION = 1


def _basis_items(name: str, items: object, kind: int) -> List[Any]:
    if not isinstance(items, list):
        raise CalcError("%s must be a list of {date, label, amount} items" % name)
    parsed = []
    for index, item in enumerate(items):
        where = "%s[%d]" % (name, index)
        if not isinstance(item, dict) or set(item) != {"date", "label", "amount"}:
            raise CalcError("%s must be an object with date, label and amount" % where)
        label = item["label"]
        if not isinstance(label, str) or not label:
            raise CalcError("%s.label must be a non-empty string" % where)
        when = _named_date("%s.date" % where, item["date"])
        amount = _named_amount("%s '%s'" % (where, label), item["amount"], True)
        parsed.append((when, kind, index, label, amount))
    return parsed


def basis_rollforward(
    opening: str, additions: List[Dict[str, str]], reductions: List[Dict[str, str]]
) -> Dict[str, str]:
    running = _named_amount("opening", opening, non_negative=True)
    # Date order; on the same date additions come before reductions, each list in its given order
    steps = sorted(
        _basis_items("additions", additions, _ADDITION) + _basis_items("reductions", reductions, _REDUCTION),
        key=lambda step: step[:3],
    )

    with localcontext() as ctx:
        ctx.prec = WORKING_PRECISION
        ctx.traps[Inexact] = True
        try:
            for when, kind, _index, label, amount in steps:
                running = running + amount if kind == _ADDITION else running - amount
                if running < 0:
                    raise CalcError(
                        "basis below zero by %s at reduction '%s' dated %s"
                        % (format_amount(-running), label, when.isoformat())
                    )
        except DecimalException as exc:
            raise CalcError("arithmetic failed: %s" % type(exc).__name__)
    return {"closing": _checked_result(running)}


def _named_date(name: str, value: object) -> date:
    if not isinstance(value, str) or _DATE_RE.fullmatch(value) is None:
        raise CalcError("%s must be a calendar date in ISO form" % name)
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise CalcError("%s is not a real calendar date" % name)


def _dict_items(name: str, items: object, keys: set) -> List[Dict[str, Any]]:
    if not isinstance(items, list):
        raise CalcError("%s must be a list" % name)
    for index, item in enumerate(items):
        if not isinstance(item, dict) or set(item) != keys:
            raise CalcError("%s[%d] must be an object with: %s" % (name, index, ", ".join(sorted(keys))))
    return items


def _anniversary(start: date, years: int) -> Optional[date]:
    # A 29 February start has no certain anniversary; the caller routes it to review
    if start.month == 2 and start.day == 29:
        return None
    try:
        return start.replace(year=start.year + years)
    except ValueError:
        raise CalcError("anniversary is out of the supported date range")


def _next_business_day(day: date, holiday_dates: set) -> date:
    # The day itself, or the next one that is not a weekend or a listed holiday (7503)
    try:
        while day.weekday() in (SATURDAY, SUNDAY) or day in holiday_dates:
            day = day + timedelta(days=1)
    except OverflowError:
        raise CalcError("deadline is out of the supported date range")
    return day


def _7503_day(day: date, holiday_dates: set) -> Optional[date]:
    # The 7503 day, or None when the listed holidays move it more than MAX_7503_SHIFT_DAYS
    moved = _next_business_day(day, holiday_dates)
    return moved if (moved - day).days <= MAX_7503_SHIFT_DAYS else None


def refund_deadline(
    filing_date: str,
    due_date: str,
    extended_due_date: str,
    payments: List[Dict[str, str]],
    holidays: List[Dict[str, str]],
    flags: List[str],
) -> Dict[str, str]:
    # due_date is the statutory last day, never the 7503-shifted or extended one:
    # 6072(a), 6513(a), 6513(b)(1) and Rev. Rul. 2003-41 (Situation 1)
    filed = _named_date("filing_date", filing_date)
    due = _named_date("due_date", due_date)
    if due.month != STATUTORY_DUE_MONTH or due.day != STATUTORY_DUE_DAY:
        raise CalcError(
            "due_date must be April 15 (the statutory due date for a calendar-year individual return), "
            "without extension and not moved by \u00a77503; fiscal-year returns are not supported"
        )
    extended = None
    if extended_due_date != "":
        extended = _named_date("extended_due_date", extended_due_date)
        if extended <= due:
            raise CalcError('extended_due_date must be after due_date, or "" when there is no extension')

    deemed_payments = []
    for index, item in enumerate(_dict_items("payments", payments, {"date", "kind"})):
        paid = _named_date("payments[%d].date" % index, item["date"])
        if item["kind"] not in PAYMENT_KINDS:
            raise CalcError("payments[%d].kind must be one of: %s" % (index, ", ".join(PAYMENT_KINDS)))
        # Withholding and estimated tax are deemed paid on the due date whatever their own
        # date (6513(b)(1), (b)(2)); any other payment made early is deemed paid then (6513(a))
        deemed_payments.append(due if item["kind"] in DUE_DATE_PAYMENT_KINDS else max(paid, due))

    holiday_dates = set()
    for index, item in enumerate(_dict_items("holidays", holidays, {"date", "name"})):
        holiday_dates.add(_named_date("holidays[%d].date" % index, item["date"]))
        if not isinstance(item["name"], str) or not item["name"]:
            raise CalcError("holidays[%d].name must be a non-empty string" % index)

    if not isinstance(flags, list):
        raise CalcError("flags must be a list")
    for flag in flags:
        if not isinstance(flag, str) or flag not in REVIEW_FLAGS:
            raise CalcError("flags entries must be among: %s" % ", ".join(REVIEW_FLAGS))

    needs_review = bool(flags)
    # A return filed late without a covering extension: withholding and estimated tax are
    # deemed paid on the due date, which can fall outside the 6511(b)(2)(A) lookback of a
    # claim made by the 3-year date, so the refundable amount may be nil
    # (Rev. Rul. 76-511, as described in Rev. Rul. 2003-41). A return filed on the 7503 day
    # after the last day (due or extended) is timely, and the shift counts as an extension
    # for 6511(b)(2)(A) (Rev. Rul. 2003-41, Situation 3)
    last_day = due if extended is None else extended
    if filed > last_day and filed != _7503_day(last_day, holiday_dates):
        needs_review = True
    deemed_filing = max(filed, due)
    three_year = _anniversary(deemed_filing, FILING_YEARS)
    latest_payment = max(deemed_payments) if deemed_payments else None
    two_year = _anniversary(latest_payment, PAYMENT_YEARS) if latest_payment else None

    candidates = [three_year]
    if latest_payment is not None:
        candidates.append(two_year)
    unadjusted = None if None in candidates else max(candidates)
    if unadjusted is None:
        needs_review = True
    # A claim after the 3-year date recovers only tax paid in the 2 years before it
    # (6511(b)(2)(B)), so the 2-year date is never given as a final deadline
    elif two_year is not None and two_year > three_year:
        needs_review = True

    final = None
    if unadjusted is not None and not needs_review:
        final = _7503_day(unadjusted, holiday_dates)
        if final is None:
            needs_review = True

    def iso(value: Optional[date]) -> str:
        return value.isoformat() if value is not None else ""

    return {
        "deemed_filing_date": iso(deemed_filing),
        "three_year_date": iso(three_year),
        "latest_deemed_payment": iso(latest_payment),
        "two_year_date": iso(two_year),
        "unadjusted_deadline": iso(unadjusted),
        "final_deadline": iso(final),
        "status": "needs_review" if needs_review else "computed",
    }


FUNCTIONS: Dict[str, Callable[..., Dict[str, str]]] = {
    "arithmetic": arithmetic,
    "capital_loss_carryover": capital_loss_carryover,
    "basis_rollforward": basis_rollforward,
    "refund_deadline": refund_deadline,
}

INPUT_SOURCE_KEYS: Dict[str, List[str]] = {
    "arithmetic": ["operands[*]"],
    "capital_loss_carryover": [
        "taxable_income",
        "st_net_before_carryover",
        "lt_net_before_carryover",
        "st_carryover_in",
        "lt_carryover_in",
        "limit",
    ],
    "basis_rollforward": [
        "opening",
        "additions[*].date",
        "additions[*].amount",
        "reductions[*].date",
        "reductions[*].amount",
    ],
    "refund_deadline": [
        "filing_date",
        "due_date",
        "extended_due_date",
        "payments[*].date",
        "holidays[*].date",
    ],
}
