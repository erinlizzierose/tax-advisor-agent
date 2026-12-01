import subprocess
import sys
from pathlib import Path

import pytest

from install import install

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "install.py"


@pytest.fixture
def source(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    (src / "opencode").mkdir(parents=True)
    (src / "claude" / "hooks").mkdir(parents=True)
    (src / "skills" / "demo").mkdir(parents=True)
    (src / "skills" / "demo" / "SKILL.md").write_text("demo skill\n")
    (src / "core.md").write_text("CORE BODY\n")
    (src / "opencode" / "frontmatter.yaml.tmpl").write_text("description: oc\nresource: 01_STRATEGY/x\n")
    (src / "claude" / "frontmatter.yaml").write_text("name: tax-advisor\n")
    (src / "claude" / "settings.json").write_text('{"hooks": {}}\n')
    (src / "claude" / "hooks" / "guard_paths.py").write_text("print('guard')\n")
    (src / "claude" / "hooks" / "recheck_hook.py").write_text("print('recheck hook')\n")
    (src / "claude" / "hooks" / "mcp_gate.py").write_text("print('gate')\n")
    (src / "claude" / "mcp.json").write_text(
        '{"mcpServers": {"taxcalc": {"type": "stdio", "command": "python3", "args": ["{SERVER}"]}}}\n'
    )
    (src / "opencode" / "plugins").mkdir()
    (src / "opencode" / "plugins" / "recheck.ts").write_text("export const x = 1\n")
    (src / "opencode" / "opencode.json").write_text('{"plugin": []}\n')
    (src / "tools").mkdir()
    for name in ("taxcalc_math", "taxcalc_server", "taxcalc_recheck"):
        (src / "tools" / f"{name}.py").write_text(f"# {name}\n")
    return src


@pytest.fixture
def target(tmp_path: Path) -> Path:
    t = tmp_path / "workspace"
    t.mkdir()
    return t


def test_installs_both_tools(source, target):
    written = install(target, {"opencode", "claude"}, source=source)
    assert (target / ".opencode/agents/tax-advisor.md").is_file()
    assert (target / ".claude/agents/tax-advisor.md").is_file()
    assert (target / ".claude/settings.json").read_text() == '{"hooks": {}}\n'
    assert (target / ".claude/hooks/guard_paths.py").read_text() == "print('guard')\n"
    assert (target / ".claude/skills/demo/SKILL.md").read_text() == "demo skill\n"
    claude = (target / ".claude/agents/tax-advisor.md").read_text()
    assert claude == "---\nname: tax-advisor\n---\n\nCORE BODY\n"
    assert target / ".claude/skills/demo" in written
    assert target / ".opencode/agents/tax-advisor.md" in written


def test_opencode_agent_is_written_without_embedding_the_target_path(source, target):
    install(target, {"opencode"}, source=source)
    text = (target / ".opencode/agents/tax-advisor.md").read_text()
    assert text == "---\ndescription: oc\nresource: 01_STRATEGY/x\n---\n\nCORE BODY\n"
    assert str(target.resolve()) not in text


def test_opencode_template_with_a_root_placeholder_is_rejected(source, target):
    # OpenCode matches edit resources as workspace-relative paths, so absolute {ROOT}
    # rules can never match. A template that still has one must fail, not ship it literally.
    (source / "opencode" / "frontmatter.yaml.tmpl").write_text("description: oc\nresource: {ROOT}/x\n")
    with pytest.raises(ValueError, match="ROOT"):
        install(target, {"opencode", "claude"}, source=source)
    assert not (target / ".opencode").exists() and not (target / ".claude").exists()


def test_refuses_to_overwrite_existing_settings(source, target):
    settings = target / ".claude/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("mine")
    with pytest.raises(FileExistsError) as exc:
        install(target, {"claude"}, source=source)
    assert "settings.json" in str(exc.value)
    assert settings.read_text() == "mine"


def test_nothing_written_when_conflicts_found(source, target):
    (target / ".claude/skills/demo").mkdir(parents=True)
    with pytest.raises(FileExistsError):
        install(target, {"opencode", "claude"}, source=source)
    assert not (target / ".opencode").exists()
    assert not (target / ".claude/agents").exists()
    assert not (target / ".claude/settings.json").exists()
    assert list((target / ".claude/skills/demo").iterdir()) == []


def test_force_overwrites(source, target):
    settings = target / ".claude/settings.json"
    settings.parent.mkdir(parents=True)
    settings.write_text("mine")
    stale = target / ".claude/skills/demo/stale.txt"
    stale.parent.mkdir(parents=True)
    stale.write_text("old")
    other = target / ".claude/skills/other/keep.txt"
    other.parent.mkdir(parents=True)
    other.write_text("keep")
    install(target, {"claude"}, force=True, source=source)
    assert settings.read_text() == '{"hooks": {}}\n'
    assert not stale.exists()
    assert (target / ".claude/skills/demo/SKILL.md").is_file()
    assert other.read_text() == "keep"


def test_opencode_only_still_installs_skills(source, target):
    install(target, {"opencode"}, source=source)
    assert (target / ".claude/skills/demo/SKILL.md").is_file()
    assert (target / ".opencode/agents/tax-advisor.md").is_file()
    assert not (target / ".claude/agents").exists()
    assert not (target / ".claude/settings.json").exists()


def test_claude_only_skips_opencode(source, target):
    install(target, {"claude"}, source=source)
    assert not (target / ".opencode").exists()


TOOL_FILES = [
    ".tax-advisor/taxcalc_math.py",
    ".tax-advisor/taxcalc_server.py",
    ".tax-advisor/taxcalc_recheck.py",
]
CLAUDE_WIRING = [".claude/hooks/recheck_hook.py", ".claude/hooks/mcp_gate.py", ".mcp.json"]
OPENCODE_WIRING = ["opencode.json", ".opencode/plugins/recheck.ts"]


def test_install_writes_calculator_files(source, target):
    written = install(target, {"opencode", "claude"}, source=source)
    for rel in [*TOOL_FILES, *CLAUDE_WIRING, *OPENCODE_WIRING]:
        assert (target / rel).is_file(), rel
        assert target.resolve() / rel in written, rel
    assert (target / ".tax-advisor/taxcalc_math.py").read_text() == "# taxcalc_math\n"
    assert (target / ".claude/hooks/mcp_gate.py").read_text() == "print('gate')\n"
    assert (target / "opencode.json").read_text() == '{"plugin": []}\n'


def test_install_renders_mcp_json_absolute(source, target):
    import json

    install(target, {"claude"}, source=source)
    data = json.loads((target / ".mcp.json").read_text())
    expected = str(target.resolve() / ".tax-advisor" / "taxcalc_server.py")
    assert data["mcpServers"]["taxcalc"]["args"] == [expected]
    assert data["mcpServers"]["taxcalc"]["command"] == "python3"
    assert "{SERVER}" not in (target / ".mcp.json").read_text()


def test_install_mcp_json_escapes_awkward_paths(source, tmp_path):
    import json

    t = tmp_path / "tax 'files' & more"
    t.mkdir()
    install(t, {"claude"}, source=source)
    data = json.loads((t / ".mcp.json").read_text())
    assert data["mcpServers"]["taxcalc"]["args"] == [str(t.resolve() / ".tax-advisor" / "taxcalc_server.py")]


@pytest.mark.parametrize(
    "template",
    [
        '{"mcpServers": {"taxcalc": {"args": []}}}',
        '{"mcpServers": {"taxcalc": {"args": ["{SERVER}", "{SERVER}"]}}}',
        '{"mcpServers": {"taxcalc": {"args": ["a/{SERVER}"]}}}',
    ],
)
def test_install_rejects_mcp_template_without_exactly_one_server_arg(source, target, template):
    (source / "claude" / "mcp.json").write_text(template)
    before = snapshot(target)
    with pytest.raises(ValueError, match="SERVER"):
        install(target, {"claude"}, source=source)
    assert snapshot(target) == before


@pytest.mark.parametrize("rel", ["opencode.json", ".mcp.json"])
def test_install_refuses_existing_root_config_without_force(source, target, rel):
    existing = target / rel
    existing.write_text("mine")
    before = snapshot(target)
    with pytest.raises(FileExistsError, match=rel.replace(".", r"\.")):
        install(target, {"opencode", "claude"}, source=source)
    assert snapshot(target) == before
    install(target, {"opencode", "claude"}, force=True, source=source)
    assert existing.read_text() != "mine"


def test_install_refuses_existing_opencode_json_without_force(source, target):
    (target / "opencode.json").write_text("mine")
    with pytest.raises(FileExistsError) as exc:
        install(target, {"opencode"}, source=source)
    assert "opencode.json" in str(exc.value)
    assert (target / "opencode.json").read_text() == "mine"
    assert not (target / ".opencode").exists()
    assert not (target / ".tax-advisor").exists()


def test_install_claude_only_still_ships_tools(source, target):
    install(target, {"claude"}, source=source)
    for rel in [*TOOL_FILES, *CLAUDE_WIRING]:
        assert (target / rel).is_file(), rel
    for rel in OPENCODE_WIRING:
        assert not (target / rel).exists(), rel


def test_install_opencode_only_ships_tools_and_plugin_not_claude_wiring(source, target):
    install(target, {"opencode"}, source=source)
    for rel in [*TOOL_FILES, *OPENCODE_WIRING]:
        assert (target / rel).is_file(), rel
    for rel in CLAUDE_WIRING:
        assert not (target / rel).exists(), rel


@pytest.mark.parametrize("force", [False, True])
def test_symlinked_tax_advisor_dir_rejected(source, target, outside, force):
    (target / ".tax-advisor").symlink_to(outside)
    before = snapshot(outside)
    with pytest.raises(ValueError, match=r"\.tax-advisor"):
        install(target, {"claude"}, force=force, source=source)
    assert snapshot(outside) == before


@pytest.mark.parametrize(
    "missing",
    [
        "tools/taxcalc_math.py",
        "tools/taxcalc_server.py",
        "tools/taxcalc_recheck.py",
    ],
)
def test_missing_tool_source_changes_nothing(source, target, missing):
    (source / missing).unlink()
    before = snapshot(target)
    with pytest.raises(FileNotFoundError):
        install(target, {"claude"}, source=source)
    assert snapshot(target) == before


def test_missing_skills_raises(source, target):
    (source / "skills" / "demo" / "SKILL.md").unlink()
    (source / "skills" / "demo").rmdir()
    with pytest.raises(FileNotFoundError):
        install(target, {"opencode", "claude"}, source=source)
    assert list(target.iterdir()) == []


def test_missing_skills_dir_raises(source, target):
    import shutil

    shutil.rmtree(source / "skills")
    with pytest.raises(FileNotFoundError):
        install(target, {"claude"}, source=source)


@pytest.mark.parametrize("tools", [set(), {"vim"}, {"claude", "vim"}])
def test_invalid_tools_raise(source, target, tools):
    with pytest.raises(ValueError):
        install(target, tools, source=source)


@pytest.mark.parametrize("bad", ["a*b", 'a"b', "a?b", "a\\b", "a\nb"])
def test_rejects_unsafe_target_names(source, tmp_path, bad):
    t = tmp_path / bad
    t.mkdir()
    with pytest.raises(ValueError):
        install(t, {"opencode"}, source=source)
    assert list(t.iterdir()) == []


def test_cli_invalid_tools_exits_1(target):
    result = subprocess.run(
        [sys.executable, str(SCRIPT), str(target), "--tools", "bogus"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 1
    assert result.stderr.strip()
    assert list(target.iterdir()) == []


def snapshot(root: Path) -> dict[str, tuple]:
    snap = {}
    for p in sorted(root.rglob("*")):
        rel = str(p.relative_to(root))
        if p.is_symlink():
            snap[rel] = ("link", str(p.readlink()))
        elif p.is_dir():
            snap[rel] = ("dir",)
        else:
            snap[rel] = ("file", p.read_bytes())
    return snap


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    out = tmp_path / "outside"
    out.mkdir()
    (out / "sentinel.txt").write_text("keep")
    return out


@pytest.mark.parametrize("force", [False, True])
def test_symlinked_claude_dir_rejected(source, target, outside, force):
    (target / ".claude").symlink_to(outside)
    before = snapshot(outside)
    with pytest.raises(ValueError, match=r"\.claude"):
        install(target, {"opencode", "claude"}, force=force, source=source)
    assert snapshot(outside) == before
    assert not (target / ".opencode").exists()


def test_symlinked_opencode_dir_rejected(source, target, outside):
    (target / ".opencode").symlink_to(outside)
    before = snapshot(outside)
    with pytest.raises(ValueError, match=r"\.opencode"):
        install(target, {"opencode"}, source=source)
    assert snapshot(outside) == before
    assert not (target / ".claude").exists()


def test_force_symlinked_skill_dir_rejected(source, target, outside):
    skills = target / ".claude/skills"
    skills.mkdir(parents=True)
    (skills / "demo").symlink_to(outside)
    before_out = snapshot(outside)
    before = snapshot(target)
    with pytest.raises(ValueError, match="demo"):
        install(target, {"opencode", "claude"}, force=True, source=source)
    assert snapshot(outside) == before_out
    assert snapshot(target) == before


def test_force_symlinked_skills_dir_rejected(source, target, outside):
    (target / ".claude").mkdir()
    (target / ".claude/skills").symlink_to(outside)
    before_out = snapshot(outside)
    with pytest.raises(ValueError, match="skills"):
        install(target, {"opencode"}, force=True, source=source)
    assert snapshot(outside) == before_out
    assert not (target / ".opencode").exists()


@pytest.mark.parametrize("force", [False, True])
def test_symlinked_settings_rejected(source, target, outside, force):
    (target / ".claude").mkdir()
    (target / ".claude/settings.json").symlink_to(outside / "sentinel.txt")
    before_out = snapshot(outside)
    with pytest.raises(ValueError, match=r"settings\.json"):
        install(target, {"claude"}, force=force, source=source)
    assert snapshot(outside) == before_out
    assert (target / ".claude/settings.json").is_symlink()
    assert not (target / ".claude/agents").exists()


@pytest.mark.parametrize(
    "missing",
    ["core.md", "claude/frontmatter.yaml", "claude/settings.json", "claude/hooks/guard_paths.py"],
)
def test_missing_source_asset_changes_nothing(source, target, missing):
    (source / missing).unlink()
    before = snapshot(target)
    with pytest.raises(FileNotFoundError):
        install(target, {"opencode", "claude"}, source=source)
    assert snapshot(target) == before


def test_missing_opencode_template_changes_nothing(source, target):
    (source / "opencode/frontmatter.yaml.tmpl").unlink()
    before = snapshot(target)
    with pytest.raises(FileNotFoundError):
        install(target, {"opencode", "claude"}, source=source)
    assert snapshot(target) == before


def test_source_asset_that_is_a_directory_changes_nothing(source, target):
    (source / "claude/settings.json").unlink()
    (source / "claude/settings.json").mkdir()
    before = snapshot(target)
    with pytest.raises(FileNotFoundError):
        install(target, {"claude"}, source=source)
    assert snapshot(target) == before


@pytest.mark.parametrize("force", [False, True])
def test_file_where_directory_needed_changes_nothing(source, target, force):
    (target / ".claude").write_text("i am a file")
    before = snapshot(target)
    with pytest.raises(ValueError, match=r"\.claude"):
        install(target, {"opencode", "claude"}, force=force, source=source)
    assert snapshot(target) == before


def test_file_at_skills_dir_changes_nothing(source, target):
    (target / ".claude").mkdir()
    (target / ".claude/skills").write_text("file")
    before = snapshot(target)
    with pytest.raises(ValueError, match="skills"):
        install(target, {"opencode"}, force=True, source=source)
    assert snapshot(target) == before


@pytest.mark.parametrize(
    "rel",
    [".opencode/agents/tax-advisor.md", ".claude/settings.json", ".claude/hooks/guard_paths.py"],
)
def test_force_replaces_directory_at_file_path(source, target, rel):
    d = target / rel
    (d / "nested").mkdir(parents=True)
    (d / "nested/x.txt").write_text("x")
    install(target, {"opencode", "claude"}, force=True, source=source)
    assert d.is_file() and not d.is_symlink()
    expected = {
        ".claude/settings.json": '{"hooks": {}}\n',
        ".claude/hooks/guard_paths.py": "print('guard')\n",
    }
    if rel in expected:
        assert d.read_text() == expected[rel]
    else:
        assert d.read_text().endswith("\n---\n\nCORE BODY\n")


def test_force_replaces_file_at_skill_path(source, target):
    skill = target / ".claude/skills/demo"
    skill.parent.mkdir(parents=True)
    skill.write_text("not a dir")
    install(target, {"claude"}, force=True, source=source)
    assert skill.is_dir()
    assert (skill / "SKILL.md").read_text() == "demo skill\n"


def test_file_at_skill_path_conflicts_without_force(source, target):
    skill = target / ".claude/skills/demo"
    skill.parent.mkdir(parents=True)
    skill.write_text("not a dir")
    with pytest.raises(FileExistsError):
        install(target, {"claude"}, source=source)
    assert skill.read_text() == "not a dir"
