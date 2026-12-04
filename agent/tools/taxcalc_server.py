"""stdio MCP server exposing the exact calculator in taxcalc_math. Pure: no files, sockets or processes."""

from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, List, Optional

sys.dont_write_bytecode = True  # this folder is protected: never write __pycache__ into it

import taxcalc_math
from taxcalc_math import CalcError

LATEST_PROTOCOL = "2025-11-25"
SERVER_NAME = "taxcalc"
SERVER_VERSION = "1.0.0"
FUNCTIONS = taxcalc_math.FUNCTIONS

_VERSION_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_PARSE_ERROR = -32700
_INVALID_REQUEST = -32600
_METHOD_NOT_FOUND = -32601
_INVALID_PARAMS = -32602

_AMOUNT_NOTE = (
    "a decimal amount as a JSON string, e.g. \"1,500.25\", \"-12\" or \"(12)\"; "
    "never a JSON number"
)
_DATE_NOTE = "an ISO calendar date, YYYY-MM-DD, as a JSON string"
_ARITHMETIC_OPS = list(taxcalc_math.EXACT_OPS) + ["divide", "round"]
_ROUNDING_MODES = sorted(taxcalc_math.ROUNDING_MODES)


class _ArgError(Exception):
    pass


def _string(description: str, **extra: Any) -> Dict[str, Any]:
    schema: Dict[str, Any] = {"type": "string", "description": description}
    schema.update(extra)
    return schema


def _amount(description: str) -> Dict[str, Any]:
    return _string("%s: %s" % (description, _AMOUNT_NOTE))


def _object(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties) if required is None else required,
        "additionalProperties": False,
    }


def _basis_items(description: str) -> Dict[str, Any]:
    return {
        "type": "array",
        "description": description,
        "items": _object(
            {
                "date": _string("the date of the item. " + _DATE_NOTE),
                "label": _string("a short non-empty name for the item"),
                "amount": _amount("the amount, zero or more"),
            }
        ),
    }


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "arithmetic",
        "description": (
            "Exact decimal arithmetic on amount strings. op is add, subtract, multiply, divide or round. "
            "add and multiply take 1 or more operands, subtract 2 or more, divide exactly 2 and round exactly 1. "
            "divide and round need places (0-%d) and rounding (\"half_up\" or \"down\"). "
            "add, subtract and multiply are exact and never round."
        )
        % taxcalc_math.MAX_DECIMAL_PLACES,
        "inputSchema": _object(
            {
                "op": _string("the operation", enum=_ARITHMETIC_OPS),
                "operands": {
                    "type": "array",
                    "description": "the amounts to operate on, in order",
                    "items": _amount("one operand"),
                    "maxItems": taxcalc_math.MAX_OPERANDS,
                },
                "places": {
                    "type": "integer",
                    "description": "decimal places kept by divide and round (0-%d)"
                    % taxcalc_math.MAX_DECIMAL_PLACES,
                    "minimum": 0,
                    "maximum": taxcalc_math.MAX_DECIMAL_PLACES,
                },
                "rounding": _string(
                    "how divide and round round: \"half_up\" or \"down\"", enum=_ROUNDING_MODES
                ),
            },
            required=["op", "operands"],
        ),
    },
    {
        "name": "capital_loss_carryover",
        "description": (
            "Capital loss carryover to the next year, following the Schedule D lines and the "
            "Capital Loss Carryover Worksheet. The deduction limit is an input, not built in. "
            "Returns deduction_used (Schedule D line 21), worksheet_line4 (the amount treated as used), "
            "st_carryover_out, lt_carryover_out and total_carryover_out."
        ),
        "inputSchema": _object(
            {
                "taxable_income": _amount(
                    "Capital Loss Carryover Worksheet line 1: taxable income as figured on the return, "
                    "as it would be if a negative amount were allowed; may be negative. "
                    "For 2018 and later, the Form 1040 taxable income line (line 15 from 2020 on); "
                    "for 2017 and earlier, Form 1040 line 41, before the personal exemption deduction "
                    "(\u00a71212(b)(2)(B))"
                ),
                "st_net_before_carryover": _amount("net short-term gain or loss before any carryover; may be negative"),
                "lt_net_before_carryover": _amount("net long-term gain or loss before any carryover; may be negative"),
                "st_carryover_in": _amount("short-term loss carried in, as a positive amount or zero"),
                "lt_carryover_in": _amount("long-term loss carried in, as a positive amount or zero"),
                "limit": _amount("the annual capital loss deduction limit for the filing status, zero or more"),
            }
        ),
    },
    {
        "name": "basis_rollforward",
        "description": (
            "Roll a basis forward: opening plus every addition less every reduction, applied in date order; "
            "on the same date, additions come before reductions. "
            "Fails if the basis would go below zero at any step, naming the reduction and its date. Returns closing."
        ),
        "inputSchema": _object(
            {
                "opening": _amount("the opening basis, zero or more"),
                "additions": _basis_items("increases to basis, each with its date; use [] for none"),
                "reductions": _basis_items("decreases to basis, each with its date; use [] for none"),
            }
        ),
    },
    {
        "name": "refund_deadline",
        "description": (
            "Refund claim deadline: the later of 3 years after the deemed filing date and 2 years after "
            "the latest deemed payment, moved to the next day that is not a weekend or a listed holiday. "
            "Holidays are an input. Calendar-year individual returns only. Withholding and estimated tax "
            "are deemed paid on due_date whatever their own date; another payment made before due_date "
            "is deemed paid on due_date. A return filed on the \u00a77503 day (the first day after the due "
            "or extended date that is not a weekend or listed holiday, when that date is one) is timely. "
            "Status needs_review with no final_deadline comes from: any flag; a 29 February date; a return "
            "filed after the due date that neither an extension nor the \u00a77503 day covers; or a "
            "two_year_date later than three_year_date, because a claim after the 3-year date recovers only "
            "tax paid in the 2 years before it (\u00a76511(b)(2)(B))."
        ),
        "inputSchema": _object(
            {
                "filing_date": _string("the date the return was filed. " + _DATE_NOTE),
                "due_date": _string(
                    "April 15 of the year after the tax year: the statutory due date (the 15th day of the "
                    "fourth month), without extension and not moved by \u00a77503. " + _DATE_NOTE
                ),
                "extended_due_date": _string(
                    "the extended due date when an extension was granted, as cited; \"\" when there was "
                    "no extension. Otherwise " + _DATE_NOTE + ", after due_date"
                ),
                "payments": {
                    "type": "array",
                    "description": "payments for the year; use [] for none",
                    "items": _object(
                        {
                            "date": _string("the payment date. " + _DATE_NOTE),
                            "kind": _string(
                                "the kind of payment: withholding, estimated tax, or other (such as a payment "
                                "with an extension or a balance due)",
                                enum=list(taxcalc_math.PAYMENT_KINDS),
                            ),
                        }
                    ),
                },
                "holidays": {
                    "type": "array",
                    "description": (
                        "legal holidays that can move the final day or the \u00a77503 filing day; use [] for none"
                    ),
                    "items": _object(
                        {
                            "date": _string("the holiday date. " + _DATE_NOTE),
                            "name": _string("the holiday name"),
                        }
                    ),
                },
                "flags": {
                    "type": "array",
                    "description": "facts that call for human review; use [] for none",
                    "items": _string("a review flag", enum=list(taxcalc_math.REVIEW_FLAGS)),
                },
            }
        ),
    },
]

_TOOLS_BY_NAME = {tool["name"]: tool for tool in TOOLS}


def _reject_float(text: str) -> Any:
    raise ValueError("JSON numbers with a fraction or exponent are not accepted: %s" % text[:20])


def _reject_constant(text: str) -> Any:
    raise ValueError("JSON constant not accepted: %s" % text)


def _parse(line: str) -> Any:
    return json.loads(line, parse_float=_reject_float, parse_constant=_reject_constant)


def _compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True)


def _validate(value: Any, schema: Dict[str, Any], where: str) -> None:
    kind = schema["type"]
    if kind == "string":
        if not isinstance(value, str):
            raise _ArgError("%s must be a string" % where)
        if "enum" in schema and value not in schema["enum"]:
            raise _ArgError("%s must be one of: %s" % (where, ", ".join(schema["enum"])))
    elif kind == "integer":
        if isinstance(value, bool) or not isinstance(value, int):
            raise _ArgError("%s must be an integer" % where)
    elif kind == "array":
        if not isinstance(value, list):
            raise _ArgError("%s must be an array" % where)
        for index, item in enumerate(value):
            _validate(item, schema["items"], "%s[%d]" % (where, index))
    elif kind == "object":
        if not isinstance(value, dict):
            raise _ArgError("%s must be an object" % where)
        for key in schema["required"]:
            if key not in value:
                raise _ArgError("%s is missing required %s" % (where, key))
        for key in value:
            if key not in schema["properties"]:
                raise _ArgError("%s has unexpected %s" % (where, key[:40]))
        for key, item in value.items():
            _validate(item, schema["properties"][key], "%s.%s" % (where, key) if where != "arguments" else key)


def _one_line(message: str) -> str:
    return " ".join(message.split()) or "error"


def _tool_result(text: str, is_error: bool = False) -> Dict[str, Any]:
    result: Dict[str, Any] = {"content": [{"type": "text", "text": text}]}
    if is_error:
        result["isError"] = True
    return result


def _call_tool(params: Dict[str, Any]) -> Dict[str, Any]:
    name = params["name"]
    tool = _TOOLS_BY_NAME.get(name)
    if tool is None:
        return _tool_result("unknown tool: %s" % _one_line(name[:60]), True)
    arguments = params.get("arguments", {})
    try:
        _validate(arguments, tool["inputSchema"], "arguments")
        result = FUNCTIONS[name](**arguments)
        return _tool_result("Inputs: %s\nResult: %s" % (_compact(arguments), _compact(result)))
    except (_ArgError, CalcError) as exc:
        return _tool_result(_one_line(str(exc)), True)
    except Exception:
        return _tool_result("internal error", True)


def _negotiate(params: Any) -> str:
    asked = params.get("protocolVersion") if isinstance(params, dict) else None
    if isinstance(asked, str) and _VERSION_RE.fullmatch(asked) and asked <= LATEST_PROTOCOL:
        return asked
    return LATEST_PROTOCOL


def _error(msg_id: Any, code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def handle(message: Any) -> Optional[Dict[str, Any]]:
    """Return the response for one decoded message, or None when none is owed."""
    if not isinstance(message, dict):
        return _error(None, _INVALID_REQUEST, "request must be a JSON object")
    method = message.get("method")
    if "id" not in message:
        return None
    msg_id = message["id"]
    if isinstance(msg_id, bool) or not isinstance(msg_id, (int, str)):
        return _error(None, _INVALID_REQUEST, "id must be a string or an integer")
    if not isinstance(method, str):
        # A client reply to a server request: nothing is owed
        if "result" in message or "error" in message:
            return None
        return _error(msg_id, _INVALID_REQUEST, "method must be a string")
    params = message.get("params")

    if method == "initialize":
        result: Dict[str, Any] = {
            "protocolVersion": _negotiate(params),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        }
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        if not isinstance(params, dict) or not isinstance(params.get("name"), str):
            return _error(msg_id, _INVALID_PARAMS, "tools/call needs params with a string name")
        result = _call_tool(params)
    else:
        return _error(msg_id, _METHOD_NOT_FOUND, "method not found: %s" % _one_line(method[:60]))
    return {"jsonrpc": "2.0", "id": msg_id, "result": result}


def _send(response: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(response) + "\n")
    sys.stdout.flush()


def main() -> int:
    for raw in sys.stdin.buffer:
        try:
            line = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            _send(_error(None, _PARSE_ERROR, "parse error: input is not UTF-8"))
            continue
        if not line:
            continue
        try:
            message = _parse(line)
        except Exception:
            _send(_error(None, _PARSE_ERROR, "parse error: not valid JSON, or a number with a fraction"))
            continue
        try:
            response = handle(message)
        except Exception:
            response = _error(message.get("id") if isinstance(message, dict) else None, -32603, "internal error")
        if response is not None:
            _send(response)
    return 0


if __name__ == "__main__":
    sys.exit(main())
