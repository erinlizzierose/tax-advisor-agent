#!/usr/bin/env python3
"""Claude Code PreToolUse gate for MCP tools (fail closed).

Only the four calculator tools may run; every other mcp__ tool is blocked.
Exit code 2 blocks the tool call; 0 allows it. Unreadable input also exits 2.

Runs on Python 3.8 or later; an older python3 is blocked.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 8):
    sys.stderr.write("[tax-advisor-mcp-gate] blocked: python3 >= 3.8 required\n")
    sys.exit(2)

import json

MARKER = "[tax-advisor-mcp-gate]"
ALLOWED = frozenset(
    {
        "mcp__taxcalc__arithmetic",
        "mcp__taxcalc__capital_loss_carryover",
        "mcp__taxcalc__basis_rollforward",
        "mcp__taxcalc__refund_deadline",
    }
)


def _block(reason: str) -> int:
    try:
        print(f"{MARKER} blocked: {reason}", file=sys.stderr)
    except BaseException:
        pass
    return 2


def main() -> int:
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
        if not isinstance(data, dict) or "tool_name" not in data:
            return _block("unreadable hook input")
        name = data["tool_name"]
        if isinstance(name, str) and name in ALLOWED:
            return 0
        shown = " ".join(name.split()) if isinstance(name, str) else json.dumps(name)
        return _block(f"{shown} is not an allowed calculator tool")
    except BaseException:
        return _block("unreadable hook input")


if __name__ == "__main__":
    sys.exit(main())
