"""Recheck money amounts in tax-advisor files before they are written. Stdlib only."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Tuple

import taxcalc_math


class RecheckError(ValueError):
    pass


@dataclass
class Trace:
    kind: str  # "calc", "source" or "user"
    ref: str
    output: Optional[str]


@dataclass
class Value:
    raw: str
    amount: Optional[Decimal]
    date: Optional[str]
    line: int
    trace: Optional[Trace]
    in_table_amount_column: bool


@dataclass
class CalcRow:
    id: str
    purpose: str
    function: str
    inputs: dict
    result: dict
    sources: Dict[str, Trace]
    status: str
    line: int


AMOUNT_HEADERS = {
    "Opening",
    "Current-year result",
    "Deduction used",
    "Closing",
    "Amount",
    "Basis",
    "Additions",
    "Reductions",
}
CALC_COLUMNS = ("ID", "Purpose", "Function", "Inputs", "Result", "Sources", "Status")
CALC_HEADER = "| " + " | ".join(CALC_COLUMNS) + " |"
_CALC_SKIPPED = {CALC_COLUMNS.index("Inputs"), CALC_COLUMNS.index("Result")}
_AMOUNT_KEYS = {h.lower() for h in AMOUNT_HEADERS}

_CALC_ID = r"C-[0-9]{4}-[0-9]{2,}"
_CALC_ID_RE = re.compile(_CALC_ID)
_CALC_TRACE_RE = re.compile(r"\[(?P<ref>%s)(?::(?P<out>[a-z_]+))?\]" % _CALC_ID)
_SOURCE_TRACE_RE = re.compile(r"\[S:[ \t]+(?P<path>[^\s\]]+)(?:[ \t]+(?P<loc>[^\]]*?))?[ \t]*\]")
_USER_TRACE_RE = re.compile(r"\[U:[ \t]+(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})[ \t]*\]")
_TRACE_START_RE = re.compile(r"\[(?:C-|S:|U:)")
_STATUS_RE = re.compile(r"current|superseded by %s" % _CALC_ID)
_SOURCE_KEY = r"[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])*"
_SOURCE_ENTRY_RE = re.compile(r"(?P<key>%s(?:\.%s)*): (?P<trace>\[[^\]]*\])" % (_SOURCE_KEY, _SOURCE_KEY))

# A number may not touch a letter, digit, comma or dot, nor an underscore glued to a word (TY_2024).
_BOUNDARY = r"(?<![^\W_])(?<![.,])(?<![^\W_]_)"
_TOKEN_RE = re.compile(_BOUNDARY + r"(?P<sign>[-\u2212(])?(?P<dollar>\$ ?)?(?P<body>[0-9](?:[^\W_]|[.,])*)")
_DATE_RE = re.compile(_BOUNDARY + r"(?<![-\u2212])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![^\W_]|-)")
_TWO_DECIMALS_RE = re.compile(r"[0-9]+\.[0-9]{2}")
_GAP_RE = re.compile(r"[*_` \t]*")
_SEPARATOR_CELL_RE = re.compile(r":?-+:?")
_LINE_SPLIT_RE = re.compile(r"\r?\n")
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
# A bare number cited to a source right after one of these words is a locator ("line 16"), not an amount.
_LOCATOR_BEFORE_RE = re.compile(
    r"(?:(?<![^\W_])(?:lines?|box|pp?\.|page|part|step|no\.|schedule|form|pub\.|year|ty)[*_` \t]+|§[*_` \t]*)$",
    re.IGNORECASE,
)

_Span = Tuple[int, int, Trace]  # start, end (exclusive), trace


def parse_trace(text: str) -> Trace:
    """Parse one whole trace such as [C-2024-01:closing], [S: path p.2] or [U: 2026-11-20]."""
    match = _CALC_TRACE_RE.fullmatch(text)
    if match:
        return Trace("calc", match.group("ref"), match.group("out"))
    match = _SOURCE_TRACE_RE.fullmatch(text)
    if match:
        return Trace("source", match.group("path"), match.group("loc") or None)
    match = _USER_TRACE_RE.fullmatch(text)
    if match:
        try:
            date.fromisoformat(match.group("date"))
        except ValueError:
            raise RecheckError("malformed trace '%s'" % text) from None
        return Trace("user", match.group("date"), None)
    raise RecheckError("malformed trace '%s'" % text)


def _mask_traces(text: str, line: int) -> Tuple[str, List[_Span]]:
    """Find every trace, check it, and blank its inside so nothing in it is scanned."""
    spans: List[_Span] = []
    chars = list(text)
    pos = 0
    while True:
        match = _TRACE_START_RE.search(text, pos)
        if match is None:
            break
        start = match.start()
        close = text.find("]", start)
        if close < 0:
            raise RecheckError("%d: malformed trace '%s'" % (line, text[start:].strip()))
        end = close + 1
        try:
            trace = parse_trace(text[start:end])
        except RecheckError as exc:
            raise RecheckError("%d: %s" % (line, exc)) from None
        spans.append((start, end, trace))
        chars[start + 1 : close] = " " * (close - start - 1)
        pos = end
    return "".join(chars), spans


def _trace_after(masked: str, pos: int, spans: List[_Span]) -> Optional[Trace]:
    pos = _GAP_RE.match(masked, pos).end()
    for start, _, trace in spans:
        if start == pos:
            return trace
    return None


def _scan_prose(text: str, line: int, out: List[Value]) -> None:
    masked, spans = _mask_traces(text, line)
    found: List[Tuple[int, Value]] = []
    for match in _DATE_RE.finditer(masked):
        trace = _trace_after(masked, match.end(), spans)
        if trace is not None:
            found.append((match.start(), Value(match.group(), None, match.group(), line, trace, False)))
            masked = masked[: match.start()] + " " * len(match.group()) + masked[match.end() :]
    for match in _TOKEN_RE.finditer(masked):
        sign, dollar, body = match.group("sign"), match.group("dollar"), match.group("body")
        body = body.rstrip(".,")
        end = match.start("body") + len(body)
        start = match.start()
        if sign == "(":
            if masked[end : end + 1] == ")":
                end += 1
                body = "(" + body + ")"
            else:
                start += 1
        elif sign:
            body = sign + body
        raw = masked[start:end]
        trace = _trace_after(masked, end, spans)
        bare = body.strip("()").lstrip("-\u2212")
        two_decimals = _TWO_DECIMALS_RE.fullmatch(bare) is not None and masked[end : end + 1] != "%"
        money_form = bool(dollar) or "," in body or two_decimals
        if not (money_form or trace):
            continue
        if not money_form and trace.kind == "source" and _LOCATOR_BEFORE_RE.search(masked, 0, start):
            continue
        try:
            amount = taxcalc_math.parse_amount(body)
        except taxcalc_math.CalcError:
            if dollar or "," in body:
                raise RecheckError("%d: unreadable amount '%s'" % (line, raw)) from None
            continue
        found.append((start, Value(raw, amount, None, line, trace, False)))
    out.extend(value for _, value in sorted(found, key=lambda item: item[0]))


def _scan_amount_cell(text: str, line: int) -> Optional[Value]:
    masked, spans = _mask_traces(text, line)
    trace = None
    rest = masked
    while True:
        tail = rest.rstrip(" \t*_`")
        last = next((span for span in spans if span[1] == len(tail)), None)
        if last is None:
            break
        trace = last[2]
        rest = rest[: last[0]]
    core = re.sub(r"[*_`$]", "", rest).strip()
    if not any(ch.isdigit() for ch in core):
        return None
    try:
        amount = taxcalc_math.parse_amount(core)
    except taxcalc_math.CalcError:
        raise RecheckError("%d: amount cell must hold one amount" % line) from None
    return Value(core, amount, None, line, trace, True)


def _is_row(line: str) -> bool:
    return "|" in line


def _cells(line: str) -> List[str]:
    text = line.strip()
    if text.startswith("|"):
        text = text[1:]
    if text.endswith("|") and not text.endswith("\\|"):
        text = text[:-1]
    return _CELL_SPLIT_RE.split(text)


def _is_separator(line: str) -> bool:
    if not _is_row(line):
        return False
    return all(_SEPARATOR_CELL_RE.fullmatch(cell.strip()) for cell in _cells(line))


def _header_key(cell: str) -> str:
    return cell.strip(" \t*_`").lower()


def _is_calc_header(cells: List[str]) -> bool:
    return tuple(cell.strip() for cell in cells) == CALC_COLUMNS


def _split_lines(text: str) -> List[str]:
    return _LINE_SPLIT_RE.split(text)


def scan_values(text: str) -> List[Value]:
    """Every money amount, and every value carrying a trace, with the trace that follows it."""
    lines = _split_lines(text)
    out: List[Value] = []
    amount_columns: Optional[set] = None
    skipped: set = set()
    width = 0
    index = 0
    while index < len(lines):
        line, number = lines[index], index + 1
        if amount_columns is not None and not _is_row(line):
            amount_columns, skipped = None, set()
        if amount_columns is None and _is_row(line) and index + 1 < len(lines) and _is_separator(lines[index + 1]):
            header = _cells(line)
            width = len(header)
            amount_columns = {i for i, cell in enumerate(header) if _header_key(cell) in _AMOUNT_KEYS}
            skipped = set(_CALC_SKIPPED) if _is_calc_header(header) else set()
            _scan_prose(line, number, out)
            index += 2
            continue
        if amount_columns is None:
            _scan_prose(line, number, out)
        else:
            cells = _cells(line)
            if (amount_columns or skipped) and len(cells) != width:
                raise RecheckError("%d: table row has %d cells, header has %d" % (number, len(cells), width))
            for i, cell in enumerate(cells):
                if i in skipped:
                    continue
                if i in amount_columns:
                    value = _scan_amount_cell(cell, number)
                    if value is not None:
                        out.append(value)
                else:
                    _scan_prose(cell, number, out)
        index += 1
    return out


def _reject_number(text: str) -> None:
    raise ValueError("amounts must be JSON strings, not numbers")


def _json_object(text: str, column: str, line: int) -> dict:
    try:
        data = json.loads(
            text, parse_float=_reject_number, parse_int=_reject_number, parse_constant=_reject_number
        )
    except ValueError as exc:
        raise RecheckError("%d: %s is not valid: %s" % (line, column, exc)) from None
    if not isinstance(data, dict):
        raise RecheckError("%d: %s must be a JSON object" % (line, column))
    return data


def _parse_sources(text: str, line: int) -> Dict[str, Trace]:
    sources: Dict[str, Trace] = {}
    if not text:
        return sources
    for entry in text.split("; "):
        match = _SOURCE_ENTRY_RE.fullmatch(entry)
        if match is None:
            raise RecheckError("%d: Sources entry must be 'key: <trace>': '%s'" % (line, entry))
        key = match.group("key")
        if key in sources:
            raise RecheckError("%d: Sources names '%s' twice" % (line, key))
        try:
            sources[key] = parse_trace(match.group("trace"))
        except RecheckError as exc:
            raise RecheckError("%d: %s" % (line, exc)) from None
    return sources


def _parse_calc_row(line: str, number: int) -> CalcRow:
    cells = [cell.strip() for cell in _cells(line)]
    if len(cells) != len(CALC_COLUMNS):
        raise RecheckError("%d: calculation row must have %d cells, found %d" % (number, len(CALC_COLUMNS), len(cells)))
    row_id, purpose, function, inputs, result, sources, status = cells
    if not _CALC_ID_RE.fullmatch(row_id):
        raise RecheckError("%d: bad calculation ID '%s'" % (number, row_id))
    if not _STATUS_RE.fullmatch(status):
        raise RecheckError("%d: Status must be 'current' or 'superseded by C-YYYY-NN'" % number)
    return CalcRow(
        id=row_id,
        purpose=purpose,
        function=function,
        inputs=_json_object(inputs, "Inputs", number),
        result=_json_object(result, "Result", number),
        sources=_parse_sources(sources, number),
        status=status,
        line=number,
    )


def parse_calc_sheet(text: str) -> List[CalcRow]:
    """The rows of the one calculation table in a CALCULATIONS.md file."""
    lines = _split_lines(text)
    headers = [i for i, line in enumerate(lines) if _is_row(line) and _is_calc_header(_cells(line))]
    if not headers:
        raise RecheckError("no calculation table")
    if len(headers) > 1:
        raise RecheckError("%d: second calculation table" % (headers[1] + 1))
    start = headers[0]
    if start + 1 >= len(lines) or not _is_separator(lines[start + 1]):
        raise RecheckError("%d: calculation header must be followed by a separator row" % (start + 2))
    rows: List[CalcRow] = []
    for index in range(start + 2, len(lines)):
        if not _is_row(lines[index]):
            break
        rows.append(_parse_calc_row(lines[index], index + 1))
    return rows
