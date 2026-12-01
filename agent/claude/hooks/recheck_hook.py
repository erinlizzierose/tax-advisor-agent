#!/usr/bin/env python3
"""Claude Code hook that rechecks every number a write would leave in the workspace.

Usage: recheck_hook.py pre|post, with the hook JSON on stdin.

  pre   (PreToolUse)   Write, Edit and NotebookEdit: check the file as it would be after
                       the change. NotebookEdit is blocked. Other tools are not ours.
  post  (PostToolUse)  Edit and Write: check the file as it is now on disk.

The checker is taxcalc_recheck.py, installed in <workspace>/.tax-advisor/. This file
is installed in <workspace>/.claude/hooks/, so the workspace is two directories up.

Exit code 2 blocks (pre) or reports to the model (post), with the problems on stderr:
a first line "[tax-advisor-recheck] blocked:" and one "- <problem>" line each. Anything
unexpected also exits 2. Exit 0 prints nothing.

Runs on Python 3.8 or later; an older python3 is blocked.
"""

from __future__ import annotations

import sys

if sys.version_info < (3, 8):
    sys.stderr.write("[tax-advisor-recheck] blocked: python3 >= 3.8 required\n")
    sys.exit(2)

sys.dont_write_bytecode = True  # .tax-advisor/ is protected: importing from it must not write __pycache__

import json
from pathlib import Path

MARKER = "[tax-advisor-recheck]"
NOTEBOOK_REASON = "notebooks can't be checked; write markdown instead"


class Blocked(Exception):
    pass


def _text(value, name):
    if not isinstance(value, str):
        raise Blocked(f"tool_input.{name} is missing or not a string")
    return value


def _path(tool_input):
    path = tool_input.get("file_path")
    if not isinstance(path, str) or not path:
        raise Blocked("tool_input.file_path is missing or not a string")
    return path


def _changes(mode, data, Change):
    tool = data.get("tool_name")
    if not isinstance(tool, str):
        raise Blocked("tool_name is missing or not a string")
    if mode == "pre":
        if tool not in ("Write", "Edit", "NotebookEdit"):
            return []
    elif tool not in ("Write", "Edit"):
        return []
    tool_input = data.get("tool_input")
    if not isinstance(tool_input, dict):
        raise Blocked("tool_input is missing or not an object")
    if mode == "post":
        return [Change(path=_path(tool_input), kind="check")]
    if tool == "NotebookEdit":
        raise Blocked(NOTEBOOK_REASON)
    path = _path(tool_input)
    if tool == "Write":
        return [Change(path=path, kind="content", content=_text(tool_input.get("content"), "content"))]
    old = _text(tool_input.get("old_string"), "old_string")
    if not old:
        raise Blocked("tool_input.old_string is empty")
    return [
        Change(
            path=path,
            kind="replace",
            old=old,
            new=_text(tool_input.get("new_string"), "new_string"),
            replace_all=bool(tool_input.get("replace_all", False)),
        )
    ]


def _run(mode):
    if mode not in ("pre", "post"):
        raise Blocked("usage: recheck_hook.py pre|post")
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    except Exception:
        raise Blocked("unreadable hook input") from None
    if not isinstance(data, dict):
        raise Blocked("hook input is not a JSON object")
    root = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(root / ".tax-advisor"))
    try:
        from taxcalc_recheck import Change, recheck
    except Exception as exc:
        raise Blocked(f"cannot load the number checker ({type(exc).__name__})") from None
    changes = _changes(mode, data, Change)
    if not changes:
        return []
    problems = recheck(root, changes)
    if not isinstance(problems, list) or not all(isinstance(p, str) for p in problems):
        raise Blocked("the number checker returned an unusable result")
    return problems


def _report(problems):
    lines = [f"{MARKER} blocked:"]
    lines.extend("- " + " ".join(problem.split()) for problem in problems)
    try:
        sys.stderr.write("\n".join(lines) + "\n")
    except BaseException:
        pass
    return 2


def _fail(reason):
    try:
        sys.stderr.write(f"{MARKER} blocked: {reason}\n")
    except BaseException:
        pass
    return 2


def main():
    try:
        mode = sys.argv[1] if len(sys.argv) == 2 else None
        problems = _run(mode)
    except Blocked as exc:
        return _fail(str(exc))
    except BaseException as exc:
        return _fail(f"internal error ({type(exc).__name__})")
    if not problems:
        return 0
    try:
        return _report(problems)
    except BaseException:
        return 2


if __name__ == "__main__":
    sys.exit(main())
