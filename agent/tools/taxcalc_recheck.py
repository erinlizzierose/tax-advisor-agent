"""Recheck money amounts in tax-advisor files before they are written. Stdlib only."""

from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Dict, List, Literal, Optional, Set, Tuple

sys.dont_write_bytecode = True  # this folder is protected: never write __pycache__ into it

import taxcalc_math


class RecheckError(ValueError):
    def __init__(self, message: str, fix: Optional[str] = None) -> None:
        super().__init__(message)
        self.fix = fix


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
    currency: bool = False  # written with $, US$, USD or "dollars"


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
_CALC_TRACE_RE = re.compile(r"\[(?P<ref>%s)(?::(?P<out>[a-z_][a-z0-9_]*))?\]" % _CALC_ID)
# A path with spaces is written in double quotes: [S: "03_TAX_YEARS/TY_2025/W2s/Main W2.pdf" box 1].
_SOURCE_TRACE_RE = re.compile(
    r'\[S:[ \t]+(?:"(?P<qpath>[^"\]\n]+)"|(?P<path>[^\s\]]+))(?:[ \t]+(?P<loc>[^\]]*?))?[ \t]*\]'
)
_USER_TRACE_RE = re.compile(r"\[U:[ \t]+(?P<date>[0-9]{4}-[0-9]{2}-[0-9]{2})[ \t]*\]")
_TRACE_START_RE = re.compile(r"\[(?:C-[0-9]|S:|U:)")
_STATUS_RE = re.compile(r"current|superseded by %s" % _CALC_ID)
_SOURCE_KEY = r"[A-Za-z_][A-Za-z0-9_]*(?:\[[0-9]+\])*"
_SOURCE_ENTRY_RE = re.compile(r"(?P<key>%s(?:\.%s)*): (?P<trace>\[[^\]]*\])" % (_SOURCE_KEY, _SOURCE_KEY))

# A number may not touch a letter, digit, comma or dot, nor an underscore glued to a word (TY_2024).
_BOUNDARY = r"(?<![^\W_])(?<![.,])(?<![^\W_]_)"
_TOKEN_RE = re.compile(
    _BOUNDARY
    + r"(?P<sign>[-\u2212(])?(?P<dollar>(?:US\$|USD|\$)[ \t\u00a0\u2007\u202f]*)?(?P<sign2>[-\u2212])?"
    r"(?P<body>(?:[0-9]|\.(?=[0-9]))(?:[^\W_]|[.,])*)"  # ".75" too: "$.75" is 0.75
)
_CURRENCY_AFTER_RE = re.compile(r"[ \t\u00a0\u2007\u202f]+(?:USD|dollars?)(?![^\W_])", re.IGNORECASE)
# "in 2025 dollars", "constant 2024 dollars": a year that names a price level, not an amount.
_PRICE_LEVEL_BEFORE_RE = re.compile(r"(?<![^\W_])(?:in|constant|real|nominal)[ \t\u00a0\u2007\u202f]+$", re.IGNORECASE)
_YEAR_RE = re.compile(r"(?:19|20)[0-9]{2}")
_DATE_RE = re.compile(_BOUNDARY + r"(?<![-\u2212])[0-9]{4}-[0-9]{2}-[0-9]{2}(?![^\W_]|-)")
_TWO_DECIMALS_RE = re.compile(r"[0-9]*\.[0-9]{2}")
_LEADING_DECIMAL_RE = re.compile(r"(?<![0-9])\.(?=[0-9])")
_GAP_RE = re.compile(r"[*_` \t]*")
_SEPARATOR_CELL_RE = re.compile(r":?-+:?")
_LINE_SPLIT_RE = re.compile(r"\r?\n")
_CELL_SPLIT_RE = re.compile(r"(?<!\\)\|")
# A bare number cited to a source right after one of these words is a locator ("line 16"), not an amount.
_LOCATOR_BEFORE_RE = re.compile(
    r"(?:(?<![^\W_])(?:lines?|box|pp?\.|page|part|step|no\.|schedule|form|pub\.|year|ty)[*_` \t]+|§[*_` \t]*)$",
    re.IGNORECASE,
)

# A two-decimal number right after one of these (or followed by "-<digits>") is a section or
# regulation number ("Treas. Reg. 1.83-4", "D.C. Code 1-612.02", "sec. 3.01"), not money.
_SECTION_BEFORE_RE = re.compile(
    r"(?:§|(?<![^\W_])(?:treas\.?[ \t]+)?(?:regs?\.|regulations?)|(?<![^\W_])code|(?<![^\W_])sec\.|(?<![^\W_])sections?"
    r"|(?<![^\W_])rev\.?[ \t]+(?:proc|rul)\.|(?<![^\W_])pub\.|(?<![^\W_])cfr)[*_` \t]*(?:[0-9]+-)*$",
    re.IGNORECASE,
)
_SECTION_AFTER_RE = re.compile(r"-[0-9]")

_Span = Tuple[int, int, Trace]  # start, end (exclusive), trace
_LOCATOR_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_LOCATOR_GROUPED_RE = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?")
_LOCATOR_FIX = "put the amount before the citation"


def _locator_holds_amount(loc: str) -> bool:
    """A $ or comma-grouped amount or an ISO date inside a citation's locator, where nothing is checked.

    Plain decimals stay allowed: "sec. 3.01" is a section number, not money."""
    if "$" in loc or _LOCATOR_DATE_RE.search(loc):
        return True
    for match in _TOKEN_RE.finditer(loc):
        if _LOCATOR_GROUPED_RE.fullmatch(match.group("body").rstrip(".,")):
            return True
    return False


_QUOTED_START_RE = re.compile(r'\[S:[ \t]+"')


def _trace_path(match: "re.Match[str]") -> str:
    return match.group("qpath") or match.group("path")


def parse_trace(text: str) -> Trace:
    """Parse one whole trace such as [C-2024-01:closing], [S: path p.2] or [U: 2026-11-20]."""
    match = _CALC_TRACE_RE.fullmatch(text)
    if match:
        return Trace("calc", match.group("ref"), match.group("out"))
    match = _SOURCE_TRACE_RE.fullmatch(text)
    if _QUOTED_START_RE.match(text) and (match is None or match.group("qpath") is None):
        raise RecheckError(
            "malformed quoted citation '%s'" % text,
            'write [S: "<path>" <locator>] with one pair of double quotes around the path; a path may not '
            "contain a double quote, so ask the user to rename such a file",
        )
    if match:
        loc = match.group("loc") or None
        if loc is not None and _locator_holds_amount(loc):
            raise RecheckError("citation '%s' holds an amount or date inside it" % text, _LOCATOR_FIX)
        return Trace("source", _trace_path(match), loc)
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
            raise RecheckError("%d: %s" % (line, exc), exc.fix) from None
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
    unbulleted = _BULLET_RE.sub(lambda m: m.group(1) + " ", masked)  # a list bullet "- 1,500" is not a sign
    found: List[Tuple[int, Value]] = []
    read: List[Tuple[int, int]] = []  # the spans of the amounts read, currency markers included
    for match in _DATE_RE.finditer(masked):
        trace = _trace_after(masked, match.end(), spans)
        if trace is not None:
            found.append((match.start(), Value(match.group(), None, match.group(), line, trace, False)))
            masked = masked[: match.start()] + " " * len(match.group()) + masked[match.end() :]
    for match in _TOKEN_RE.finditer(masked):
        sign, dollar, sign2, body = match.group("sign"), match.group("dollar"), match.group("sign2"), match.group("body")
        body = body.rstrip(".,")
        end = match.start("body") + len(body)
        start = match.start()
        if sign2:
            body = sign2 + body  # "$-500"; with a sign before the $ as well it is unreadable
        if sign == "(":
            if masked[end : end + 1] == ")":
                end += 1
                body = "(" + body + ")"
            else:
                start += 1
        elif sign:
            body = sign + body
        raw = masked[start:end]
        digits = match.start("body")
        token = _amount_token(unbulleted, digits, digits + len(match.group("body").rstrip(".,")))
        if token.foreign:
            raise RecheckError(
                "%d: '%s' is in a currency other than US dollars; the checker reads only US dollars"
                % (line, unbulleted[token.start : token.end].strip()),
                _FOREIGN_FIX,
            )
        after = _CURRENCY_AFTER_RE.match(masked, end)
        if (
            after is not None
            and not (dollar or sign or sign2)
            and _YEAR_RE.fullmatch(body)
            and _PRICE_LEVEL_BEFORE_RE.search(masked, 0, start)
        ):
            after = None
        currency = bool(dollar) or after is not None
        if after is not None:
            end = after.end()
            raw = masked[start:end]
        trace = _trace_after(masked, end, spans)
        bare = body.strip("()").lstrip("-\u2212")
        two_decimals = _TWO_DECIMALS_RE.fullmatch(bare) is not None and masked[end : end + 1] != "%"
        if two_decimals and not (currency or sign or sign2 or "," in body):
            if _SECTION_AFTER_RE.match(masked, end) or _SECTION_BEFORE_RE.search(masked, 0, start):
                two_decimals = False
        money_form = currency or "," in body or two_decimals
        if not (money_form or trace):
            continue
        if not money_form and trace.kind == "source" and _LOCATOR_BEFORE_RE.search(masked, 0, start):
            continue
        try:
            amount = taxcalc_math.parse_amount(_LEADING_DECIMAL_RE.sub("0.", body))
        except taxcalc_math.CalcError:
            if currency or "," in body:
                raise RecheckError("%d: unreadable amount '%s'" % (line, raw)) from None
            continue
        _check_token_sign(unbulleted, line, token, amount, money_form)
        found.append((start, Value(raw, amount, None, line, trace, False, currency)))
        read.append((min(token.start, start), max(token.end, end)))
    _reject_unread_markers(masked, line, read)
    out.extend(value for _, value in sorted(found, key=lambda item: item[0]))


def _reject_unread_markers(masked: str, line: int, read: List[Tuple[int, int]]) -> None:
    """Every currency marker in the agent's text ($, US$, USD, other currency symbols and listed codes)
    must belong to an amount the scan read. Any other marker ("the $ amount", "$.x", "$$1,500") means a
    spelling the parser doesn't understand, which must not pass silently."""
    index = 0
    while index < len(masked):
        end, kind = _marker_forward(masked, index)
        if kind is None or (masked[index].isalpha() and _at(masked, index - 1).isalpha()):
            index += 1
            continue
        if not any(start <= index and end <= stop for start, stop in read):
            raise RecheckError(
                "%d: unreadable amount next to '%s'" % (line, masked[index:end]),
                "write each amount in US dollars as digits right after the $ (as $0.75 or $1,500), or the "
                "currency in words when no amount goes with it",
            )
        index = end


_SPACED_SIGN_FIX = "write the sign against the amount, as -1,500 or (1,500)"
_FOREIGN_FIX = "write the amount in US dollars, converted by a calculation row whose exchange rate is cited"
_NEIGHBOUR_FIX = (
    "write the amount in US dollars with only ASCII spaces, letters, digits, the line's start or end, or one of "
    ": | , ; . ! ? \" ' ` * _ ( ) [ ] = % next to it (a colon instead of a dash, 'to' instead of a range dash)"
)
# A list bullet at the start of a line ("- 1,500", "> - 1,500"): blanked before signs are read.
_BULLET_RE = re.compile(r"^([ \t>]*)[-\u2212*+](?=[ \t])")


def _check_token_sign(text: str, line: int, token: _Token, amount: Decimal, money_form: bool) -> None:
    """The amount the prose reading gives must carry the sign its whole token shows. A sign the token
    can't read ("- 1,500" mid-line, "1,500 CR") blocks a money amount; a sign the reading missed or
    added ("( 1,500 )", "1,500 USD-", "(1,500 USD)") blocks any amount."""
    raw = text[token.start : token.end].strip()
    if token.outside:
        name = unicodedata.name(token.outside, "U+%04X" % ord(token.outside))
        raise RecheckError("%d: '%s' is next to %s, which the checker doesn't read next to an amount" % (line, raw, name), _NEIGHBOUR_FIX)
    if token.sign == "?":
        if money_form:
            raise RecheckError("%d: the sign of '%s' is ambiguous" % (line, raw), _SPACED_SIGN_FIX)
        return
    if token.sign == "word" or amount == 0:
        return
    if (amount < 0) != (token.sign is not None):
        raise RecheckError("%d: the sign of '%s' is ambiguous" % (line, raw), _SPACED_SIGN_FIX)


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
        amount = taxcalc_math.parse_amount(_LEADING_DECIMAL_RE.sub("0.", core))
    except taxcalc_math.CalcError:
        raise RecheckError("%d: amount cell must hold one amount" % line) from None
    plain = re.sub(r"[*_`]", " ", rest)
    run = _SOURCE_RUN_RE.search(plain)
    if run is not None:
        token = _amount_token(plain, run.start(), run.end())
        if token.foreign:
            raise RecheckError("%d: '%s' is in a currency other than US dollars" % (line, core), _FOREIGN_FIX)
        _check_token_sign(plain, line, token, amount, True)
    return Value(core, amount, None, line, trace, True, "$" in rest)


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


_HEADER_ALIASES = {
    "opening balance": "opening",
    "beginning balance": "opening",
    "closing balance": "closing",
    "ending balance": "closing",
}


def _header_key(cell: str) -> str:
    key = " ".join(cell.strip(" \t*_`").lower().split())
    return _HEADER_ALIASES.get(key, key)


def _is_calc_header(cells: List[str]) -> bool:
    return tuple(cell.strip() for cell in cells) == CALC_COLUMNS


def _split_lines(text: str) -> List[str]:
    return _LINE_SPLIT_RE.split(text)


def scan_values(text: str, basis_is_amount: bool = True) -> List[Value]:
    """Every money amount, and every value carrying a trace, with the trace that follows it.

    basis_is_amount=False reads a "Basis" column as prose (the reason for an assumption)."""
    amount_keys = _AMOUNT_KEYS if basis_is_amount else _AMOUNT_KEYS - {"basis"}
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
            amount_columns = {i for i, cell in enumerate(header) if _header_key(cell) in amount_keys}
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


def _has_int(value: object) -> bool:
    if isinstance(value, int):
        return True
    if isinstance(value, list):
        return any(_has_int(item) for item in value)
    if isinstance(value, dict):
        return any(_has_int(item) for item in value.values())
    return False


def _json_object(text: str, column: str, line: int) -> dict:
    try:
        data = json.loads(text, parse_float=_reject_number, parse_int=int, parse_constant=_reject_number)
    except ValueError as exc:
        raise RecheckError("%d: %s is not valid: %s" % (line, column, exc)) from None
    if not isinstance(data, dict):
        raise RecheckError("%d: %s must be a JSON object" % (line, column))
    # The only JSON integer allowed is arithmetic's top-level "places" in Inputs; amounts are strings.
    allowed = {"places"} if column == "Inputs" else set()
    for key, value in data.items():
        if key in allowed and isinstance(value, int) and not isinstance(value, bool):
            continue
        if _has_int(value):
            raise RecheckError(
                "%d: %s is not valid: amounts must be JSON strings, not numbers (%s)" % (line, column, key)
            )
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
            raise RecheckError("%d: %s" % (line, exc), exc.fix) from None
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


# --- The rules ---------------------------------------------------------------

READY_LINE = "Filing readiness: READY"
FACT_REGISTER = "00_CONTROL/FACT_REGISTER.md"
SOURCE_LEDGER = "00_CONTROL/SOURCE_LEDGER.md"
INPUTS_HEADING = "## Inputs to verify"
EXISTENCE_ONLY = "checked for existence only"
EXISTENCE_ONLY_NOTE = EXISTENCE_ONLY + " — verify the value yourself"
_OPEN_DIRS = ("00_CONTROL", "02_RESEARCH", "04_LONG_TERM_RECORDS")
_SEED = ("01_STRATEGY", "STRATEGY_SEED.md")
_YEAR_DIR_RE = re.compile(r"TY_[0-9]{4}")
_SHEET_PATH_RE = re.compile(r"03_TAX_YEARS/TY_([0-9]{4})/WORKING/CALCULATIONS\.md")
_CHECKLIST_RE = re.compile(r"03_TAX_YEARS/TY_([0-9]{4})/WORKING/FILING_CHECKLIST\.md")
_TEXT_SUFFIXES = (".md", ".txt", ".csv")
_ERROR_LINE_RE = re.compile(r"([0-9]+): (.*)", re.DOTALL)
_ISO_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_INPUT_KEY_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)(?:\[([0-9]+)\])?(?:\.([A-Za-z_][A-Za-z0-9_]*))?")
# A number in a source: a run of digits with commas or dots between digits, not glued to a word.
# A leading decimal point counts too: "$.75" is 0.75.
_SOURCE_RUN_RE = re.compile(r"(?<![\w.,])(?:[0-9]|\.(?=[0-9]))(?:[0-9]|[.,](?=[0-9]))*")
# Commas only as thousands grouping (1-3 digits, then ",ddd" groups); "1500,500" is not a number.
_SOURCE_NUMBER_RE = re.compile(r"[0-9]{1,3}(?:,[0-9]{3})+(?:\.[0-9]+)?|[0-9]+(?:\.[0-9]+)?|\.[0-9]+")
# A box or line label in a source ("Box 4", "line 15"): a name, never an amount.
_BOX_LINE_RE = re.compile(r"(?<![^\W_])(?:box(?:es)?|lines?)\.?[ \t]*[0-9]{1,3}[a-z]?(?![^\W_])", re.IGNORECASE)
USER_HEADING = "## Stated by the user (no document)"
RESEARCH_HEADING = "## Law and research figures"
_HEADINGS = {"document": INPUTS_HEADING, "user": USER_HEADING, "research": RESEARCH_HEADING}
_KIND_REASON = {
    "document": "it cites a document",
    "user": "the user stated it and no document shows it",
    "research": "it cites research, not a document",
}
_KIND_NEEDS = {"user": "values the user stated", "research": "values cited to research"}
CARRYFORWARD_LEDGER = "04_LONG_TERM_RECORDS/CARRYFORWARD_LEDGER.md"
# Any READY form (bold, list marker, other case, trailing dot, a table cell): fail closed toward the full check.
_READY_RE = re.compile(r"filing\s+readiness\W*ready", re.IGNORECASE)
_DEADLINE_LABEL_RE = re.compile(r"(unadjusted|refund[- ]claim)\s+deadline", re.IGNORECASE)
# What makes a label a field: a colon or a table cell boundary right after it, past markup or "(federal)".
_DEADLINE_FIELD_RE = re.compile(r"[*_`\s]*(?:\([^)]*\))?[*_`\s]*([:|])")
_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
_MONTH_NAMES = sorted({m for m in _MONTHS} | {m[:3] for m in _MONTHS} | {"Sept"}, key=len, reverse=True)
_PROSE_DATE_RE = re.compile(
    r"(?<![^\W_])(%s)\.?\s+([0-9]{1,2}),?\s+([0-9]{4})(?![0-9])" % "|".join(_MONTH_NAMES), re.IGNORECASE
)
_SUPERSEDED = "superseded by "

_Key = Tuple[str, object]  # ("a", Decimal) or ("d", ISO date)


def _writable_parts(parts: List[str]) -> bool:
    if len(parts) == 1:
        return parts[0] == "CURRENT_STATE.md"
    top = parts[0]
    if top in _OPEN_DIRS:
        return True
    if top == _SEED[0]:
        return tuple(parts) != _SEED
    if top == "03_TAX_YEARS":
        return len(parts) >= 4 and _YEAR_DIR_RE.fullmatch(parts[1]) is not None and parts[2] == "WORKING"
    return False


def _plain_parts(path: str) -> Optional[List[str]]:
    if not path or path.startswith("/") or "\\" in path or re.match(r"[A-Za-z]:", path):
        return None
    parts = path.split("/")
    if any(part in ("", ".", "..") for part in parts):
        return None
    return parts


def is_agent_writable(path: str) -> bool:
    """The core.md write allow-list, with exact folder-name casing, for a workspace-relative POSIX path."""
    parts = _plain_parts(path)
    return parts is not None and _writable_parts(parts)


_CANON_DIRS = {name.lower(): name for name in _OPEN_DIRS + (_SEED[0], "03_TAX_YEARS", "WORKING")}
_CANON_FILES = {
    name.lower(): name
    for name in (
        "CURRENT_STATE.md",
        "STRATEGY_SEED.md",
        "CALCULATIONS.md",
        "FILING_CHECKLIST.md",
        "AMENDMENT_WINDOW.md",
        "FACT_REGISTER.md",
        "SOURCE_LEDGER.md",
    )
}


def _canonical_path(path: str) -> Optional[str]:
    """The path with the layout's folder and rule-bearing file names spelled exactly, if that is writable."""
    parts = _plain_parts(path)
    if parts is None:
        return None
    fixed = [_CANON_DIRS.get(part.lower(), part) for part in parts[:-1]]
    fixed.append(_CANON_FILES.get(parts[-1].lower(), parts[-1]))
    if len(fixed) > 1 and fixed[0] == "03_TAX_YEARS" and fixed[1].lower().startswith("ty_"):
        fixed[1] = "TY_" + fixed[1][3:]
    return "/".join(fixed) if _writable_parts(fixed) else None


def _casing_problem(problems: "_Problems", path: str) -> bool:
    """Report a path that is a casing variant of a writable layout path; True when reported."""
    canon = _canonical_path(path)
    if canon is None or canon == path:
        return False
    name, canon_name = path.split("/")[-1], canon.split("/")[-1]
    if name != canon_name:
        problems.add(path, 0, "file name must be spelled exactly %s" % canon_name, "write %s instead" % canon)
    else:
        problems.add(path, 0, "folder-name casing differs from the workspace layout", "write %s instead" % canon)
    return True


def sheet_path(year: str) -> str:
    return "03_TAX_YEARS/TY_%s/WORKING/CALCULATIONS.md" % year


def _real_date(text: str) -> bool:
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


class _Unreadable(Exception):
    """A file that exists but cannot be read as UTF-8 text; str() is the reason."""


class _Problems:
    def __init__(self) -> None:
        self.items: Set[Tuple[str, int, str]] = set()
        self.current = "-"

    def add(self, path: str, line: int, what: str, fix: str) -> None:
        self.items.add((path, line, "%s; %s" % (what, fix)))

    def error(self, path: str, exc: RecheckError) -> None:
        match = _ERROR_LINE_RE.fullmatch(str(exc))
        line, text = (int(match.group(1)), match.group(2)) if match else (0, str(exc))
        fix = getattr(exc, "fix", None) or "fix it so the file can be checked"
        self.items.add((path, line, "%s; %s" % (text, fix)))

    def lines(self) -> List[str]:
        return ["%s:%d: %s" % item for item in sorted(self.items)]


class _Workspace:
    def __init__(self, root: Path, files: Dict[str, Optional[str]]) -> None:
        self.root = Path(root)
        self.real_root = self.root.resolve()
        self.files = files
        self._sheets: Dict[str, Tuple[Optional[List[CalcRow]], Optional[str]]] = {}
        self.grounded: Dict[str, Optional[str]] = {}
        self.row_checks: Dict[str, Optional[str]] = {}
        self.row_stack: Set[str] = set()

    def path_problem(self, rel: str) -> Optional[str]:
        if _plain_parts(rel) is None:
            return "is not a plain workspace-relative path"
        try:
            (self.root / rel).resolve().relative_to(self.real_root)
        except (ValueError, OSError, RuntimeError):
            return "resolves outside the workspace"
        return None

    def disk_text(self, rel: str) -> Optional[str]:
        path = self.root / rel
        try:
            if not path.is_file():
                return None
            return path.read_bytes().decode("utf-8")
        except UnicodeDecodeError:
            raise _Unreadable("is not valid UTF-8 text") from None
        except OSError as exc:
            raise _Unreadable("cannot be read (%s)" % type(exc).__name__) from None

    def text(self, rel: str) -> Optional[str]:
        if rel in self.files:
            return self.files[rel]
        return self.disk_text(rel)

    def exists(self, rel: str) -> bool:
        if rel in self.files:
            return self.files[rel] is not None
        try:
            return (self.root / rel).is_file()
        except OSError as exc:
            raise _Unreadable("cannot be read (%s)" % type(exc).__name__) from None

    def sheet(self, year: str) -> Tuple[Optional[List[CalcRow]], Optional[str]]:
        if year not in self._sheets:
            path = sheet_path(year)
            try:
                text = self.text(path)
            except _Unreadable as exc:
                text, error = None, "%s %s" % (path, exc)
            else:
                error = None if text is not None else "%s does not exist" % path
            rows = None
            if text is not None:
                try:
                    rows = parse_calc_sheet(text)
                except RecheckError:
                    error = "%s cannot be read" % path
            self._sheets[year] = (rows, error)
        return self._sheets[year]

    def row(self, ref: str) -> Tuple[Optional[CalcRow], Optional[str]]:
        rows, error = self.sheet(ref[2:6])
        if rows is None:
            return None, error
        for row in rows:
            if row.id == ref:
                return row, None
        return None, "%s is not in %s" % (ref, sheet_path(ref[2:6]))

    def _relative(self, path: str) -> str:
        return os.path.relpath(path, str(self.root)).replace(os.sep, "/")

    def all_writable(self, problems: "_Problems") -> List[str]:
        """Every agent-writable file (and casing variant of one), as overlaid; unreadable folders are problems."""

        def unreadable(exc: OSError) -> None:
            where = self._relative(exc.filename) if exc.filename else "-"
            problems.add(where, 0, "folder cannot be read (%s)" % type(exc).__name__, "ask the user")

        def wanted(rel: str) -> bool:
            return is_agent_writable(rel) or _canonical_path(rel) is not None

        found = set()
        for dirpath, dirnames, filenames in os.walk(str(self.root), onerror=unreadable):
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if name.startswith("."):
                    continue
                rel = self._relative(os.path.join(dirpath, name))
                if wanted(rel):
                    found.add(rel)
        for rel, text in self.files.items():
            if text is None:
                found.discard(rel)
            elif wanted(rel):
                found.add(rel)
        return sorted(found)


def _value_key(value: Value) -> _Key:
    return ("d", value.date) if value.date is not None else ("a", value.amount)


def _string_key(text: object) -> Optional[_Key]:
    if not isinstance(text, str):
        return None
    if _ISO_RE.fullmatch(text):
        try:
            date.fromisoformat(text)
        except ValueError:
            return None
        return ("d", text)
    try:
        return ("a", taxcalc_math.parse_amount(text))
    except taxcalc_math.CalcError:
        return None


def _matches(key: _Key, text: object) -> bool:
    return _string_key(text) == key


def _show(text: object) -> str:
    return text if isinstance(text, str) and text else '""'


def _same_result(want: object, got: object) -> bool:
    want_key, got_key = _string_key(want), _string_key(got)
    if want_key is not None and want_key[0] == "a" and got_key is not None:
        return want_key == got_key
    return want == got


_Number = Tuple[Decimal, Optional[str], bool]  # magnitude, sign ("-", "(" or None), looks like a bare year


def _at(text: str, index: int) -> str:
    return text[index] if 0 <= index < len(text) else ""


def _blank(text: str, start: int, end: int) -> str:
    return text[:start] + " " * (end - start) + text[end:]


def _text_numbers(text: str) -> List[_Number]:
    """Every number a text source shows, with its sign. Box and line labels ("Box 4") are names, not
    amounts; a number glued to a word or after a hyphen inside one ("W-2", "2024-03-01") is not one."""
    text = _BOX_LINE_RE.sub(lambda m: " " * len(m.group(0)), text)
    numbers: List[_Number] = []
    for match in _SOURCE_RUN_RE.finditer(text):
        body, start, end = match.group(), match.start(), match.end()
        after = _at(text, end)
        if (after.isalnum() or after == "_") or not _SOURCE_NUMBER_RE.fullmatch(body):
            continue
        token = _amount_token(text, start, end)
        if token.sign == "word":
            continue  # a hyphen inside a word or date: "W-2", "2024-03-01"
        year = not token.dollar and token.sign is None and len(body) == 4 and body.isdigit() and 1900 <= int(body) <= 2099
        numbers.append((Decimal(body.replace(",", "")), token.sign, year))
    return numbers


@dataclass(frozen=True)
class _Token:
    """An amount read as one token: the digits with every space, sign marker and currency marker around
    them. sign is None (positive), "-" or "(" (negative), "?" (unreadable: supports neither sign) or "word"
    (a hyphen inside a word, not a number at all). foreign: a currency other than US dollars is marked.
    outside: the character right outside the token that isn't on the allowlist, or "" when both are."""

    start: int
    end: int
    sign: Optional[str]
    dollar: bool
    foreign: bool
    outside: str = ""


_MINUS = ("-", "\u2212")
_PLUS = ("+",)
# The sign markers a token takes in: ASCII minus and U+2212 (the one non-ASCII character a dollar amount may
# hold), plus, and opening brackets before the digits and closing ones after. Only minus, a leading plus and
# ASCII parentheses are read; "<" ">" and "[" "]" make the sign unreadable.
_LEFT_MARKS = _MINUS + _PLUS + ("(", "<", "[")
_RIGHT_MARKS = _MINUS + _PLUS + (")", ">", "]")
_READ_SIGNS = _MINUS + _PLUS + ("(", ")", "<", ">")
_VALUE_END = ("", "\n", "\r", ";", "|", "[")
_TOKEN_SPACE = (" ", "\t")
# What may stand right outside an amount's token (ASCII spaces and tabs skipped): the start or end of the
# line or cell, an ASCII letter or digit, or one of these. Anything else, any non-ASCII character included
# (every Unicode space, dash, bracket and symbol), means the amount supports nothing.
_NEIGHBOURS = frozenset(":|,;.!?\"'`*_()[]=%")


def _sign_like(ch: str, side: str) -> bool:
    """Whether ch is a sign marker that belongs to an amount's token on that side of the digits."""
    return bool(ch) and ch in (_LEFT_MARKS if side == "left" else _RIGHT_MARKS)


def _allowed_neighbour(ch: str) -> bool:
    return ch in ("", "\n", "\r") or ch in _NEIGHBOURS or (ch.isascii() and ch.isalnum())


def _amount_token(text: str, start: int, end: int) -> _Token:
    """Read the digits text[start:end] as one token: the maximal run on each side of spaces, sign markers
    and currency markers, in any order. Any non-USD currency marker anywhere in the run makes the amount
    support no dollar figure ("?"); otherwise the sign rules apply, and an unreadable sign gives "?"."""
    left: List[Tuple[int, str]] = []  # (position, item), nearest the digits first
    i = start
    while True:
        ch = _at(text, i - 1)
        if ch and ch in _TOKEN_SPACE:
            i -= 1
            left.append((i, " "))
            continue
        if _sign_like(ch, "left"):
            i -= 1
            left.append((i, ch))
            continue
        begin, kind = _marker_back(text, i)
        if kind is None:
            break
        i = begin
        left.append((i, kind))
        if kind == "foreign":
            break
    right: List[Tuple[int, str]] = []  # (position, item), nearest the digits first
    j = end
    while True:
        ch = _at(text, j)
        if ch and ch in _TOKEN_SPACE:
            right.append((j, " "))
            j += 1
            continue
        if _sign_like(ch, "right"):
            right.append((j, ch))
            j += 1
            continue
        stop, kind = _marker_forward(text, j)
        if kind is None:
            break
        right.append((j, kind))
        j = stop
        if kind == "foreign":
            break
    items = [item for _, item in left + right]
    dollar, foreign = "usd" in items, "foreign" in items
    if foreign:
        # Classified only now, after the whole token is read: "EUR +1,500.00", "€-1,500.00", "1,500.00- EUR".
        return _Token(i, j, "?", dollar, True)
    # The allowlist: what stands right outside the token decides whether it can be read at all. "1 500" with a
    # narrow no-break space is two fragments, each next to a non-ASCII space, so neither supports anything.
    outside = next((ch for ch in (_at(text, i - 1), _at(text, j)) if not _allowed_neighbour(ch)), "")
    if outside:
        return _Token(i, j, "?", dollar, False, outside)
    sign = _left_sign(text, start, i, left, right)
    if sign == "word":
        return _Token(i, j, "word", dollar, False)
    if any(item not in _READ_SIGNS and item not in (" ", "usd") for item in items):
        return _Token(i, j, "?", dollar, False)  # "[1,500]": a bracket that isn't a parenthesis
    trailing = _right_sign(text, end, j, right)
    if sign == "?" or trailing == "?" or (sign and trailing):
        sign = "?"  # "-1,500.00-": two signs; "1,500.00 CR": a sign that can't be read
    else:
        sign = (sign or trailing) if sign != "+" else None  # "+1,500.00" is positive
    if _unknown_code_signed(text, i, j):
        sign = "?"  # "-XYZ 1,500": a sign across a code the checker doesn't know
    return _Token(i, j, sign, dollar, False)


def _left_sign(text: str, start: int, run_start: int, left: List[Tuple[int, str]], right: List[Tuple[int, str]]) -> Optional[str]:
    """The sign the run before the digits gives, matched with a closing parenthesis after them."""
    signs = [(pos, item) for pos, item in left if item in _MINUS + _PLUS + ("(", "<")]
    closers = [item for _, item in right if item in (")", ">")]
    if len(signs) > 1 or len(closers) > 1:
        return "?"  # "-(1,500)", "--1,500", "(1,500))"
    first = next((item for _, item in right if item not in (" ", "usd")), None)
    if not signs:
        if closers or _open_parentheses(text, start):
            return "?"  # "(about 1,500.00)": other text inside the parentheses
        return None
    pos, mark = signs[0]
    if mark == "(":
        return "(" if first == ")" else "?"  # "(1,500.00 net)" holds more than the amount
    if mark == "<" or closers:
        return "?"  # "<1,500.00>" is a negative in some exports; "-1,500)" is unbalanced
    if mark in _PLUS:
        return "+"  # "+1,500.00", "USD +1,500.00": positive
    before = _at(text, pos - 1)
    if pos == start - 1 and run_start == pos and (before.isalnum() or before == "_"):
        return "word"
    if _at(text, pos + 1) in _HORIZONTAL_SPACE:
        # "Net loss: - 1,500.00" is negative; "5,000 - 1,500" or a "- 1,500" bullet could be either.
        previous = _at(text, _skip_space_back(text, pos) - 1)
        return "?" if previous in ("", "\n") or previous.isalnum() or previous in ")%" else "-"
    return "?" if (before.isalnum() or before == "_") else "-"  # "-1,500", "-USD 1,500", "$-1,500"


def _right_sign(text: str, end: int, run_end: int, right: List[Tuple[int, str]]) -> Optional[str]:
    """The sign written after the digits: "-" for a minus that ends the value ("1,500.00-", "1,500.00 USD-",
    "1,500.00- USD" before the end of the line, cell or clause); "?" for a plus, CR/DR, or a minus glued to
    more text; None when there is none. A minus glued between two numbers is a range ("1,000-1,500")."""
    marks = [(index, pos, item) for index, (pos, item) in enumerate(right) if item in _MINUS + _PLUS]
    if len(marks) > 1:
        return "?"
    if marks:
        index, pos, mark = marks[0]
        rest = [item for _, item in right[index + 1 :]]
        if mark in _MINUS and pos == end and not rest and _at(text, run_end).isdigit():
            return None  # a range: "1,000-1,500"
        if all(item in (" ", "usd") for item in rest) and _at(text, run_end) in _VALUE_END:
            return "?" if mark in _PLUS else "-"  # a trailing plus is not read
        if _at(text, pos - 1) not in _HORIZONTAL_SPACE:
            return "?"  # "1,500.00-net", "1,500 USD-net"
        return None  # "5,000 - 1,500": a dash between two numbers
    if _CREDIT_DEBIT_RE.match(text, run_end):
        return "?"
    return None


# Currency codes the checker recognizes. Only US-dollar markers ($, US$, USD, USD$) carry a sign onto an
# amount; any other currency symbol (Unicode category Sc), a listed ISO 4217 code or letters glued to a $
# (C$, A$, HK$) makes the amount one that never supports a dollar figure. Other capital words ("BOX",
# "FMV", "TY") are not codes.
_USD_CODES = frozenset({"USD", "US$", "USD$"})
_FOREIGN_CODES = frozenset(
    "EUR GBP JPY CNY CAD AUD NZD CHF HKD SGD INR MXN BRL KRW SEK NOK DKK ZAR ILS PLN TWD".split()
)
_Marker = Literal["usd", "foreign"]


def _marker_back(text: str, index: int) -> Tuple[int, Optional[_Marker]]:
    """The currency marker ending at index: where it begins and whether it is a US-dollar one, or None."""
    ch = _at(text, index - 1)
    if not ch:
        return index, None
    begin = index - 1
    while begin > 0 and text[begin - 1].isascii() and text[begin - 1].isalpha() and index - begin <= 4:
        begin -= 1  # the letters of a code: "EUR", "US$", "C$"
    word = text[begin:index]
    if begin > 0 and text[begin - 1].isalpha():
        word = ""  # part of a longer word: "AUDIT", "FUSD"
    if ch == "$":
        if begin == index - 1:
            return begin, "usd"
        return begin, ("usd" if word in _USD_CODES else "foreign")
    if _is_currency_symbol(ch):
        return index - 1, "foreign"
    if word in _USD_CODES:
        return begin, "usd"
    if word in _FOREIGN_CODES:
        return begin, "foreign"
    return index, None


def _marker_forward(text: str, index: int) -> Tuple[int, Optional[_Marker]]:
    """The currency marker starting at index: where it ends and whether it is a US-dollar one, or None."""
    ch = _at(text, index)
    if not ch:
        return index, None
    if ch == "$":
        return index + 1, "usd"
    if _is_currency_symbol(ch):
        return index + 1, "foreign"
    end = index
    while end < len(text) and text[end].isascii() and text[end].isalpha():
        end += 1
    word = text[index:end]
    if _at(text, end) == "$" and word:
        return end + 1, ("usd" if word + "$" in _USD_CODES else "foreign")
    if word in _USD_CODES:
        return end, "usd"
    if word in _FOREIGN_CODES:
        return end, "foreign"
    return index, None


def _is_currency_symbol(ch: str) -> bool:
    return ch != "$" and unicodedata.category(ch) == "Sc"


_UNKNOWN_CODE_RE = re.compile(r"[A-Z]{2,4}\$?")


def _unknown_code_signed(text: str, k: int, close: int) -> bool:
    """Whether an unrecognized capital code stands between a sign and the number: "-XYZ 1,500",
    "1,500 XYZ-". A hyphen glued to a word on its left ("1040-SR 1,500") is not a sign."""
    begin = k
    while begin > 0 and text[begin - 1].isascii() and (text[begin - 1].isalpha() or text[begin - 1] == "$"):
        begin -= 1
    if begin != k and _UNKNOWN_CODE_RE.fullmatch(text, begin, k):
        lead, left = _at(text, begin - 1), _at(text, begin - 2)
        if _sign_like(lead, "left") and not (lead in _MINUS and (left.isalnum() or left == "_")):
            return True
    end = close
    while end < len(text) and text[end].isascii() and (text[end].isalpha() or text[end] == "$"):
        end += 1
    if end != close and _UNKNOWN_CODE_RE.fullmatch(text, close, end):
        return _sign_like(_at(text, end), "right")
    return False


def _open_parentheses(text: str, index: int) -> bool:
    """Whether index sits inside a parenthesis opened earlier on its line."""
    line = text[text.rfind("\n", 0, index) + 1 : index]
    return line.count("(") > line.count(")")


_HORIZONTAL_SPACE = (" ", "\t", "\u00a0", "\u2007", "\u202f")


def _skip_space_back(text: str, index: int) -> int:
    while index > 0 and text[index - 1] in _HORIZONTAL_SPACE:
        index -= 1
    return index


_CREDIT_DEBIT_RE = re.compile(r"(?:CR|DR)(?![^\W_])", re.IGNORECASE)


def _csv_number(cell: str) -> Optional[_Number]:
    """The number a whole CSV cell holds ("1,500", "$1,500", "(1,500)", "-1500", "1,500.00-"), read as one
    token like a text source's, or None when the cell holds other text too."""
    text = cell.strip(" \t")  # ASCII only: a no-break space at the cell's edge is not a cell boundary
    runs = list(_SOURCE_RUN_RE.finditer(text))
    if len(runs) != 1 or not _SOURCE_NUMBER_RE.fullmatch(runs[0].group()):
        return None
    token = _amount_token(text, runs[0].start(), runs[0].end())
    if token.start != 0 or token.end != len(text) or token.sign == "word":
        return None
    return Decimal(runs[0].group().replace(",", "")), token.sign, False


def _amount_shown(numbers: List[_Number], amount: Decimal, sign_free: bool, currency: bool) -> bool:
    for magnitude, sign, year in numbers:
        if year and currency:
            continue  # a bare year such as a title's "2025" never supports a $ amount
        if sign == "?":
            continue  # a sign that could be read either way supports neither reading
        if (-magnitude if sign else magnitude) == amount:
            return True
        if sign_free and sign and magnitude == amount:
            return True
    return False


def _date_shown(text: str, iso: str) -> bool:
    if not _real_date(iso):
        return False
    if re.search(r"(?<![0-9])%s(?![0-9])" % re.escape(iso), text):
        return True
    day = date.fromisoformat(iso)
    month = _MONTHS[day.month - 1]
    pattern = r"(?<![^\W_])(?:%s|%s)\.?\s+0?%d,?\s+%d(?![0-9])" % (month, month[:3], day.day, day.year)
    return re.search(pattern, text, re.IGNORECASE) is not None


_CSV_NOTE = "; only comma-separated CSV with one header row is read"
# A CSV column holding years: "year", "tax year", "TY", "yr".
_CSV_YEAR_HEADER_RE = re.compile(r"^(?:(?:tax|fiscal|calendar)[ _]?)?(?:years?|yr)$|^ty$")


# Numbers that are never values: footnote markers, percentages and section numbers (dates too, below).
_FOOTNOTE_RE = re.compile(r"\[[0-9]{1,3}\]|(?<![\w.,])\*[0-9]{1,2}(?![0-9.,])|[\u00b9\u00b2\u00b3\u2070-\u2079]+")
_PERCENT_RE = re.compile(r"[-\u2212(]?[0-9][0-9,]*(?:\.[0-9]+)?[ \t]*(?:%|(?:percent|pct)(?![^\W_]))", re.IGNORECASE)
# Numeric dates: 03/14/2025, 3/14/25, 2025/03/14 (and the same with dots or dashes between short parts).
_NUMERIC_DATE_RE = re.compile(
    r"(?<![0-9])(?:[0-9]{1,2}[/.-][0-9]{1,2}[/.-](?:[0-9]{4}|[0-9]{2})|[0-9]{4}[/.][0-9]{1,2}[/.][0-9]{1,2})(?![0-9])"
)
_SECTION_NUMBER_RE = re.compile(r"§+[ \t]*[\w.()-]+|(?<![\w])(?:sec(?:tion)?s?|regs?|pub)\.?[ \t]+[0-9][\w.()-]*", re.IGNORECASE)


def _not_values_blanked(text: str) -> str:
    """Text with footnote markers, dates, percentages and section numbers blanked: none of them is a value."""
    for pattern in (_FOOTNOTE_RE, _LOCATOR_DATE_RE, _NUMERIC_DATE_RE, _PROSE_DATE_RE, _PERCENT_RE, _SECTION_NUMBER_RE):
        text = pattern.sub(lambda m: " " * len(m.group(0)), text)
    return text


def _csv_rows(text: str) -> List[List[str]]:
    """The records of a CSV source, header first. A record with more cells than the header, a header that
    is all numbers (unless all years) and a file the parser rejects are problems, never matches."""
    try:
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline=""), strict=True))
    except csv.Error as exc:
        raise _Unreadable("cannot be read as CSV (%s)%s" % (exc, _CSV_NOTE)) from None
    header = rows[0] if rows else []
    filled = [cell.strip() for cell in header if cell.strip()]
    if filled and all(_csv_number(cell) is not None for cell in filled) and not all(_YEAR_RE.fullmatch(cell) for cell in filled):
        raise _Unreadable("has no header row (its first record is all numbers); a CSV needs a header row" + _CSV_NOTE)
    for number, row in enumerate(rows[1:], 2):
        if len(row) > len(header):
            raise _Unreadable("has a CSV row with more cells than the header (record %d)%s" % (number, _CSV_NOTE))
    return rows


def _found_in(ref: str, text: str, key: _Key, sign_free: bool, currency: bool) -> bool:
    """Whether the cited file shows the value as one whole value with the same sign, anywhere in it.

    The locator (box, line, form, page, words) is a pointer for the user, not used here: the user confirms
    the field when ticking the READY list. A CSV value must be one whole data cell (header cells never
    count). Footnote markers, dates, percentages and section numbers are never values, and a bare year
    never supports an amount written with a currency mark. sign_free lets a positive amount match a figure
    printed negative; only calculation inputs that can never be negative pass it. Raises _Unreadable for a
    bad CSV."""
    if ref.lower().endswith(".csv"):
        rows = _csv_rows(text)
        if key[0] == "d":
            # A date matches only a data cell that is wholly that date.
            cells = [cell.strip() for row in rows[1:] for cell in row]
            whole = [c for c in cells if _ISO_RE.fullmatch(c) or _PROSE_DATE_RE.fullmatch(c)]
            return any(_date_shown(c, str(key[1])) for c in whole)
        header = [_header_key(cell) for cell in rows[0]] if rows else []
        numbers = []
        for row in rows[1:]:
            for index, cell in enumerate(row):
                name = header[index] if index < len(header) else ""
                if _CSV_YEAR_HEADER_RE.search(name):
                    continue  # a tax year, not an amount
                if "date" in name.split() and _YEAR_RE.fullmatch(cell.strip()):
                    continue  # a year in a date column
                number = _csv_number(cell)
                if number is not None:
                    numbers.append(number)
        return _amount_shown(numbers, key[1], sign_free, False)
    text = text.lstrip("\ufeff")
    if key[0] == "a":
        return _amount_shown(_text_numbers(_not_values_blanked(text)), key[1], sign_free, currency)
    return _date_shown(text, str(key[1]))


_CITE_FIX = (
    "tag it with the calculation row that produced it, e.g. [C-YYYY-NN:output], "
    "or cite the source document, a 02_RESEARCH/ note or %s" % FACT_REGISTER
)


def _is_research(ref: str) -> bool:
    return ref == SOURCE_LEDGER or ref.startswith("02_RESEARCH/")


def _agent_written(ref: str) -> bool:
    """An agent-written file that is not research or the fact register (casing variants included)."""
    if ref == FACT_REGISTER or _is_research(ref):
        return False
    return is_agent_writable(ref) or _canonical_path(ref) is not None


def _citation_problem(ws: _Workspace, path: str, ref: str) -> Optional[str]:
    """Why [S: ref] may not support a value written in path, or None.

    A citation points at source evidence (a file the agent cannot write), research, or the fact
    register. Any other agent-written file, and the citing file itself, are refused, so a number
    cannot be laundered through a file the agent wrote, nor through a cycle."""
    try:
        real = (ws.root / ref).resolve().relative_to(ws.real_root).as_posix()
    except (ValueError, OSError, RuntimeError):
        return "which cannot be resolved inside the workspace"
    for name in {ref, real}:
        if name == path:
            return "the file it is written in"
        if _is_tooling(name):
            return "which is the agent's configuration or tooling, not evidence"
        if _agent_written(name):
            return "a file the agent writes"
    return None


# The agent's own configuration and tooling: never evidence for a number.
_TOOLING_NAMES = {"opencode.json", "opencode.jsonc", "agents.md", "claude.md", "skill.md"}


def _is_tooling(ref: str) -> bool:
    parts = ref.split("/")
    return any(part.startswith(".") for part in parts) or parts[-1].lower() in _TOOLING_NAMES


def _is_text_source(ref: str) -> bool:
    """A cited file whose contents are searched for the value; any other file is checked for existence only."""
    return ref.lower().endswith(_TEXT_SUFFIXES)


def _check_citation(
    ws: _Workspace,
    problems: _Problems,
    path: str,
    line: int,
    label: str,
    key: _Key,
    ref: str,
    sign_free: bool = False,
    currency: bool = False,
) -> None:
    if ref.startswith("http://") or ref.startswith("https://"):
        if path != SOURCE_LEDGER and not path.startswith("02_RESEARCH/"):
            problems.add(
                path,
                line,
                "%s cites a URL" % label,
                "URL citations belong only in %s and 02_RESEARCH/; cite the workspace file that records the source"
                % SOURCE_LEDGER,
            )
        return
    bad = ws.path_problem(ref)
    if bad:
        problems.add(path, line, "%s cites %s, which %s" % (label, ref, bad), "cite a file inside the workspace by its relative path")
        return
    reason = _citation_problem(ws, path, ref)
    if reason:
        problems.add(path, line, "%s cites %s, %s" % (label, ref, reason), _CITE_FIX)
        return
    try:
        if not ws.exists(ref):
            problems.add(path, line, "%s cites %s, which does not exist" % (label, ref), "cite an existing file")
            return
        if not _is_text_source(ref):
            return  # existence only; the readiness list marks it for the user to verify
        text = ws.text(ref) or ""
        found = _found_in(ref, text, key, sign_free, currency)
    except _Unreadable as exc:
        problems.add(path, line, "%s cites %s, which %s" % (label, ref, exc), "cite a readable text file, or ask the user")
        return
    if not found:
        note = _CSV_NOTE if ref.lower().endswith(".csv") else ""
        problems.add(path, line, "%s not found in %s" % (label, ref), "cite the file that shows it, or correct the value" + note)


def _resolve_tag(ws: _Workspace, trace: Trace) -> Tuple[Optional[CalcRow], Optional[str], Optional[str]]:
    """(row, output name, problem) for a calculation trace."""
    row, error = ws.row(trace.ref)
    if row is None:
        return None, None, "%s cannot be resolved: %s; record the calculation in that sheet first" % (trace.ref, error)
    if row.status != "current":
        return None, None, "%s is %s; tag the current row instead" % (trace.ref, row.status)
    output = trace.output
    if output is None:
        if len(row.result) != 1:
            return None, None, "%s has several outputs; name one, e.g. [%s:%s]" % (
                trace.ref,
                trace.ref,
                sorted(row.result)[0] if row.result else "output",
            )
        output = next(iter(row.result))
    if output not in row.result:
        return None, None, "%s has no output '%s'; use one of: %s" % (trace.ref, output, ", ".join(sorted(row.result)))
    return row, output, None


def _check_value(ws: _Workspace, problems: _Problems, path: str, value: Value, predates: bool = False) -> None:
    trace = value.trace
    if trace is None:
        if value.amount is not None and predates:
            problems.add(
                path,
                value.line,
                "%s has no calculation tag or source citation; it was already in this file before this edit "
                "(written before every amount needed a trace)" % value.raw,
                "tag or cite it in this same write, or, if it is only history, move it into a dated note line "
                "that cites its source",
            )
        elif value.amount is not None:
            problems.add(
                path,
                value.line,
                "%s has no calculation tag or source citation" % value.raw,
                "compute it with the calculator and tag it, or cite its source",
            )
        return
    if value.date is not None and not _real_date(value.date):
        problems.add(path, value.line, "%s is not a real date" % value.raw, "write a real calendar date")
        return
    key = _value_key(value)
    if trace.kind == "user":
        if path != FACT_REGISTER:
            problems.add(
                path,
                value.line,
                "%s has a user-stated tag outside %s" % (value.raw, FACT_REGISTER),
                "record the fact there and cite it with [S: %s]" % FACT_REGISTER,
            )
    elif trace.kind == "source":
        _check_citation(ws, problems, path, value.line, value.raw, key, trace.ref, currency=value.currency)
    else:
        row, output, error = _resolve_tag(ws, trace)
        if error:
            problems.add(path, value.line, "%s tagged %s" % (value.raw, trace.ref), error)
        elif not row.result[output]:
            problems.add(
                path,
                value.line,
                "%s tagged %s:%s, which is empty" % (value.raw, trace.ref, output),
                "the calculation needs review; write 'needs review' instead of a value",
            )
        elif not _matches(key, row.result[output]):
            shown = row.result[output]
            problems.add(
                path, value.line, "%s tagged %s:%s, which is %s" % (value.raw, trace.ref, output, shown), "write %s" % shown
            )
        else:
            broken = _row_problem(ws, trace.ref)
            if broken:
                problems.add(path, value.line, "%s tagged %s, which does not recheck: %s" % (value.raw, trace.ref, broken), _ROW_FIX % trace.ref)


def _input_keys(function: str, inputs: dict) -> List[str]:
    keys = []
    for pattern in taxcalc_math.INPUT_SOURCE_KEYS.get(function, []):
        if "[*]" not in pattern:
            # "" is an absent optional input, such as no extended_due_date: nothing to cite
            if pattern in inputs and inputs[pattern] != "":
                keys.append(pattern)
            continue
        base, _, rest = pattern.partition("[*]")
        items = inputs.get(base)
        if isinstance(items, list):
            keys.extend("%s[%d]%s" % (base, i, rest) for i in range(len(items)))
    return keys


def _lookup(inputs: dict, key: str) -> object:
    match = _INPUT_KEY_RE.fullmatch(key)
    value: object = inputs.get(match.group(1)) if match else None
    if match and match.group(2) is not None:
        index = int(match.group(2))
        value = value[index] if isinstance(value, list) and index < len(value) else None
    if match and match.group(3) is not None:
        value = value.get(match.group(3)) if isinstance(value, dict) else None
    return value


# Inputs that can never be negative: a positive amount may cite a figure printed in parentheses.
# Basis additions are left out: a loss printed (2,000) entered as an addition raises basis.
_SIGN_FREE_INPUTS = {
    "capital_loss_carryover": re.compile(r"st_carryover_in|lt_carryover_in|limit"),
    "basis_rollforward": re.compile(r"opening|reductions\[[0-9]+\]\.amount"),
}


def _sign_free(function: str, key: str) -> bool:
    pattern = _SIGN_FREE_INPUTS.get(function)
    return pattern is not None and pattern.fullmatch(key) is not None


def _row_order(row_id: str) -> Tuple[int, int]:
    return int(row_id[2:6]), int(row_id[7:])


_ORDER_FIX = (
    "tag a row above it in the same sheet or a row in an earlier year's sheet; "
    "every calculation must rest on cited sources"
)


def _ungrounded(ws: _Workspace, ref: str, seen: Set[str]) -> Optional[str]:
    """Why the row ref does not rest on cited sources, following calculation tags; None when it does.

    Every tag must point to an earlier row (lower number in the same year, or an earlier year), so
    the walk always ends; seen guards against a sheet that breaks that rule."""
    if ref in seen:
        return "%s traces back to itself" % ref
    if ref not in ws.grounded:
        # A tag is only followed to a strictly earlier row, so the rows reached can be settled from the
        # earliest up without recursion, however long the chain.
        for current in sorted(_earlier_rows(ws, ref, set(ws.grounded)), key=_row_order):
            ws.grounded[current] = _grounding(ws, current)
    return ws.grounded[ref]


def _earlier_rows(ws: _Workspace, ref: str, done: Set[str]) -> Set[str]:
    """ref and every current row it reaches through calculation tags to strictly earlier rows."""
    reached: Set[str] = set()
    pending = [ref]
    while pending:
        current = pending.pop()
        if current in reached or current in done:
            continue
        reached.add(current)
        row, _ = ws.row(current)
        if row is None or row.status != "current" or row.function not in taxcalc_math.FUNCTIONS:
            continue
        for key in _input_keys(row.function, row.inputs):
            trace = row.sources.get(key)
            if trace is not None and trace.kind == "calc" and _row_order(trace.ref) < _row_order(current):
                pending.append(trace.ref)
    return reached


def _grounding(ws: _Workspace, ref: str) -> Optional[str]:
    """Why ref does not rest on cited sources, reading earlier rows' answers from ws.grounded."""
    row, error = ws.row(ref)
    if row is None:
        return error
    if row.status != "current":
        return "%s is %s" % (ref, row.status)
    if row.function not in taxcalc_math.FUNCTIONS:
        return "%s names unknown function '%s'" % (ref, row.function)
    for key in _input_keys(row.function, row.inputs):
        trace = row.sources.get(key)
        if trace is None:
            return "%s input %s has no source" % (ref, key)
        if trace.kind == "user":
            return "%s input %s has a user-stated tag" % (ref, key)
        if trace.kind == "calc":
            if _row_order(trace.ref) >= _row_order(ref):
                return "%s input %s is tagged %s, which is not an earlier row" % (ref, key, trace.ref)
            reason = ws.grounded.get(trace.ref)
            if reason:
                return reason
    return None


def _check_input_source(ws: _Workspace, problems: _Problems, path: str, row: CalcRow, key: str, trace: Trace) -> None:
    label = "%s input %s" % (row.id, key)
    value = _lookup(row.inputs, key)
    typed = _string_key(value)
    if typed is None:
        problems.add(path, row.line, "%s is not an amount or ISO date" % label, "write it as a JSON string amount or date")
        return
    if trace.kind == "user":
        problems.add(
            path,
            row.line,
            "%s has a user-stated tag" % label,
            "cite [S: %s] instead, after recording the fact there" % FACT_REGISTER,
        )
    elif trace.kind == "source":
        sign_free = _sign_free(row.function, key)
        _check_citation(ws, problems, path, row.line, "%s %s" % (label, value), typed, trace.ref, sign_free)
    elif trace.ref == row.id:
        problems.add(path, row.line, "%s is tagged %s, its own row" % (label, trace.ref), _ORDER_FIX)
    elif _row_order(trace.ref) >= _row_order(row.id):
        problems.add(path, row.line, "%s is tagged %s, which is not an earlier row" % (label, trace.ref), _ORDER_FIX)
    else:
        source, output, error = _resolve_tag(ws, trace)
        if error:
            problems.add(path, row.line, "%s is tagged %s" % (label, trace.ref), error)
            return
        root = _ungrounded(ws, trace.ref, {row.id})
        if root:
            problems.add(path, row.line, "%s is tagged %s, which does not rest on cited sources: %s" % (label, trace.ref, root), _ORDER_FIX)
        elif not _matches(typed, source.result[output]):
            shown = _show(source.result[output])
            problems.add(
                path,
                row.line,
                "%s is %s but %s:%s is %s" % (label, value, trace.ref, output, shown),
                "use %s, the value that row computed" % shown,
            )
        else:
            broken = _row_problem(ws, trace.ref)
            if broken:
                problems.add(path, row.line, "%s is tagged %s, which does not recheck: %s" % (label, trace.ref, broken), _ROW_FIX % trace.ref)


_ROW_FIX = (
    "fix %s first: add a corrected row and mark the old one superseded (a row may have been edited outside "
    "the agent, or a file it cites changed)"
)


def _row_problem(ws: _Workspace, ref: str) -> Optional[str]:
    """The first problem found when the current row ref is recomputed from the workspace as it would be,
    following its calculation tags; None when it rechecks (or cannot be resolved, which callers report)."""
    if ref in ws.row_checks:
        return ws.row_checks[ref]
    if ref in ws.row_stack:
        return None  # a cycle; _ungrounded reports it
    # Settle the earlier rows first, earliest up, so each recompute finds its tagged rows already
    # answered and the call depth stays flat however long the chain.
    for current in sorted(_earlier_rows(ws, ref, set(ws.row_checks)), key=_row_order):
        row, _ = ws.row(current)
        if row is None or row.status != "current":
            ws.row_checks[current] = None  # unresolvable tags are reported by the caller
            continue
        ws.row_stack.add(current)
        found = _Problems()
        try:
            _recompute_row(ws, found, sheet_path(current[2:6]), row)
        finally:
            ws.row_stack.discard(current)
        ws.row_checks[current] = sorted(found.items)[0][2] if found.items else None
    return ws.row_checks.get(ref)


def _recompute_row(ws: _Workspace, problems: _Problems, path: str, row: CalcRow) -> None:
    function = taxcalc_math.FUNCTIONS.get(row.function)
    if function is None:
        problems.add(
            path,
            row.line,
            "%s names unknown function '%s'" % (row.id, row.function),
            "use one of: %s" % ", ".join(sorted(taxcalc_math.FUNCTIONS)),
        )
        return
    keys = _input_keys(row.function, row.inputs)
    for key in keys:
        if key not in row.sources:
            problems.add(
                path,
                row.line,
                "%s input %s has no source" % (row.id, key),
                "add '%s: [S: <file>]' or a calculation tag to Sources" % key,
            )
        else:
            _check_input_source(ws, problems, path, row, key, row.sources[key])
    for key in row.sources:
        if key not in keys:
            problems.add(path, row.line, "%s Sources names %s, which is not an input" % (row.id, key), "remove it")
    try:
        computed = function(**row.inputs)
    except taxcalc_math.CalcError as exc:
        problems.add(path, row.line, "%s does not recompute: %s" % (row.id, exc), "fix its Inputs")
        return
    except Exception as exc:  # wrong arguments or types: fail closed
        problems.add(
            path, row.line, "%s Inputs do not fit %s (%s)" % (row.id, row.function, type(exc).__name__),
            "give exactly that function's arguments",
        )
        return
    if set(row.result) != set(computed):
        problems.add(
            path,
            row.line,
            "%s Result must have exactly the keys %s" % (row.id, ", ".join(sorted(computed))),
            "write the calculator's full result",
        )
        return
    for name in sorted(computed):
        if not _same_result(row.result[name], computed[name]):
            shown = _show(computed[name])
            problems.add(
                path,
                row.line,
                "%s Result %s is %s, which recomputes to %s" % (row.id, name, _show(row.result[name]), shown),
                "write %s" % shown,
            )


def _raw_sources(lines: List[str], row: CalcRow) -> str:
    return _cells(lines[row.line - 1])[CALC_COLUMNS.index("Sources")].strip()


def _check_history(problems: _Problems, path: str, text: str, rows: List[CalcRow], disk: str) -> Set[str]:
    """Append-only rules against the on-disk sheet. Returns the IDs that were current on disk."""
    try:
        old_rows = parse_calc_sheet(disk)
    except RecheckError:
        problems.add(path, 0, "cannot verify changes to an unreadable calculation sheet", "ask the user")
        return set()
    new_lines, old_lines = _split_lines(text), _split_lines(disk)
    new_by_id: Dict[str, CalcRow] = {}
    for row in rows:
        new_by_id.setdefault(row.id, row)
    current = set()
    for old in old_rows:
        new = new_by_id.get(old.id)
        if new is None:
            problems.add(path, 0, "%s was deleted" % old.id, "restore it; calculation rows are append-only")
            continue
        if old.status == "current":
            current.add(old.id)
        cells = (
            ("Purpose", old.purpose, new.purpose),
            ("Function", old.function, new.function),
            ("Inputs", old.inputs, new.inputs),
            ("Result", old.result, new.result),
            ("Sources", _raw_sources(old_lines, old), _raw_sources(new_lines, new)),
        )
        for name, before, after in cells:
            if before != after:
                problems.add(
                    path,
                    new.line,
                    "%s changed its %s" % (old.id, name),
                    "restore it; add a new row and mark this one superseded instead",
                )
        if new.status != old.status and not (old.status == "current" and new.status.startswith(_SUPERSEDED)):
            problems.add(
                path,
                new.line,
                "%s Status changed from '%s' to '%s'" % (old.id, old.status, new.status),
                "only 'current' may become 'superseded by <ID>'; restore it",
            )
    known = {row.id for row in old_rows}
    return current | (set(new_by_id) - known)


def _check_sheet(ws: _Workspace, problems: _Problems, path: str, year: str, text: str) -> None:
    try:
        rows = parse_calc_sheet(text)
    except RecheckError as exc:
        problems.error(path, exc)
        return
    by_id: Dict[str, CalcRow] = {}
    for row in rows:
        if row.id in by_id:
            problems.add(path, row.line, "%s appears twice" % row.id, "give each row its own ID")
        else:
            by_id[row.id] = row
        if row.id[2:6] != year:
            problems.add(path, row.line, "%s is in the TY_%s sheet" % (row.id, year), "use a C-%s-NN ID" % year)
    try:
        disk = ws.disk_text(path)
    except _Unreadable:
        problems.add(path, 0, "cannot verify changes to an unreadable calculation sheet", "ask the user")
        return
    if disk is not None:
        moving = _check_history(problems, path, text, rows, disk)
    else:
        moving = set(by_id)
    for row in rows:
        if row.status == "current":
            _recompute_row(ws, problems, path, row)
            continue
        target = row.status[len(_SUPERSEDED) :]
        if target == row.id:
            problems.add(path, row.line, "%s is superseded by itself" % row.id, "name the row that replaces it")
        elif target not in by_id:
            problems.add(
                path, row.line, "%s is superseded by %s, which is not in this sheet" % (row.id, target), "add the new row first"
            )
        elif row.id in moving and by_id[target].status != "current":
            problems.add(
                path,
                row.line,
                "%s is superseded by %s, which is not current" % (row.id, target),
                "name the current row that replaces it",
            )


def _ledger_tables(lines: List[str]):
    """(header keys, rows) for each table with both an Opening and a Closing column."""
    index = 0
    while index < len(lines):
        if _is_row(lines[index]) and index + 1 < len(lines) and _is_separator(lines[index + 1]):
            header = [_header_key(cell) for cell in _cells(lines[index])]
            index += 2
            rows = []
            while index < len(lines) and _is_row(lines[index]):
                rows.append((index + 1, _cells(lines[index])))
                index += 1
            if "opening" in header and "closing" in header:
                yield header, rows
            continue
        index += 1


def _amount_tables(lines: List[str]):
    for header, rows in _ledger_tables(lines):
        yield header.index("opening"), header.index("closing"), rows


# Carryforward-ledger columns and the capital_loss_carryover output each must be tagged with.
_LEDGER_OUTPUTS = (("closing", "Closing", "total_carryover_out"), ("deduction used", "Deduction used", "worksheet_line4"))


_YEAR_CELL_RE = re.compile(r"(?<![0-9])([0-9]{4})(?![0-9])")


def _ledger_year(cells: List[str], header: List[str]) -> Optional[str]:
    """The one four-digit year in the row's Year cell, or None."""
    if "year" not in header:
        return None
    index = header.index("year")
    if index >= len(cells):
        return None
    years = set(_YEAR_CELL_RE.findall(cells[index]))
    return years.pop() if len(years) == 1 else None


def _check_ledger_tags(ws: _Workspace, problems: _Problems, path: str, text: str) -> None:
    for header, rows in _ledger_tables(_split_lines(text)):
        for key, column, output in _LEDGER_OUTPUTS:
            if key not in header:
                continue
            index = header.index(key)
            for number, cells in rows:
                try:
                    value = _scan_amount_cell(cells[index], number)
                except (RecheckError, IndexError):
                    continue  # already reported by the scan
                if value is None or value.trace is None:
                    continue  # no amount, or an untraced one the scan already reported
                trace = value.trace
                fix = "tag it with %s from the year's current capital_loss_carryover row" % output
                if trace.kind != "calc" or trace.output != output:
                    problems.add(
                        path,
                        number,
                        "%s %s must carry a [C-YYYY-NN:%s] tag to a current capital_loss_carryover row" % (column, value.raw, output),
                        fix,
                    )
                    continue
                year = _ledger_year(cells, header)
                if year is None:
                    problems.add(
                        path,
                        number,
                        "%s %s is in a row without one tax year in its Year cell" % (column, value.raw),
                        "give the table a Year column and write the row's tax year there",
                    )
                    continue
                if trace.ref[2:6] != year:
                    problems.add(
                        path,
                        number,
                        "%s %s for %s is tagged %s, a row of another year" % (column, value.raw, year, trace.ref),
                        "tag it with %s from a current capital_loss_carryover row in the TY_%s sheet" % (output, year),
                    )
                    continue
                row, _ = ws.row(trace.ref)
                if row is not None and row.status == "current" and row.function != "capital_loss_carryover":
                    problems.add(
                        path, number, "%s %s is tagged %s, which is not a capital_loss_carryover row" % (column, value.raw, trace.ref), fix
                    )


_LEDGER_WORD_RE = re.compile(r"open|clos|basis|carry|deduct")
_RECORD_TABLE_FIX = "unrecognised ledger table; use the ledger format in tax-prior-year-review"
# CARRYFORWARD_LEDGER.md: every table with a number in it must have exactly this header
# ("Opening balance"/"Closing balance" and the other _HEADER_ALIASES read the same).
_LEDGER_HEADER = "| Year | Opening | Current-year result | Deduction used | Closing |"
_LEDGER_HEADER_KEYS = tuple(_header_key(cell) for cell in _cells(_LEDGER_HEADER))
_DIGIT_RE = re.compile(r"[0-9]")


def _check_record_tables(problems: _Problems, path: str, text: str) -> None:
    """In 04_LONG_TERM_RECORDS/, a table the amount checks would not read is blocked, never read as prose."""
    lines = _split_lines(text)
    index = 0
    while index < len(lines):
        if not _is_row(lines[index]):
            index += 1
            continue
        start = index
        while index < len(lines) and _is_row(lines[index]):
            index += 1
        if start + 1 >= index or not _is_separator(lines[start + 1]):
            problems.add(path, start + 1, "table has no separator row under its header", _RECORD_TABLE_FIX)
            continue
        if (
            path == CARRYFORWARD_LEDGER
            and tuple(_header_key(cell) for cell in _cells(lines[start])) != _LEDGER_HEADER_KEYS
            and any(_DIGIT_RE.search(line) for line in lines[start:index])
        ):
            problems.add(
                path,
                start + 1,
                "table header is not the ledger header '%s'" % _LEDGER_HEADER,
                "use exactly that header; " + _RECORD_TABLE_FIX,
            )
            continue
        for cell in _cells(lines[start]):
            key = _header_key(cell)
            if key not in _AMOUNT_KEYS and _LEDGER_WORD_RE.search(key):
                problems.add(path, start + 1, "column '%s' is not a ledger column" % cell.strip(), _RECORD_TABLE_FIX)
        for offset in range(start + 2, index):
            if _is_separator(lines[offset]):
                problems.add(path, offset + 1, "second separator row inside a table", _RECORD_TABLE_FIX)


def _check_chain(problems: _Problems, path: str, text: str) -> None:
    for opening, closing, rows in _amount_tables(_split_lines(text)):
        previous: Optional[Value] = None
        for number, cells in rows:
            try:
                here = _scan_amount_cell(cells[opening], number)
                close = _scan_amount_cell(cells[closing], number)
            except (RecheckError, IndexError):
                return
            if here is not None and previous is not None and here.amount != previous.amount:
                problems.add(
                    path,
                    number,
                    "Opening %s does not equal the previous row's Closing %s" % (here.raw, previous.raw),
                    "write %s" % previous.raw,
                )
            previous = close


def _line_dates(line: str, number: int) -> Optional[List[Tuple[str, Optional[Trace]]]]:
    """Every date on a line, ISO or written out ("April 18, 2028"), as (ISO date, trace); None if unscannable."""
    try:
        masked, spans = _mask_traces(line, number)
    except RecheckError:
        return None
    dates: List[Tuple[str, Optional[Trace]]] = []
    for match in _DATE_RE.finditer(masked):
        dates.append((match.group(), _trace_after(masked, match.end(), spans)))
    for match in _PROSE_DATE_RE.finditer(masked):
        prefix = match.group(1)[:3].lower()
        month = next(i for i, name in enumerate(_MONTHS) if name[:3].lower() == prefix) + 1
        try:
            dates.append((date(int(match.group(3)), month, int(match.group(2))).isoformat(), None))
        except ValueError:
            dates.append((match.group(), None))
    return dates


def _check_deadlines(ws: _Workspace, problems: _Problems, path: str, text: str) -> None:
    fix = "compute it with refund_deadline and write the date with its tag, e.g. [C-YYYY-NN:%s]"
    lines = _split_lines(text)
    computed: Set[str] = set()
    labelled: Set[int] = set()
    for index, line in enumerate(lines):
        match = _DEADLINE_LABEL_RE.search(line)
        if match is None:
            continue
        number, label = index + 1, match.group(0)
        field = "unadjusted_deadline" if match.group(1).lower() == "unadjusted" else "final_deadline"
        dates = _line_dates(line, number)
        tags = list(_CALC_TRACE_RE.finditer(line))
        field_match = _DEADLINE_FIELD_RE.match(line, match.end())
        if dates is None:
            labelled.add(index)
            continue  # the scan reports the bad trace
        if field_match is None and not dates and not tags:
            continue  # the label named in prose, with no value
        labelled.add(index)
        rest = line[field_match.end() :] if field_match else line[match.end() :]
        if not rest.strip(" \t*_`|"):
            problems.add(path, number, "%s has no value" % label, fix % field)
            continue
        if not tags:
            problems.add(path, number, "%s has no calculation tag to a refund_deadline row" % label, fix % field)
            continue
        trace = Trace("calc", tags[0].group("ref"), tags[0].group("out"))
        row, error = ws.row(trace.ref)
        if row is not None and row.status != "current":
            row, error = None, "%s is %s" % (trace.ref, row.status)
        if row is None or row.function != "refund_deadline":
            reason = error or "%s is not a refund_deadline row" % trace.ref
            problems.add(path, number, "%s cannot be checked: %s" % (label, reason), fix % field)
            continue
        expected = row.result.get(field) or ""
        review = not expected or (field == "final_deadline" and row.result.get("status") != "computed")
        if review:
            if "needs review" not in line.lower() or dates:
                problems.add(
                    path,
                    number,
                    "%s: %s says the deadline needs review" % (label, trace.ref),
                    "write 'needs review' with its tag instead of a date",
                )
            continue
        computed.add(expected)
        if len(dates) > 1:
            problems.add(
                path,
                number,
                "%s has %d dates" % (label, len(dates)),
                "keep one date on that line, %s [%s:%s], and put any other date on its own line with its trace"
                % (expected, trace.ref, field),
            )
        elif not dates or dates[0][0] != expected:
            problems.add(
                path,
                number,
                "%s must be %s from %s:%s" % (label, expected, trace.ref, field),
                "write %s [%s:%s]" % (expected, trace.ref, field),
            )
    for index, line in enumerate(lines):
        if index in labelled or "deadline" not in line.lower():
            continue
        for iso, trace in _line_dates(line, index + 1) or []:
            if trace is None and iso not in computed:
                problems.add(
                    path,
                    index + 1,
                    "%s on a deadline line has no trace and is not a computed deadline" % iso,
                    "write the computed deadline with its tag, or cite the date's source",
                )


def _check_file(ws: _Workspace, problems: _Problems, path: str) -> None:
    bad = ws.path_problem(path)
    if bad:
        problems.add(path, 0, "path %s" % bad, "write only workspace-relative paths inside the workspace")
        return
    if _casing_problem(problems, path):
        return
    try:
        text = ws.text(path)
    except _Unreadable as exc:
        problems.add(path, 0, "file %s" % exc, "write it as UTF-8 text, or ask the user")
        return
    sheet = _SHEET_PATH_RE.fullmatch(path)
    if text is None:
        if sheet:
            problems.add(path, 0, "deleting a calculation sheet is blocked", "keep the file; calculation rows are append-only")
        return
    if sheet:
        _check_sheet(ws, problems, path, sheet.group(1), text)
    try:
        values = scan_values(text, _basis_is_amount(path))
    except RecheckError as exc:
        problems.error(path, exc)
        return
    lines = _split_lines(text)
    old = _old_lines(ws, path, lines)
    for value in values:
        predates = 0 < value.line <= len(lines) and lines[value.line - 1] in old
        _check_value(ws, problems, path, value, predates)
    if path.startswith("04_LONG_TERM_RECORDS/") and path.lower().endswith(".md"):
        _check_record_tables(problems, path, text)
    _check_chain(problems, path, text)
    if path == CARRYFORWARD_LEDGER:
        _check_ledger_tags(ws, problems, path, text)
    if path.split("/")[-1] == "AMENDMENT_WINDOW.md":
        _check_deadlines(ws, problems, path, text)


def _old_lines(ws: _Workspace, path: str, lines: List[str]) -> Set[str]:
    """The lines of path as they were before this write: all of them for a file this write leaves alone."""
    if path not in ws.files:
        return set(lines)
    try:
        disk = ws.disk_text(path)
    except _Unreadable:
        return set()
    return set(_split_lines(disk)) if disk is not None else set()


def _basis_is_amount(path: str) -> bool:
    """A "Basis" column holds amounts only in the records and the years' working files."""
    parts = path.split("/")
    return parts[0] == "04_LONG_TERM_RECORDS" or (len(parts) >= 4 and parts[0] == "03_TAX_YEARS" and parts[2] == "WORKING")


def _is_ready_line(line: str) -> bool:
    return _READY_RE.search(re.sub(r"[*_`]", "", line)) is not None


def _listing_kind(ref: str) -> Optional[str]:
    """Which readiness section lists a value cited to ref: "document", "user" or "research"; None for a URL."""
    if "://" in ref:
        return None
    if ref == FACT_REGISTER:
        return "user"
    if _is_research(ref):
        return "research"
    return "document"


def _needs_listing(ref: str) -> bool:
    return _listing_kind(ref) is not None


def _cited_values(
    ws: _Workspace, paths: List[str], year: str, report: Optional[_Problems] = None
) -> Dict[Tuple[_Key, str, str], Tuple[str, Optional[str], str, int]]:
    """Every cited value the readiness lists must cover: (key, ref, field) -> (shown value, locator, path, line).

    The field is the locator's text, so equal values from two boxes of one document need two entries. On
    the checklist itself only its '- ' list entries are exempt."""
    working = "03_TAX_YEARS/TY_%s/WORKING/" % year
    year_sources = "03_TAX_YEARS/TY_%s/" % year
    checklist = working + "FILING_CHECKLIST.md"
    required: Dict[Tuple[_Key, str, str], Tuple[str, Optional[str], str, int]] = {}
    for path in paths:
        # The year's WORKING/ files and the long-term records count in full; any other agent-written file
        # (CURRENT_STATE.md, strategy, research, the fact register) counts for figures cited to this year's documents.
        whole_file = path.startswith(working) or path.startswith("04_LONG_TERM_RECORDS/")
        try:
            text = ws.text(path) or ""
            values = scan_values(text, _basis_is_amount(path))
        except RecheckError as exc:
            if report is not None:  # the full recheck reports it otherwise
                report.error(path, exc)
            continue
        except _Unreadable as exc:
            if report is not None:
                report.add(path, 0, "file %s, so the READY checklist's lists cannot be checked" % exc, "ask the user")
            continue
        skip = _list_lines(_split_lines(text)) if path == checklist else set()
        for value in values:
            if value.line in skip:
                continue
            trace = value.trace
            if trace is None or trace.kind != "source" or not _needs_listing(trace.ref):
                continue
            if whole_file or trace.ref.startswith(year_sources):
                field = _field(trace.output)
                required.setdefault((_value_key(value), trace.ref, field), (value.raw, trace.output, path, value.line))
    # Calculation inputs: every input of this year's sheet cited to a document, and every input of any other
    # year's sheet cited to a document under this year's folder (a TY_2024 row resting on a TY_2025 W-2).
    sheet_years = {year} | {m.group(1) for m in (_SHEET_PATH_RE.fullmatch(path) for path in paths) if m}
    for sheet_year in sorted(sheet_years):
        rows, error = ws.sheet(sheet_year)
        if error is not None and report is not None and not error.endswith("does not exist"):
            # An existing sheet that can't be read or parsed hides calculation inputs the lists must cover.
            report.add(
                sheet_path(sheet_year),
                0,
                "%s, so the READY checklist's lists cannot be checked" % error,
                "fix the calculation sheet, or ask the user",
            )
        for row in rows or []:
            if row.status != "current":
                continue
            for key, trace in sorted(row.sources.items()):
                typed = _string_key(_lookup(row.inputs, key))
                if trace.kind != "source" or typed is None or not _needs_listing(trace.ref):
                    continue
                if sheet_year == year or trace.ref.startswith(year_sources):
                    shown = str(_lookup(row.inputs, key))
                    field = _field(trace.output)
                    required.setdefault((typed, trace.ref, field), (shown, trace.output, sheet_path(sheet_year), row.line))
    return required


def _field(loc: Optional[str]) -> str:
    """The field a citation points to, as the user reads it: its locator text, case and spacing ignored."""
    return " ".join((loc or "").lower().split())


def _cite(ref: str, loc: Optional[str]) -> str:
    shown = '"%s"' % ref if any(ch.isspace() for ch in ref) else ref
    return shown + (" " + loc if loc else "")


def _list_lines(lines: List[str]) -> Set[int]:
    """Line numbers of the '- ' entries in the checklist's three list sections."""
    inside: Set[int] = set()
    for heading in _HEADINGS.values():
        start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
        if start is None:
            continue
        for index in range(start + 1, len(lines)):
            if lines[index].startswith("## ") or lines[index].startswith("# "):
                break
            if lines[index].strip().startswith("- "):
                inside.add(index + 1)
    return inside


# line, key, ref, shown, entry, field, ticked, dated, single (one figure, one box, at most one date)
_Entry = Tuple[int, _Key, str, str, str, str, bool, bool, bool]
_TICK_RE = re.compile(r"- \[[xX]\] ")
_BOX_RE = re.compile(r"\[[ xX]\]")


def _section(lines: List[str], heading: str) -> Tuple[Optional[int], List[_Entry]]:
    """(heading index, entries) for each cited '- ' entry, with whether it is ticked ('- [x] ') and carries
    the user's confirmation date ([U: YYYY-MM-DD]); (None, []) when the heading is absent."""
    start = next((i for i, line in enumerate(lines) if line.strip() == heading), None)
    if start is None:
        return None, []
    entries: List[_Entry] = []
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith("## ") or line.startswith("# "):
            break
        entry = line.strip()
        if not entry.startswith("- "):
            continue
        try:
            values = scan_values(entry)
        except RecheckError:
            continue  # already reported by the full recheck
        cited = [value for value in values if value.trace is not None and value.trace.kind == "source"]
        dates = len(_USER_TRACE_RE.findall(entry))
        single = len(cited) == 1 and len(_BOX_RE.findall(entry)) <= 1 and dates <= 1
        ticked = single and _TICK_RE.match(entry) is not None
        dated = single and dates == 1
        for value in cited:
            field = _field(value.trace.output)
            entries.append((index + 1, _value_key(value), value.trace.ref, value.raw, entry, field, ticked, dated, single))
    return start, entries


_CONFIRM_FIX = (
    "ask the user to confirm it against the document; only after they confirm it in the conversation, "
    "write '- [x] %s [S: %s] [U: YYYY-MM-DD]%s' (the date they confirmed) under %s. Until then list it as "
    "'- [ ] …' and leave the checklist not READY"
)


def _check_readiness(ws: _Workspace, problems: _Problems, path: str, year: str, text: str, full: bool = True) -> None:
    """A READY checklist's lists against every cited value; full also rechecks every writable file."""
    paths = ws.all_writable(problems)
    if full:
        for other in paths:
            problems.current = other
            _check_file(ws, problems, other)
    problems.current = path
    lines = _split_lines(text)
    ready = next((i for i, line in enumerate(lines) if _is_ready_line(line)), 0)
    inputs_at, inputs = _section(lines, INPUTS_HEADING)
    if inputs_at is None:
        problems.add(
            path,
            ready + 1,
            "a READY checklist needs a '%s' section" % INPUTS_HEADING,
            "add it, with a '- [x] <value> [S: <source>] [U: YYYY-MM-DD]' line for every value cited to a document, "
            "ticked and dated only after the user confirms it",
        )
        return
    sections = {"document": (inputs_at, inputs)}
    sections["user"] = _section(lines, USER_HEADING)
    sections["research"] = _section(lines, RESEARCH_HEADING)
    # Every document entry is checked on its own: one figure, ticked, with the user's confirmation date.
    reported: Set[int] = set()
    for number, _, ref, shown, entry, _, ticked, dated, single in inputs:
        if _listing_kind(ref) != "document" or number in reported:
            continue
        cite = "[S: %s]" % _cite(ref, None)
        if not single:
            what = "line holds more than one figure, tick box or [U: …] date; one figure per line"
        elif not ticked:
            what = "%s %s is not ticked under %s" % (shown, cite, INPUTS_HEADING)
        elif not dated:
            what = "%s %s is ticked without the user's confirmation date [U: YYYY-MM-DD]" % (shown, cite)
        else:
            continue
        reported.add(number)
        problems.add(
            path,
            number,
            what,
            "ask the user to confirm each value against its document; write one figure per line, and only after "
            "they confirm it in the conversation write '- [x] <value> [S: <source> <locator>] [U: YYYY-MM-DD]' "
            "(the date they confirmed). Until then list it as '- [ ] …' and leave the checklist not READY",
        )
    for kind, (_, entries) in sections.items():
        for number, _, ref, shown, entry, *_ in entries:
            wanted = _listing_kind(ref)
            if wanted is not None and wanted != kind:
                problems.add(
                    path,
                    number,
                    "%s [S: %s] is under %s, but %s" % (shown, ref, _HEADINGS[kind], _KIND_REASON[wanted]),
                    "move it under %s" % _HEADINGS[wanted],
                )
            elif not _is_text_source(ref) and EXISTENCE_ONLY not in entry.lower():
                problems.add(
                    path,
                    number,
                    "%s [S: %s] cites a file the recheck can't read, so only its existence was checked" % (shown, ref),
                    "end that line with '%s'" % EXISTENCE_ONLY_NOTE,
                )
    listed: Dict[str, Dict[Tuple[_Key, str, str], List[_Entry]]] = {}
    for kind, (_, entries) in sections.items():
        for item in entries:
            listed.setdefault(kind, {}).setdefault((item[1], item[2], item[5]), []).append(item)
    missing_sections: List[str] = []
    cited = _cited_values(ws, paths, year, None if full else problems)
    for (key, ref, field), (shown, loc, origin, line) in cited.items():
        kind = _listing_kind(ref)
        if kind is None:
            continue
        heading_at = sections[kind][0]
        if heading_at is None:
            if kind not in missing_sections:
                missing_sections.append(kind)
            continue
        found = listed.get(kind, {}).get((key, ref, field), [])
        note = "" if _is_text_source(ref) else " — " + EXISTENCE_ONLY_NOTE
        cite = _cite(ref, loc)
        if not found:
            what = "%s [S: %s] (from %s:%d) is not under %s" % (shown, cite, origin, line, _HEADINGS[kind])
            fix = _CONFIRM_FIX % (shown, cite, note, _HEADINGS[kind]) if kind == "document" else (
                "add '- %s [S: %s]' there" % (shown, cite)
            )
            problems.add(path, heading_at + 1, what, fix)
        # A listed but unconfirmed document entry is reported by the per-entry check above.
    for kind in missing_sections:
        problems.add(
            path,
            ready + 1,
            "a READY checklist with %s needs a '%s' section" % (_KIND_NEEDS[kind], _HEADINGS[kind]),
            "add it, with a '- <value> [S: <ref>]' line for each of them",
        )


_WRITE_FIX = (
    "write only CURRENT_STATE.md or inside 00_CONTROL/, 01_STRATEGY/ (not the seed), 02_RESEARCH/, "
    "04_LONG_TERM_RECORDS/ or 03_TAX_YEARS/TY_<4-digit year>/WORKING/"
)


_TAG_YEAR_RE = re.compile(r"\[C-([0-9]{4})-[0-9]{2,}")


def _check_dependents(ws: _Workspace, problems: _Problems, changed: Set[str]) -> None:
    """Recheck the files that cite or tag what this change touched, and every READY checklist.

    A changed calculation sheet can supersede rows other files tag; a changed or deleted fact
    register, source ledger, research note or other file can drop a value other files cite."""
    cited = {
        path
        for path in changed
        if is_agent_writable(path)
        and (path == FACT_REGISTER or _is_research(path) or (path in ws.files and ws.files[path] is None))
    }
    years = {match.group(1) for match in (_SHEET_PATH_RE.fullmatch(path) for path in changed) if match}
    if not cited and not years:
        _check_ready_lists(ws, problems, changed)
        return
    depends: Dict[str, Set[str]] = {}
    checklists: List[Tuple[str, str, str]] = []
    for other in ws.all_writable(problems):
        if other in changed:
            continue
        try:
            text = ws.text(other) or ""
        except _Unreadable:
            depends[other] = set()  # _check_file reports it
            continue
        on: Set[str] = set()
        for match in _SOURCE_TRACE_RE.finditer(text):
            if _trace_path(match) in cited:
                on.add(_trace_path(match))
        for match in _TAG_YEAR_RE.finditer(text):
            if match.group(1) in years:
                on.add(sheet_path(match.group(1)))
        if on:
            depends[other] = on
        checklist = _CHECKLIST_RE.fullmatch(other)
        if checklist and any(_is_ready_line(line) for line in _split_lines(text)):
            checklists.append((other, checklist.group(1), text))
    found = _Problems()
    for other in sorted(depends):
        found.current = other
        _check_file(ws, found, other)
    problems.items |= found.items
    failing = {item[0] for item in found.items}
    for path in sorted(cited | {sheet_path(year) for year in years}):
        names = sorted(other for other in failing if path in depends.get(other, ()))
        if names:
            problems.add(
                path,
                0,
                "files that cite or tag this file would no longer check: %s (their problems are listed under "
                "their own paths and may be older than this change)" % ", ".join(names),
                "fix them in the same write (a multi-file patch); if you write one file at a time, add the new "
                "value next to the old one, update those files, then remove the old value",
            )
    before = set(problems.items)
    for other, year, text in checklists:
        problems.current = other
        _check_readiness(ws, problems, other, year, text)
    ready = sorted({item[0] for item in problems.items - before})
    if ready:
        for path in sorted(changed):
            problems.add(
                path,
                0,
                "a READY filing checklist (%s) reran the full workspace check after this change, and it found the "
                "problems listed under %s" % (", ".join(other for other, _, _ in checklists), ", ".join(ready)),
                "fix those files too; they block this write while a checklist says READY",
            )


def _check_ready_lists(ws: _Workspace, problems: _Problems, changed: Set[str]) -> None:
    """After any write, check that every READY checklist still lists every value it must cover. Any year can
    be affected: a checklist lists figures cited to its year's documents from any agent-written file and any
    year's calculation sheet. Only the lists: the written files are checked anyway."""
    try:
        names = os.listdir(str(ws.root / "03_TAX_YEARS"))
    except (FileNotFoundError, NotADirectoryError):
        names = []  # no tax years: no checklist on disk
    except OSError as exc:
        problems.add(
            "03_TAX_YEARS",
            0,
            "folder cannot be read (%s), so the READY filing checklists cannot be checked" % type(exc).__name__,
            "ask the user",
        )
        names = []
    years = {name[3:] for name in names if _YEAR_DIR_RE.fullmatch(name)}
    years |= {match.group(1) for match in (_CHECKLIST_RE.fullmatch(path) for path in ws.files) if match}
    found: List[Tuple[str, str, str]] = []
    for year in sorted(years):
        path = "03_TAX_YEARS/TY_%s/WORKING/FILING_CHECKLIST.md" % year
        if path in changed:
            continue  # check_workspace runs its full check
        try:
            text = ws.text(path)
        except _Unreadable as exc:
            problems.add(path, 0, "filing checklist %s, so its readiness cannot be checked" % exc, "ask the user")
            continue
        if text is not None and any(_is_ready_line(line) for line in _split_lines(text)):
            found.append((path, year, text))
    before = set(problems.items)
    for path, year, text in found:
        problems.current = path
        _check_readiness(ws, problems, path, year, text, full=False)
    stale = sorted({item[0] for item in problems.items - before})
    if stale:
        for path in sorted(changed):
            problems.add(
                path,
                0,
                "a READY filing checklist (%s) was rechecked after this change and found the problems listed "
                "under %s" % (", ".join(other for other, _, _ in found), ", ".join(stale)),
                "set the checklist's readiness line back to not ready in the same write, and ask the user to "
                "confirm each new value against its document before ticking it",
            )


def check_workspace(root: Path, files: Dict[str, Optional[str]], changed: Set[str]) -> List[str]:
    """Problems with the workspace as it would be after the change, one line each; [] when clean."""
    problems = _Problems()
    try:
        ws = _Workspace(root, files)
        for path in sorted(changed):
            problems.current = path
            bad = ws.path_problem(path)
            if bad:
                problems.add(path, 0, "path %s" % bad, "write only workspace-relative paths inside the workspace")
            elif is_agent_writable(path) or _canonical_path(path) is not None:
                _check_file(ws, problems, path)
            else:
                # Never ignored: a file the agent wrote outside the allow-list would count as source evidence.
                problems.add(path, 0, "not a path the agent may write", _WRITE_FIX)
        _check_dependents(ws, problems, changed)
        for path in sorted(changed):
            problems.current = path
            checklist = _CHECKLIST_RE.fullmatch(path)
            if checklist is None or ws.path_problem(path):
                continue
            try:
                text = ws.text(path)
            except _Unreadable:
                continue  # reported above
            if text is not None and any(_is_ready_line(line) for line in _split_lines(text)):
                _check_readiness(ws, problems, path, checklist.group(1), text)
    except Exception as exc:  # fail closed: an unexpected error is a problem, never an escape
        problems.add(problems.current, 0, "internal recheck error (%s)" % type(exc).__name__, "ask the user")
    return problems.lines()


# --- Applying pending changes --------------------------------------------------

_KINDS = ("content", "replace", "diff", "delete", "check")
_NO_APPLY = "diff does not apply to the current file"
_HUNK_RE = re.compile(r"@@ -([0-9]+)(?:,([0-9]+))? \+([0-9]+)(?:,([0-9]+))? @@")
_KEEP_LINES_RE = re.compile(r"[^\n]*\n|[^\n]+")


@dataclass
class Change:
    path: str
    kind: Literal["content", "replace", "diff", "delete", "check"]
    content: Optional[str] = None
    old: Optional[str] = None
    new: Optional[str] = None
    replace_all: bool = False
    diff: Optional[str] = None


def _parse_hunks(diff: str) -> List[Tuple[int, int, List[Tuple[str, str, bool]]]]:
    """(old start, old count, lines) per hunk; each line is (' ', '-' or '+', text, has no newline)."""
    lines = diff.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    hunks: List[Tuple[int, int, List[Tuple[str, str, bool]]]] = []
    index = 0
    while index < len(lines) and not lines[index].startswith("@@"):
        index += 1
    if index == len(lines):
        if any(line.startswith("--- ") for line in lines) and any(line.startswith("+++ ") for line in lines):
            return hunks
        raise RecheckError("diff is malformed")
    while index < len(lines):
        match = _HUNK_RE.match(lines[index])
        if match is None:
            raise RecheckError("diff is malformed")
        old_start = int(match.group(1))
        old_left = int(match.group(2)) if match.group(2) is not None else 1
        new_left = int(match.group(4)) if match.group(4) is not None else 1
        old_count = old_left
        body: List[Tuple[str, str, bool]] = []
        index += 1
        while old_left > 0 or new_left > 0:
            if index >= len(lines):
                raise RecheckError("diff is malformed")
            line = lines[index]
            sign, text = (line[:1], line[1:]) if line else (" ", "")
            if sign == " ":
                old_left, new_left = old_left - 1, new_left - 1
            elif sign == "-":
                old_left -= 1
            elif sign == "+":
                new_left -= 1
            else:
                raise RecheckError("diff is malformed")
            if old_left < 0 or new_left < 0:
                raise RecheckError("diff is malformed")
            body.append((sign, text, False))
            index += 1
            if index < len(lines) and lines[index].startswith("\\"):
                body[-1] = (sign, text, True)
                index += 1
        if index < len(lines) and lines[index].startswith("\\"):
            index += 1
        hunks.append((old_start, old_count, body))
        if index < len(lines) and not lines[index].startswith("@@"):
            raise RecheckError("diff is malformed")
    return hunks


def _apply_unified_diff(current: Optional[str], diff: str) -> str:
    hunks = _parse_hunks(diff)
    lines = _KEEP_LINES_RE.findall(current or "")
    out: List[str] = []
    cursor = 0
    for old_start, old_count, body in hunks:
        if old_start == 0:
            if lines:
                raise RecheckError(_NO_APPLY)
            pos = 0
        else:
            pos = old_start if old_count == 0 else old_start - 1
        if pos < cursor or pos > len(lines):
            raise RecheckError(_NO_APPLY)
        out.extend(lines[cursor:pos])
        for sign, text, no_newline in body:
            wanted = text if no_newline else text + "\n"
            if sign == "+":
                out.append(wanted)
                continue
            if pos >= len(lines) or lines[pos] != wanted:
                raise RecheckError(_NO_APPLY)
            if sign == " ":
                out.append(lines[pos])
            pos += 1
        cursor = pos
    out.extend(lines[cursor:])
    if any(not line.endswith("\n") for line in out[:-1]):
        raise RecheckError("diff is malformed")
    return "".join(out)


def apply_change(current: Optional[str], change: Change) -> Optional[str]:
    """The file text after one change; None when the file is deleted. Raises RecheckError when it cannot apply."""
    kind = change.kind
    if kind == "content":
        if not isinstance(change.content, str):
            raise RecheckError("change has no content")
        return change.content
    if kind == "replace":
        if not isinstance(change.old, str) or not isinstance(change.new, str):
            raise RecheckError("change has no old and new text")
        count = current.count(change.old) if current is not None and change.old else 0
        if count == 0 or (count > 1 and not change.replace_all):
            raise RecheckError("edit target not found or not unique")
        return current.replace(change.old, change.new, -1 if change.replace_all else 1)
    if kind == "diff":
        if not isinstance(change.diff, str):
            raise RecheckError("change has no diff")
        return _apply_unified_diff(current, change.diff)
    if kind == "delete":
        return None
    if kind == "check":
        return current
    raise RecheckError("unknown change kind '%s'" % (kind,))


def _workspace_key(root: Path, path: str) -> Tuple[Optional[str], Optional[str]]:
    """(workspace-relative POSIX key, problem) for a change path that may be absolute."""
    outside = "path is outside the workspace"
    if not isinstance(path, str) or not path or "\x00" in path:
        return None, "path is not a usable file path"
    rel = path
    if os.path.isabs(path):
        base = os.path.abspath(str(root))
        real = str(root.resolve())
        lexical = os.path.normpath(path)
        found = None
        if ".." not in path.replace("\\", "/").split("/"):
            for prefix in (base, real):
                if lexical.startswith(prefix.rstrip(os.sep) + os.sep):
                    found = lexical[len(prefix.rstrip(os.sep)) + 1 :]
                    break
        if found is None:
            try:
                found = Path(path).resolve().relative_to(root.resolve()).as_posix()
            except (ValueError, OSError, RuntimeError):
                return None, outside
        rel = found.replace(os.sep, "/")
    parts = rel.split("/")
    if ".." in parts:
        return None, outside
    parts = [part for part in parts if part not in ("", ".")]
    if not parts:
        return None, outside
    return "/".join(parts), None


def recheck(root: Path, changes: List[Change]) -> List[str]:
    """Apply every change into one overlay, then check the workspace as it would be; [] when clean."""
    problems: List[str] = []
    try:
        root = Path(root)
        overlay: Dict[str, Optional[str]] = {}
        changed: Set[str] = set()
        skipped: Set[str] = set()
        ws = _Workspace(root, overlay)
        for change in changes:
            key, bad = _workspace_key(root, change.path)
            if key is None:
                problems.append("%s:0: %s" % (change.path, bad))
                continue
            if key in skipped:
                continue
            if key.lower().endswith(".ipynb"):
                problems.append("%s:0: notebooks can't be checked; write markdown instead" % key)
                skipped.add(key)
                continue
            if ws.path_problem(key):
                changed.add(key)  # check_workspace reports it
                skipped.add(key)
                continue
            try:
                if change.kind in ("replace", "diff"):
                    try:
                        current = overlay[key] if key in overlay else ws.disk_text(key)
                    except _Unreadable as exc:
                        raise RecheckError("file %s" % exc) from None
                else:
                    current = overlay.get(key)
                result = apply_change(current, change)
            except RecheckError as exc:
                problems.append("%s:0: %s; re-read the file and try again" % (key, exc))
                overlay.pop(key, None)
                changed.discard(key)
                skipped.add(key)
                continue
            changed.add(key)
            if change.kind != "check":
                overlay[key] = result
        problems.extend(check_workspace(root, overlay, changed))
    except Exception as exc:  # fail closed: an unexpected error is a problem, never an escape
        problems.append("-:0: internal recheck error (%s); ask the user" % type(exc).__name__)
    return problems


# --- Command line ---------------------------------------------------------------

_FIELDS = ("content", "old", "new", "diff")
_REQUIRED = {"content": ("content",), "replace": ("old", "new"), "diff": ("diff",), "delete": (), "check": ()}


def _parse_change(item: object, number: int) -> Tuple[Optional[Change], Optional[str]]:
    if not isinstance(item, dict):
        return None, "-:0: change %d is not an object" % number
    path = item.get("path")
    if not isinstance(path, str) or not path:
        return None, "-:0: change %d has no path" % number
    kind = item.get("kind")
    if kind not in _KINDS:
        return None, "%s:0: change has unknown kind %s" % (path, json.dumps(kind))
    for name in _FIELDS:
        if name in item and item[name] is not None and not isinstance(item[name], str):
            return None, "%s:0: change field %s must be a string" % (path, name)
    for name in _REQUIRED[kind]:
        if not isinstance(item.get(name), str):
            return None, "%s:0: %s change needs %s" % (path, kind, name)
    if kind == "replace" and not item["old"]:
        return None, "%s:0: replace change needs a non-empty old" % path
    replace_all = item.get("replace_all", False)
    if not isinstance(replace_all, bool):
        return None, "%s:0: change field replace_all must be true or false" % path
    change = Change(
        path=path,
        kind=kind,
        content=item.get("content"),
        old=item.get("old"),
        new=item.get("new"),
        replace_all=replace_all,
        diff=item.get("diff"),
    )
    return change, None


def _fail(message: str) -> int:
    sys.stderr.write("[taxcalc_recheck] %s\n" % " ".join(message.split()))
    return 1


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except ValueError as exc:
        return _fail("stdin is not valid JSON (%s)" % type(exc).__name__)
    except Exception as exc:
        return _fail("cannot read stdin (%s)" % type(exc).__name__)
    try:
        if not isinstance(data, dict) or not isinstance(data.get("root"), str) or not isinstance(data.get("changes"), list):
            return _fail('stdin must be {"root": string, "changes": list}')
        root = Path(data["root"])
        if not data["root"] or not root.is_dir():
            return _fail("root is not a directory")
        changes: List[Change] = []
        problems: List[str] = []
        for number, item in enumerate(data["changes"], 1):
            change, problem = _parse_change(item, number)
            if change is not None:
                changes.append(change)
            else:
                problems.append(str(problem))
        problems.extend(recheck(root, changes))
        sys.stdout.write(json.dumps({"ok": not problems, "problems": problems}) + "\n")
        sys.stdout.flush()
        return 0
    except Exception as exc:
        return _fail("unexpected error (%s)" % type(exc).__name__)


if __name__ == "__main__":
    sys.exit(main())
