"""init / algorithms run / algorithm_spec / plan point a skill_dir target at the
skills that sit below its root (#1417).

A host skills root that holds only the installed ``agentdescent`` skill, a host
root, and the Grok Bot scaffold have no root ``SKILL.md`` and fewer than two
``*/SKILL.md`` children, so they are guessed ``skill_dir``. ``init`` used to
write that spec without a word, and ``plan`` only noted ``missing-skill-md`` /
"fix the frontmatter" -- a frontmatter that does not exist.
"""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli
from dataclasses import replace

from agentdescent.evolvespec import EvolveSpec, compose
from agentdescent import skillspec
from tests.test_evolvespec import _dir_spec

SKILL = "---\nname: {name}\ndescription: Use when asked to {name}.\n---\nDo {name}.\n"
OLD_NOTE = "fix the frontmatter"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _write(path, text):
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _skill(folder, name):
    _write(os.path.join(folder, "SKILL.md"), SKILL.format(name=name))


def _skills_root(tmp_path):
    """A host skills root holding only the installed agentdescent skill."""
    root = str(tmp_path / "home" / ".codex" / "skills")
    _skill(os.path.join(root, "agentdescent"), "agentdescent")
    return root


def _grok_bot_scaffold(tmp_path):
    root = str(tmp_path / "home" / ".agentdescent" / "plugins" / "grok-bot")
    _skill(os.path.join(root, "skills", "agentdescent"), "agentdescent")
    _write(os.path.join(root, "HOST.md"), "# Grok Bot\n")
    _write(os.path.join(root, "mcp.example.json"), "{}\n")
    return root


def _opencode_host_root(tmp_path):
    root = str(tmp_path / "home" / ".config" / "opencode")
    _skill(os.path.join(root, "skill", "agentdescent"), "agentdescent")
    _write(os.path.join(root, "opencode.jsonc"), "{}\n")
    return root


def _multi_skill_host_root(tmp_path):
    """A host root such as this repository's .claude (skills/fix-issue, review-pr)."""
    root = str(tmp_path / "repo" / ".claude")
    for name in ("fix-issue", "review-pr"):
        _skill(os.path.join(root, "skills", name), name)
    return root


def _plain(tmp_path):
    root = str(tmp_path / "plain")
    _write(os.path.join(root, "readme.md"), "nothing here\n")
    _write(os.path.join(root, "docs", "notes.md"), "nor here\n")
    return root


def _init(capsys, path, out="s.json"):
    rc = cli.main(["init", path, "--data", "cases.jsonl", "--out", out])
    return rc, json.loads(open(out).read()), capsys.readouterr().out


def _plan_notes(target):
    spec = replace(_dir_spec(os.path.dirname(target)), target=target)
    return spec, compose(spec).notes


# --- the helper ------------------------------------------------------------


def test_nested_skill_folders_reads_the_layouts_hosts_leave():
    assert skillspec.nested_skill_folders(["agentdescent/SKILL.md", "x.md"]) == ["agentdescent"]
    assert skillspec.nested_skill_folders(["skills/agentdescent/SKILL.md", "HOST.md"]) == [
        "skills/agentdescent"]
    assert skillspec.nested_skill_folders(["skill/agentdescent/SKILL.md"]) == [
        "skill/agentdescent"]
    assert skillspec.nested_skill_folders(["skills/b/SKILL.md", "skills/a/SKILL.md"]) == [
        "skills/a", "skills/b"]
    # A root SKILL.md is a skill: whatever sits below it is its own content.
    assert skillspec.nested_skill_folders(["SKILL.md", "examples/a/SKILL.md"]) == []
    # Deeper, or under another directory name, is not one of these layouts.
    assert skillspec.nested_skill_folders(["a/b/SKILL.md", "docs/skills/a/SKILL.md"]) == []
    assert skillspec.nested_skill_folders([]) == []


def test_nested_skill_note_names_the_directory_to_point_at():
    one = skillspec.nested_skill_note("gb", ["skills/agentdescent"])
    assert "point target at gb/skills/agentdescent" in one
    many = skillspec.nested_skill_note(".claude/", ["skills/fix-issue", "skills/review-pr"])
    assert "point target at .claude/skills with kind: skill_library" in many


# --- init / algorithms run / algorithm_spec warn ---------------------------


@pytest.mark.parametrize("build, folder", [
    (_skills_root, "agentdescent"),
    (_grok_bot_scaffold, "skills/agentdescent"),
    (_opencode_host_root, "skill/agentdescent"),
])
def test_init_warns_and_names_the_single_skill(tmp_path, capsys, build, folder):
    root = build(tmp_path)
    rc, spec, out = _init(capsys, root)
    assert rc == 0
    assert spec["kind"] == "skill_dir"          # the guessed kind stays as it is
    assert f"warning: kind='skill_dir': {root} has no SKILL.md at its root" in out
    assert f"holds a skill at {folder}/" in out
    assert f"point target at {root}/{folder}" in out


def test_init_on_a_multi_skill_host_root_names_the_skills_dir(tmp_path, capsys):
    root = _multi_skill_host_root(tmp_path)
    rc, spec, out = _init(capsys, root)
    assert rc == 0
    assert spec["kind"] == "skill_dir"
    assert "holds 2 skills under skills/ (skills/fix-issue/, skills/review-pr/)" in out
    assert f"point target at {root}/skills with kind: skill_library" in out


def test_init_on_a_plain_directory_does_not_warn(tmp_path, capsys):
    rc, spec, out = _init(capsys, _plain(tmp_path))
    assert rc == 0 and spec["kind"] == "skill_dir"
    assert "no SKILL.md at its root" not in out


def test_init_on_the_skill_itself_does_not_warn(tmp_path, capsys):
    root = os.path.join(_grok_bot_scaffold(tmp_path), "skills", "agentdescent")
    rc, spec, out = _init(capsys, root)
    assert rc == 0 and spec["kind"] == "skill_dir"
    assert "no SKILL.md at its root" not in out


def test_algorithms_run_warns(tmp_path, capsys):
    root = _grok_bot_scaffold(tmp_path)
    _write("cases.jsonl", "".join(
        json.dumps({"prompt": f"q{i}", "gold": "a"}) + "\n" for i in range(4)))
    cli.main(["algorithms", "run", "archive_selection", root, "cases.jsonl",
              "--out", "alg.json"])
    out = capsys.readouterr().out
    assert json.loads(open("alg.json").read())["kind"] == "skill_dir"
    assert f"point target at {root}/skills/agentdescent" in out


def test_mcp_algorithm_spec_warns(tmp_path):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    root = _skills_root(tmp_path)
    _write(str(tmp_path / "cases.jsonl"), "".join(
        json.dumps({"prompt": f"q{i}", "gold": "a"}) + "\n" for i in range(4)))
    out = Tools(str(tmp_path / "runs")).algorithm_spec(
        "archive_selection", path=root, cases=str(tmp_path / "cases.jsonl"))
    warnings = out.get("warnings") or []
    assert any(f"point target at {root}/agentdescent" in w for w in warnings), out


# --- plan's note -----------------------------------------------------------


@pytest.mark.parametrize("build, folder", [
    (_skills_root, "agentdescent"),
    (_grok_bot_scaffold, "skills/agentdescent"),
    (_opencode_host_root, "skill/agentdescent"),
])
def test_plan_note_names_the_single_skill_instead_of_the_frontmatter(
        tmp_path, build, folder):
    root = build(tmp_path)
    spec, notes = _plan_notes(root)
    assert spec.kind == "skill_dir"
    hit = [n for n in notes if "no SKILL.md at its root" in n]
    assert len(hit) == 1, notes
    assert f"point target at {root}/{folder}" in hit[0]
    assert not any(OLD_NOTE in n for n in notes)


def test_plan_note_on_a_multi_skill_host_root_names_the_skills_dir(tmp_path):
    root = _multi_skill_host_root(tmp_path)
    _, notes = _plan_notes(root)
    hit = [n for n in notes if "no SKILL.md at its root" in n]
    assert len(hit) == 1, notes
    assert f"point target at {root}/skills with kind: skill_library" in hit[0]
    assert not any(OLD_NOTE in n for n in notes)


def test_plan_note_for_a_plain_directory_is_unchanged(tmp_path):
    _, notes = _plan_notes(_plain(tmp_path))
    assert any("missing-skill-md" in n and OLD_NOTE in n for n in notes)
    assert not any("no SKILL.md at its root" in n for n in notes)
