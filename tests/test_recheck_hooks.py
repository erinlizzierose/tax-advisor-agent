import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "agent" / "tools"
HOOKS = ROOT / "agent" / "claude" / "hooks"

ALLOWED = [
    "mcp__taxcalc__arithmetic",
    "mcp__taxcalc__capital_loss_carryover",
    "mcp__taxcalc__basis_rollforward",
    "mcp__taxcalc__refund_deadline",
]
GATE_MARKER = "[tax-advisor-mcp-gate] blocked:"
RECHECK_MARKER = "[tax-advisor-recheck] blocked:"
STATE = "CURRENT_STATE.md"
WRONG = "The refund is $1,234.00 this year.\n"
CLEAN = "Nothing computed yet.\n"


@pytest.fixture
def ws(tmp_path):
    """An installed-layout workspace: tools in .tax-advisor/, hooks in .claude/hooks/."""
    tools = tmp_path / ".tax-advisor"
    tools.mkdir()
    for src in TOOLS.glob("*.py"):
        shutil.copy(src, tools / src.name)
    hooks = tmp_path / ".claude" / "hooks"
    hooks.mkdir(parents=True)
    for name in ("recheck_hook.py", "mcp_gate.py"):
        shutil.copy(HOOKS / name, hooks / name)
    return tmp_path


def run_hook(ws, name, payload, *args, raw=None):
    stdin = raw if raw is not None else json.dumps(payload)
    return subprocess.run(
        [sys.executable, str(ws / ".claude" / "hooks" / name), *args],
        input=stdin,
        capture_output=True,
        text=True,
        timeout=60,
    )


def gate(ws, tool_name):
    return run_hook(ws, "mcp_gate.py", {"tool_name": tool_name, "tool_input": {}})


def write(path, content):
    return {"tool_name": "Write", "tool_input": {"file_path": str(path), "content": content}}


# --- mcp_gate ---------------------------------------------------------------------


@pytest.mark.parametrize("name", ALLOWED)
def test_mcp_gate_allows_exact_names(ws, name):
    result = gate(ws, name)
    assert result.returncode == 0 and result.stderr == ""


def test_mcp_gate_blocks_other_server(ws):
    result = gate(ws, "mcp__rogue__add")
    assert result.returncode == 2
    assert result.stderr.startswith(GATE_MARKER)
    assert "mcp__rogue__add is not an allowed calculator tool" in result.stderr


@pytest.mark.parametrize(
    "name",
    [
        "mcp__taxcalc__arithmetic_x",
        "mcp__taxcalc_x__arithmetic",
        "mcp__taxcalc__arithmetic ",
        "MCP__taxcalc__arithmetic",
        "",
        None,
        7,
        ["mcp__taxcalc__arithmetic"],
    ],
)
def test_mcp_gate_blocks_prefix_trick(ws, name):
    result = gate(ws, name)
    assert result.returncode == 2
    assert result.stderr.startswith(GATE_MARKER)


@pytest.mark.parametrize("raw", ["", "not json", "[]", "null", '{"tool_input": {}}'])
def test_mcp_gate_blocks_unreadable_input(ws, raw):
    result = run_hook(ws, "mcp_gate.py", None, raw=raw)
    assert result.returncode == 2
    assert result.stderr.startswith(GATE_MARKER)


# --- recheck_hook -----------------------------------------------------------------


def test_recheck_hook_pre_blocks_wrong_number(ws):
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, WRONG), "pre")
    assert result.returncode == 2
    lines = result.stderr.splitlines()
    assert lines[0] == RECHECK_MARKER
    assert len(lines) >= 2 and all(ln.startswith("- ") for ln in lines[1:])
    assert "$1,234.00" in result.stderr
    assert result.stdout == ""


def test_recheck_hook_pre_allows_clean_write(ws):
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, CLEAN), "pre")
    assert result.returncode == 0
    assert result.stdout == "" and result.stderr == ""


def test_recheck_hook_pre_edit_replaces(ws):
    (ws / STATE).write_text("Nothing computed yet.\n", encoding="utf-8")
    edit = {
        "tool_name": "Edit",
        "tool_input": {"file_path": str(ws / STATE), "old_string": "Nothing", "new_string": "$1,234.00 is"},
    }
    result = run_hook(ws, "recheck_hook.py", edit, "pre")
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)
    edit["tool_input"]["new_string"] = "Little"
    assert run_hook(ws, "recheck_hook.py", edit, "pre").returncode == 0


def test_recheck_hook_pre_edit_replace_all_is_passed_on(ws):
    (ws / STATE).write_text("a a\n", encoding="utf-8")
    edit = {"tool_name": "Edit", "tool_input": {"file_path": str(ws / STATE), "old_string": "a", "new_string": "b"}}
    assert run_hook(ws, "recheck_hook.py", edit, "pre").returncode == 2  # two matches, replace_all unset
    edit["tool_input"]["replace_all"] = True
    assert run_hook(ws, "recheck_hook.py", edit, "pre").returncode == 0


def test_recheck_hook_pre_blocks_notebooks(ws):
    payload = {"tool_name": "NotebookEdit", "tool_input": {"notebook_path": str(ws / "x.ipynb"), "new_source": "1"}}
    result = run_hook(ws, "recheck_hook.py", payload, "pre")
    assert result.returncode == 2
    assert result.stderr.startswith(RECHECK_MARKER)
    assert "notebooks can't be checked; write markdown instead" in result.stderr


def test_recheck_hook_ignores_other_tools(ws):
    payload = {"tool_name": "Read", "tool_input": {"file_path": str(ws / STATE)}}
    for mode in ("pre", "post"):
        result = run_hook(ws, "recheck_hook.py", payload, mode)
        assert result.returncode == 0 and result.stderr == ""


def test_recheck_hook_post_reports(ws):
    (ws / STATE).write_text(WRONG, encoding="utf-8")
    payload = {"tool_name": "Edit", "tool_input": {"file_path": str(ws / STATE)}}
    result = run_hook(ws, "recheck_hook.py", payload, "post")
    assert result.returncode == 2
    assert result.stderr.splitlines()[0] == RECHECK_MARKER
    assert "$1,234.00" in result.stderr
    (ws / STATE).write_text(CLEAN, encoding="utf-8")
    clean = run_hook(ws, "recheck_hook.py", payload, "post")
    assert clean.returncode == 0 and clean.stderr == "" and clean.stdout == ""


def test_recheck_hook_missing_module_blocks(ws):
    shutil.rmtree(ws / ".tax-advisor")
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, CLEAN), "pre")
    assert result.returncode == 2
    assert result.stderr.startswith(RECHECK_MARKER)


@pytest.mark.parametrize("mode", [None, "bogus"])
def test_recheck_hook_bad_mode_blocks(ws, mode):
    args = () if mode is None else (mode,)
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, CLEAN), *args)
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)


@pytest.mark.parametrize(
    "payload",
    [
        {"tool_name": "Write", "tool_input": {"file_path": "x.md"}},
        {"tool_name": "Write", "tool_input": {"content": "x"}},
        {"tool_name": "Write", "tool_input": {"file_path": "", "content": "x"}},
        {"tool_name": "Write", "tool_input": {"file_path": 3, "content": "x"}},
        {"tool_name": "Write", "tool_input": {"file_path": "x.md", "content": 3}},
        {"tool_name": "Edit", "tool_input": {"file_path": "x.md", "old_string": "a"}},
        {"tool_name": "Edit", "tool_input": {"file_path": "x.md", "old_string": "", "new_string": "b"}},
        {"tool_name": "Write", "tool_input": []},
        {"tool_name": "Write"},
        {"tool_input": {}},
        [],
    ],
)
def test_recheck_hook_pre_blocks_malformed_input(ws, payload):
    result = run_hook(ws, "recheck_hook.py", payload, "pre")
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)


@pytest.mark.parametrize("raw", ["", "not json", "null"])
@pytest.mark.parametrize("mode", ["pre", "post"])
def test_recheck_hook_unreadable_stdin_blocks(ws, mode, raw):
    result = run_hook(ws, "recheck_hook.py", None, mode, raw=raw)
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)


def test_recheck_hook_non_list_result_blocks(ws):
    (ws / ".tax-advisor" / "taxcalc_recheck.py").write_text(
        "class Change:\n    def __init__(self, **kw):\n        pass\n\n\ndef recheck(root, changes):\n    return None\n",
        encoding="utf-8",
    )
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, CLEAN), "pre")
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)


def test_recheck_hook_exception_blocks(ws):
    (ws / ".tax-advisor" / "taxcalc_recheck.py").write_text(
        "class Change:\n    def __init__(self, **kw):\n        pass\n\n\ndef recheck(root, changes):\n    raise RuntimeError('boom')\n",
        encoding="utf-8",
    )
    result = run_hook(ws, "recheck_hook.py", write(ws / STATE, CLEAN), "pre")
    assert result.returncode == 2 and result.stderr.startswith(RECHECK_MARKER)


# --- OpenCode plugin and MCP config (static: no node runtime needed) ---------------

OPENCODE = ROOT / "agent" / "opencode"
PLUGIN = OPENCODE / "plugins" / "recheck.ts"


def plugin_text():
    return PLUGIN.read_text(encoding="utf-8")


def test_opencode_plugin_contract():
    text = plugin_text()
    assert "export default" in text
    assert 'id: "tax-advisor-recheck"' in text
    assert "async setup(ctx" in text
    # Acts only for the tax-advisor agent, only on an `ask` edit.
    assert 'event.agent !== "tax-advisor"' in text
    assert 'event.action !== "edit"' in text
    assert 'event.effect !== "ask"' in text
    assert 'permission.hook("evaluate"' in text
    assert 'tool.hook("execute.after"' in text
    assert "execute.after" in text
    assert '"completed"' in text
    # How the recheck is run.
    assert "spawnSync" in text
    assert '"python3"' in text
    assert ".tax-advisor/taxcalc_recheck.py" in text
    assert "timeout: 20000" in text
    assert "ctx.location.directory" in text
    assert '"check"' in text and '"diff"' in text and '"delete"' in text
    # Fail closed: a catch that denies, a marker the agent sees, and never a left-over ask.
    assert "[tax-advisor-recheck] blocked:" in text
    assert "recheck could not run; ask the user" in text
    assert "fix these first:" in text
    assert "no change details to check" in text
    catches = re.findall(r"catch\b[^{]*\{([^}]*)\}", text)
    assert catches and all('"deny"' in body for body in catches if "effect" in body)
    assert '"allow"' in text and '"deny"' in text
    # The patch-header pattern is the harness's PATCH_FILE.
    assert r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$" in text
    # No imports except node: modules.
    specs = re.findall(r"^\s*import\b[^\n]*?from\s+[\"']([^\"']+)[\"']", text, re.M)
    bare = re.findall(r"^\s*import\s+[\"']([^\"']+)[\"']", text, re.M)
    assert specs and all(s.startswith("node:") for s in specs + bare)
    assert "require(" not in text and "import(" not in text


def test_opencode_plugin_denies_incomplete_change_details():
    text = plugin_text()
    assert "could not read the change details for " in text
    assert "; ask the user" in text
    assert "unreadable" in text and "event.resources" in text
    # Every files[] entry becomes a change or the write is denied; resources must be covered.
    assert "touched.has(relative(root, resource))" in text


DRIVER = """
import { pathToFileURL } from "node:url"
const [pluginPath, root, scenarios] = process.argv.slice(2)
const plugin = (await import(pathToFileURL(pluginPath).href)).default
const hooks = {}
await plugin.setup({
  location: { directory: root },
  permission: { hook: async (name, fn) => { hooks["p:" + name] = fn } },
  tool: { hook: async (name, fn) => { hooks["t:" + name] = fn } },
})
const out = []
for (const scenario of JSON.parse(scenarios)) {
  const event = { agent: "tax-advisor", action: "edit", effect: "ask", sessionID: "s1", ...scenario }
  hooks["p:evaluate"](event)
  out.push({ effect: event.effect, message: event.message ?? null })
}
console.log(JSON.stringify(out))
"""

ADDED = "Index: x\n===\n--- x\n+++ x\n@@ -0,0 +1 @@\n+Nothing computed.\n"


def run_plugin(ws, tmp_path, scenarios):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    probe = tmp_path / "probe.ts"
    probe.write_text("const x: number = 1\nconsole.log(x)\n", encoding="utf-8")
    ok = subprocess.run([node, "--experimental-strip-types", str(probe)], capture_output=True, text=True, timeout=60)
    if ok.returncode != 0 or ok.stdout.strip() != "1":
        pytest.skip("this node cannot strip TypeScript types")
    plugins = ws / ".opencode" / "plugins"
    plugins.mkdir(parents=True, exist_ok=True)
    shutil.copy(PLUGIN, plugins / "recheck.ts")
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER, encoding="utf-8")
    result = subprocess.run(
        [node, "--experimental-strip-types", str(driver), str(plugins / "recheck.ts"), str(ws), json.dumps(scenarios)],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout.strip().splitlines()[-1])


def entry(file, patch=ADDED, **extra):
    item = {"file": file, "status": "added"}
    if patch is not None:
        item["patch"] = patch
    item.update(extra)
    return item


def test_opencode_plugin_denies_partial_or_mismatched_details(ws, tmp_path):
    a, b, c = "00_CONTROL/a.md", "00_CONTROL/b.md", "00_CONTROL/c.md"
    scenarios = [
        # 0: control, one complete entry covering its resource: allowed
        {"resources": [a], "metadata": {"files": [entry(a)]}},
        # 1: second entry has no patch
        {"resources": [a, b], "metadata": {"files": [entry(a), entry(b, patch=None)]}},
        # 2: second entry has no file name
        {"resources": [a], "metadata": {"files": [entry(a), {"status": "added", "patch": ADDED}]}},
        # 3: second entry is not an object
        {"resources": [a], "metadata": {"files": [entry(a), None]}},
        # 4: a resource that no entry covers
        {"resources": [a, c], "metadata": {"files": [entry(a)]}},
        # 5: absolute resource that is the same file: allowed
        {"resources": [str(ws / a)], "metadata": {"files": [entry(a)]}},
        # 6: filepath fallback with an uncovered resource
        {"resources": [a, c], "metadata": {"filepath": a, "diff": ADDED}},
    ]
    results = run_plugin(ws, tmp_path, scenarios)
    assert results[0]["effect"] == "allow", results[0]
    for index in (1, 2, 3, 4, 6):
        assert results[index]["effect"] == "deny", (index, results[index])
        assert results[index]["message"].startswith(RECHECK_MARKER + "\n- could not read the change details for "), results[index]
        assert results[index]["message"].endswith("; ask the user")
    assert results[1]["message"].endswith("for " + b + "; ask the user")
    assert results[2]["message"].endswith("for a file; ask the user")
    assert results[4]["message"].endswith("for " + c + "; ask the user")
    assert results[5]["effect"] == "allow", results[5]


def test_opencode_plugin_denies_missing_or_unusable_resources(ws, tmp_path):
    a, b = "00_CONTROL/a.md", "00_CONTROL/b.md"
    scenarios = [
        # 0: control: allowed
        {"resources": [a], "metadata": {"files": [entry(a)]}},
        # 1: no resources key
        {"metadata": {"files": [entry(a)]}},
        # 2: empty resources while there are changes
        {"resources": [], "metadata": {"files": [entry(a)]}},
        # 3: resources is a string, not a list
        {"resources": a, "metadata": {"files": [entry(a)]}},
        # 4: a non-string resource
        {"resources": [a, 7], "metadata": {"files": [entry(a)]}},
        # 5: filepath/diff fallback with no resources
        {"metadata": {"filepath": a, "diff": ADDED}},
        # 6: files is an object holding a bad change, plus a clean filepath/diff
        {"resources": [a], "metadata": {"files": {"0": entry(b, patch="garbage")}, "filepath": a, "diff": ADDED}},
        # 7: files is null, plus a clean filepath/diff
        {"resources": [a], "metadata": {"files": None, "filepath": a, "diff": ADDED}},
        # 8: a move with no resources
        {"metadata": {"files": [entry(b, status="moved")]}},
    ]
    results = run_plugin(ws, tmp_path, scenarios)
    assert results[0]["effect"] == "allow", results[0]
    for index in range(1, len(scenarios)):
        assert results[index]["effect"] == "deny", (index, results[index])
        assert results[index]["message"].startswith(RECHECK_MARKER + "\n- "), (index, results[index])
        assert results[index]["message"].endswith("; ask the user"), (index, results[index])


def test_opencode_plugin_pattern_matches_the_harness():
    harness = (ROOT / "evals" / "harness" / "events.py").read_text(encoding="utf-8")
    assert r'PATCH_FILE = re.compile(r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$", re.M)' in harness
    assert r"^\*\*\* (?:Add File|Update File|Delete File|Move to): (.+?)\s*$" in plugin_text()


def test_opencode_json_mcp():
    config = json.loads((OPENCODE / "opencode.json").read_text(encoding="utf-8"))
    assert config == {
        "$schema": "https://opencode.ai/config.json",
        "mcp": {
            "servers": {
                "taxcalc": {
                    "type": "local",
                    "command": ["python3", ".tax-advisor/taxcalc_server.py"],
                    "codemode": False,
                }
            }
        },
    }
    assert config["mcp"]["servers"]["taxcalc"]["codemode"] is False
    assert list(config["mcp"]["servers"]) == ["taxcalc"]


def test_hooks_have_python38_guard():
    for name in ("recheck_hook.py", "mcp_gate.py"):
        text = (HOOKS / name).read_text(encoding="utf-8")
        assert "sys.version_info < (3, 8)" in text, name


# --- no Python cache files in the protected workspace folders ----------------------


def _bytecode_env():
    env = os.environ.copy()
    env.pop("PYTHONDONTWRITEBYTECODE", None)
    return env


def _caches(ws):
    return sorted(str(p.relative_to(ws)) for folder in (".tax-advisor", ".claude") for p in (ws / folder).rglob("__pycache__"))


def test_recheck_hook_writes_no_pycache(ws):
    result = subprocess.run(
        [sys.executable, str(ws / ".claude" / "hooks" / "recheck_hook.py"), "pre"],
        input=json.dumps(write(ws / STATE, CLEAN)),
        capture_output=True,
        text=True,
        timeout=60,
        env=_bytecode_env(),
    )
    assert result.returncode == 0, result.stderr
    assert _caches(ws) == []


def test_recheck_cli_writes_no_pycache(ws):
    request = {"root": str(ws), "changes": [{"path": STATE, "kind": "content", "content": CLEAN}]}
    result = subprocess.run(
        [sys.executable, str(ws / ".tax-advisor" / "taxcalc_recheck.py")],
        input=json.dumps(request),
        capture_output=True,
        text=True,
        timeout=60,
        env=_bytecode_env(),
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["ok"] is True
    assert _caches(ws) == []


def test_taxcalc_server_writes_no_pycache(ws):
    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "arithmetic", "arguments": {"op": "add", "operands": ["1", "2"]}},
        },
    ]
    result = subprocess.run(
        [sys.executable, str(ws / ".tax-advisor" / "taxcalc_server.py")],
        input="".join(json.dumps(m) + "\n" for m in messages),
        capture_output=True,
        text=True,
        timeout=60,
        env=_bytecode_env(),
    )
    assert result.returncode == 0, result.stderr
    replies = [json.loads(line) for line in result.stdout.splitlines()]
    assert len(replies) == 2 and not replies[1]["result"].get("isError", False)
    assert _caches(ws) == []
