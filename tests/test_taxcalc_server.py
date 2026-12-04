import ast
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SERVER = "agent/tools/taxcalc_server.py"
TOOL_NAMES = {"arithmetic", "capital_loss_carryover", "basis_rollforward", "refund_deadline"}
ALLOWED_IMPORTS = {"decimal", "json", "re", "datetime", "sys", "typing", "__future__", "taxcalc_math"}
FORBIDDEN_NAMES = {"open", "socket", "subprocess", "os", "pathlib"}


def _lines(messages):
    return "".join((m if isinstance(m, str) else json.dumps(m)) + "\n" for m in messages)


def _run(messages, timeout=20):
    done = subprocess.run(
        [sys.executable, SERVER],
        input=_lines(messages),
        capture_output=True,
        text=True,
        cwd=str(ROOT),
        timeout=timeout,
    )
    assert done.returncode == 0, done.stderr
    out = [json.loads(line) for line in done.stdout.splitlines()]
    return out, done


def _init(version="2025-11-25"):
    return {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": version}}


def _call(name, arguments, msg_id=2):
    return {
        "jsonrpc": "2.0",
        "id": msg_id,
        "method": "tools/call",
        "params": {"name": name, "arguments": arguments},
    }


def _call_text(name, arguments):
    out, _ = _run([_init(), _call(name, arguments)])
    result = out[1]["result"]
    return result.get("isError", False), result["content"][0]["text"]


def test_server_handshake_and_list():
    out, _ = _run(
        [
            _init(),
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
    )
    assert len(out) == 2
    assert out[0]["id"] == 1
    assert out[0]["result"]["protocolVersion"] == "2025-11-25"
    assert out[0]["result"]["capabilities"] == {"tools": {}}
    assert out[0]["result"]["serverInfo"]["name"] == "taxcalc"
    tools = out[1]["result"]["tools"]
    assert {tool["name"] for tool in tools} == TOOL_NAMES
    assert len(tools) == 4


def test_tool_schemas_are_strict_and_string_typed():
    out, _ = _run([_init(), {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}])
    tools = {tool["name"]: tool for tool in out[1]["result"]["tools"]}
    for tool in tools.values():
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["required"]) <= set(schema["properties"])
        assert tool["description"]
    clc = tools["capital_loss_carryover"]["inputSchema"]
    assert set(clc["required"]) == set(clc["properties"])
    assert all(prop["type"] == "string" for prop in clc["properties"].values())
    arith = tools["arithmetic"]["inputSchema"]
    assert set(arith["required"]) == {"op", "operands"}
    assert arith["properties"]["operands"]["items"]["type"] == "string"
    assert arith["properties"]["places"]["type"] == "integer"
    assert "places" in tools["arithmetic"]["description"]
    assert "half_up" in tools["arithmetic"]["description"]
    assert "down" in tools["arithmetic"]["description"]
    basis = tools["basis_rollforward"]["inputSchema"]
    assert basis["properties"]["additions"]["items"]["properties"]["amount"]["type"] == "string"
    for side in ("additions", "reductions"):
        items = basis["properties"][side]["items"]
        assert set(items["required"]) == {"date", "label", "amount"}
        assert items["properties"]["date"]["type"] == "string"
    assert "date order" in tools["basis_rollforward"]["description"]
    refund = tools["refund_deadline"]["inputSchema"]
    assert set(refund["required"]) == {
        "filing_date",
        "due_date",
        "extended_due_date",
        "payments",
        "holidays",
        "flags",
    }
    due_note = (
        "the statutory due date (the 15th day of the fourth month), "
        "without extension and not moved by \u00a77503"
    )
    assert due_note in refund["properties"]["due_date"]["description"]
    assert "April 15" in refund["properties"]["due_date"]["description"]
    assert '""' in refund["properties"]["extended_due_date"]["description"]
    refund_text = tools["refund_deadline"]["description"]
    assert "Withholding and estimated tax are deemed paid on due_date whatever their own date" in refund_text
    assert "filed on the \u00a77503 day" in refund_text
    assert "two_year_date later than three_year_date" in refund_text
    assert "\u00a76511(b)(2)(B)" in refund_text
    income = clc["properties"]["taxable_income"]["description"]
    # Final review 2 I2: before 2018, worksheet line 1 is Form 1040 line 41, figured before
    # the personal exemption deduction (1212(b)(2)(B)), not taxable income
    assert income.startswith(
        "Capital Loss Carryover Worksheet line 1: taxable income as figured on the return, "
        "as it would be if a negative amount were allowed; may be negative. "
        "For 2018 and later, the Form 1040 taxable income line (line 15 from 2020 on); "
        "for 2017 and earlier, Form 1040 line 41, before the personal exemption deduction "
        "(\u00a71212(b)(2)(B))"
    )
    assert "before the capital loss deduction" not in income
    assert "worksheet_line4" in tools["capital_loss_carryover"]["description"]


@pytest.mark.parametrize(
    "client_version, expected",
    [
        ("2025-11-25", "2025-11-25"),
        ("2025-06-18", "2025-06-18"),
        ("2024-11-05", "2024-11-05"),
        ("2026-06-01", "2025-11-25"),
        ("latest", "2025-11-25"),
    ],
)
def test_server_protocol_version_negotiation(client_version, expected):
    out, _ = _run([_init(client_version)])
    assert out[0]["result"]["protocolVersion"] == expected


def test_server_ping():
    out, _ = _run([{"jsonrpc": "2.0", "id": 7, "method": "ping"}])
    assert out == [{"jsonrpc": "2.0", "id": 7, "result": {}}]


def test_server_call_add():
    is_error, text = _call_text("arithmetic", {"op": "add", "operands": ["1500.25", "0.75"]})
    assert not is_error
    assert text == (
        'Inputs: {"op":"add","operands":["1500.25","0.75"]}\n'
        'Result: {"result":"1501.00"}'
    )


def test_server_call_other_tools():
    is_error, text = _call_text(
        "basis_rollforward",
        {
            "opening": "100.00",
            "additions": [{"date": "2024-02-01", "label": "contribution", "amount": "50.00"}],
            "reductions": [{"date": "2024-09-01", "label": "distribution", "amount": "20.00"}],
        },
    )
    assert not is_error
    assert 'Result: {"closing":"130.00"}' in text
    is_error, text = _call_text(
        "refund_deadline",
        {
            "filing_date": "2024-04-10",
            "due_date": "2024-04-15",
            "extended_due_date": "",
            "payments": [{"date": "2023-12-31", "kind": "withholding"}],
            "holidays": [],
            "flags": [],
        },
    )
    assert not is_error
    assert '"status":"computed"' in text
    assert '"final_deadline":"2027-04-15"' in text
    is_error, text = _call_text(
        "capital_loss_carryover",
        {
            "taxable_income": "50000",
            "st_net_before_carryover": "0",
            "lt_net_before_carryover": "0",
            "st_carryover_in": "10000",
            "lt_carryover_in": "0",
            "limit": "4000",
        },
    )
    assert not is_error
    assert '"deduction_used":"4000"' in text
    assert '"worksheet_line4":"4000"' in text


def test_server_rejects_json_float():
    out, _ = _run(
        [
            _init(),
            '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"arithmetic",'
            '"arguments":{"op":"add","operands":[1500.25,"1"]}}}',
            _call("arithmetic", {"op": "add", "operands": ["1", "2"]}, msg_id=3),
        ]
    )
    bad = out[1]
    assert "error" in bad or bad["result"].get("isError") is True
    assert "Result:" not in json.dumps(bad)
    assert bad["id"] is None if "error" in bad else True
    assert out[2]["result"]["content"][0]["text"].endswith('Result: {"result":"3"}')


@pytest.mark.parametrize("number", ["1e2", "1.0", "NaN", "Infinity", "-Infinity"])
def test_server_rejects_float_like_numbers(number):
    line = (
        '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"arithmetic",'
        '"arguments":{"op":"add","operands":[%s]}}}' % number
    )
    out, _ = _run([_init(), line])
    assert out[1]["error"]["code"] == -32700
    assert out[1]["id"] is None


def test_server_integer_json_number_is_not_an_amount():
    is_error, text = _call_text("arithmetic", {"op": "add", "operands": [1500]})
    assert is_error
    assert "Result:" not in text


def test_server_unknown_method():
    out, _ = _run([{"jsonrpc": "2.0", "id": 5, "method": "server/discover"}])
    assert out[0]["id"] == 5
    assert out[0]["error"]["code"] == -32601


def test_server_ignores_notifications_and_unknown_notifications():
    out, _ = _run(
        [
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "method": "server/discover"},
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 1}},
            {"jsonrpc": "2.0", "id": 3, "method": "ping"},
        ]
    )
    assert [m["id"] for m in out] == [3]


def test_server_survives_bad_json_lines():
    out, _ = _run(
        [
            "{not json",
            "[1, 2",
            "42",
            "",
            {"jsonrpc": "2.0", "id": 9, "method": "ping"},
        ]
    )
    assert out[0]["error"]["code"] == -32700
    assert out[0]["id"] is None
    assert out[1]["error"]["code"] == -32700
    assert out[2]["error"]["code"] == -32600
    assert out[-1] == {"jsonrpc": "2.0", "id": 9, "result": {}}
    assert len(out) == 4


def test_server_survives_invalid_utf8_and_deep_nesting():
    done = subprocess.run(
        [sys.executable, SERVER],
        input=b"\xff\xfe\n" + b"[" * 100000 + b"\n" + b'{"jsonrpc":"2.0","id":4,"method":"ping"}\n',
        capture_output=True,
        cwd=str(ROOT),
        timeout=20,
    )
    assert done.returncode == 0, done.stderr
    out = [json.loads(line) for line in done.stdout.decode().splitlines()]
    assert out[0]["error"]["code"] == -32700
    assert out[1]["error"]["code"] == -32700
    assert out[2] == {"jsonrpc": "2.0", "id": 4, "result": {}}
    assert b"Traceback" not in done.stderr


@pytest.mark.parametrize(
    "name, arguments",
    [
        ("arithmetic", {}),
        ("arithmetic", {"op": "add"}),
        ("arithmetic", {"op": "add", "operands": ["1"], "extra": "x"}),
        ("arithmetic", {"op": 5, "operands": ["1"]}),
        ("arithmetic", {"op": "add", "operands": "1"}),
        ("arithmetic", {"op": "add", "operands": [None]}),
        ("arithmetic", {"op": "divide", "operands": ["1", "3"], "places": "2", "rounding": "down"}),
        ("arithmetic", {"op": "divide", "operands": ["1", "3"], "places": True, "rounding": "down"}),
        ("arithmetic", {"op": "pow", "operands": ["1", "3"]}),
        ("arithmetic", {"op": "divide", "operands": ["1", "3"]}),
        ("arithmetic", {"op": "divide", "operands": ["1", "0"], "places": 2, "rounding": "down"}),
        ("arithmetic", {"op": "add", "operands": ["1.5.5"]}),
        ("basis_rollforward", {"opening": "1", "additions": [{"label": "x"}], "reductions": []}),
        (
            "basis_rollforward",
            {"opening": "1", "additions": [], "reductions": [{"date": "2024-01-01", "label": "x", "amount": "5"}]},
        ),
        ("basis_rollforward", {"opening": "1", "additions": [], "reductions": [{"label": "x", "amount": "0"}]}),
        ("refund_deadline", {"filing_date": "2024-04-10"}),
        (
            "refund_deadline",
            {
                "filing_date": "2024-08-01",
                "due_date": "2024-10-15",
                "extended_due_date": "",
                "payments": [],
                "holidays": [],
                "flags": [],
            },
        ),
        (
            "refund_deadline",
            {"filing_date": "2024-04-10", "due_date": "2024-04-15", "payments": [], "holidays": [], "flags": []},
        ),
        ("no_such_tool", {}),
    ],
)
def test_server_bad_calls_are_one_line_errors(name, arguments):
    out, done = _run([_init(), _call(name, arguments), {"jsonrpc": "2.0", "id": 3, "method": "ping"}])
    result = out[1]["result"]
    assert result["isError"] is True
    text = result["content"][0]["text"]
    assert text and "\n" not in text
    assert "Traceback" not in text and "Result:" not in text
    assert out[2] == {"jsonrpc": "2.0", "id": 3, "result": {}}
    assert "Traceback" not in done.stderr


def test_server_non_object_arguments_and_bad_params():
    out, _ = _run(
        [
            _init(),
            {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "arithmetic", "arguments": []}},
            {"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "arithmetic"}},
            {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": 5, "arguments": {}}},
            {"jsonrpc": "2.0", "id": 5, "method": "tools/call"},
        ]
    )
    assert out[1]["result"]["isError"] is True
    assert out[2]["result"]["isError"] is True
    assert out[3]["error"]["code"] == -32602
    assert out[4]["error"]["code"] == -32602


def test_server_internal_error_does_not_crash(monkeypatch):
    # Import the server in-process and make a tool raise something unexpected.
    sys.path.insert(0, str(ROOT / "agent" / "tools"))
    try:
        import taxcalc_server
    finally:
        sys.path.pop(0)

    def boom(**_kwargs):
        raise RuntimeError("secret detail")

    monkeypatch.setitem(taxcalc_server.FUNCTIONS, "arithmetic", boom)
    response = taxcalc_server.handle(_call("arithmetic", {"op": "add", "operands": ["1"]}))
    assert response["result"]["isError"] is True
    assert response["result"]["content"][0]["text"] == "internal error"


def test_server_exits_on_eof():
    proc = subprocess.Popen(
        [sys.executable, SERVER],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        cwd=str(ROOT),
    )
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "ping"}) + "\n")
    proc.stdin.flush()
    assert json.loads(proc.stdout.readline())["id"] == 1
    proc.stdin.close()
    assert proc.wait(timeout=5) == 0
    assert proc.stdout.read() == ""
    proc.stdout.close()
    proc.stderr.close()


def test_server_prints_nothing_at_startup():
    done = subprocess.run(
        [sys.executable, SERVER], input="", capture_output=True, text=True, cwd=str(ROOT), timeout=20
    )
    assert done.returncode == 0
    assert done.stdout == ""


def test_server_is_pure():
    source = (ROOT / SERVER).read_text(encoding="utf-8")
    imported = set()
    names = set()
    for node in ast.walk(ast.parse(source)):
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


def test_server_has_no_hardcoded_limits():
    source = (ROOT / SERVER).read_text(encoding="utf-8")
    assert not re.search(r"\b(3000|1500)\b", source)
