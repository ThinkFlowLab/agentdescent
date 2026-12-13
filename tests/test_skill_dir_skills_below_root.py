"""A skill_dir target whose skills sit below its root is named as such.

``guess_kind`` leaves a directory with no root ``SKILL.md`` and fewer than two
``*/SKILL.md`` children as ``skill_dir``. A host skills root that holds only
the installed ``agentdescent`` skill, a host root (``.codex``, the OpenCode
config dir, ``.claude``) or the Grok Bot scaffold (``skills/agentdescent``)
therefore becomes a ``skill_dir`` target. ``plan`` said ``ok`` and only noted
that the tree is not a valid Agent Skill, telling the user to fix a
frontmatter that is not there, and ``init`` said nothing.
"""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli
from agentdescent.evolvespec import compose, load_spec

SKILL = "---\nname: {name}\ndescription: demo\n---\nDo it.\n"


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def _skill(path, name):
    _write(os.path.join(path, "SKILL.md"), SKILL.format(name=name))


def _cases(tmp_path):
    rows = [{"prompt": f"q{i}", "gold": f"a{i}"} for i in range(8)]
    path = str(tmp_path / "cases.jsonl")
    _write(path, "\n".join(json.dumps(r) for r in rows) + "\n")
    return path


def _plan_notes(tmp_path, target, kind="skill_dir"):
    out = str(tmp_path / "s.json")
    cli.write_starter_spec(target, kind=kind, data=_cases(tmp_path), out=out,
                           agent="codex")
    spec = load_spec(out)
    spec.agent = {"ref": "agentdescent.demo:offline_agent"}
    return compose(spec).notes


def _grok_bot_scaffold(tmp_path):
    root = str(tmp_path / "grok-bot")
    _skill(os.path.join(root, "skills", "agentdescent"), "agentdescent")
    _write(os.path.join(root, "HOST.md"), "# scaffold\n")
    _write(os.path.join(root, "mcp.example.json"), "{}\n")
    return root


def test_plan_names_the_skill_under_a_skills_root(tmp_path):
    root = str(tmp_path / "skills")
    _skill(os.path.join(root, "agentdescent"), "agentdescent")
    notes = _plan_notes(tmp_path, root)
    hit = [n for n in notes if "holds a skill below it" in n]
    assert hit, notes
    assert os.path.join(root, "agentdescent") in hit[0]
    assert not any("fix the frontmatter" in n for n in notes)


def test_plan_names_the_skill_in_the_grok_bot_scaffold(tmp_path):
    root = _grok_bot_scaffold(tmp_path)
    notes = _plan_notes(tmp_path, root)
    hit = [n for n in notes if "holds a skill below it" in n]
    assert hit, notes
    assert "'skills/agentdescent'" in hit[0]
    assert os.path.join(root, "skills", "agentdescent") in hit[0]


def test_plan_on_a_host_root_with_two_skills_points_at_the_library(tmp_path):
    root = str(tmp_path / ".claude")
    _skill(os.path.join(root, "skills", "alpha"), "alpha")
    _skill(os.path.join(root, "skills", "beta"), "beta")
    notes = _plan_notes(tmp_path, root)
    hit = [n for n in notes if "holds skills below it" in n]
    assert hit, notes
    assert os.path.join(root, "skills") in hit[0]
    assert "skill_library" in hit[0]


def test_plan_keeps_the_frontmatter_note_without_nested_skills(tmp_path):
    root = str(tmp_path / "plain")
    _write(os.path.join(root, "rules.md"), "COLUMN: id\n")
    notes = _plan_notes(tmp_path, root)
    assert any("missing-skill-md" in n and "fix the frontmatter" in n for n in notes)
    assert not any("below it" in n for n in notes)


def test_plan_of_a_valid_skill_has_no_such_note(tmp_path):
    root = str(tmp_path / "agentdescent")
    _skill(root, "agentdescent")
    _skill(os.path.join(root, "skills", "helper"), "helper")
    notes = _plan_notes(tmp_path, root)
    assert not any("below it" in n for n in notes)


def test_init_warns_about_a_skills_root_with_one_skill(tmp_path, capsys):
    root = str(tmp_path / "skills")
    _skill(os.path.join(root, "agentdescent"), "agentdescent")
    rc = cli.main(["init", root, "--data", _cases(tmp_path), "--out", "s.json"])
    cap = capsys.readouterr()
    assert rc == 0
    assert json.loads(open("s.json").read())["kind"] == "skill_dir"
    assert "holds a skill below it ('agentdescent')" in cap.out + cap.err
    assert os.path.join(root, "agentdescent") in cap.out + cap.err


def test_init_json_lists_the_warning_for_the_grok_bot_scaffold(tmp_path, capsys):
    root = _grok_bot_scaffold(tmp_path)
    rc = cli.main(["init", root, "--out", "s.json", "--json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert any("holds a skill below it ('skills/agentdescent')" in w
               for w in payload["warnings"])


def test_algorithms_run_warns_about_the_grok_bot_scaffold(tmp_path, capsys):
    root = _grok_bot_scaffold(tmp_path)
    cli.main(["algorithms", "run", "archive_selection", root, _cases(tmp_path),
              "--out", "s.json"])
    cap = capsys.readouterr()
    assert "holds a skill below it ('skills/agentdescent')" in cap.out + cap.err


def test_init_on_a_real_skill_does_not_warn(tmp_path, capsys):
    root = str(tmp_path / "agentdescent")
    _skill(root, "agentdescent")
    cli.main(["init", root, "--out", "s.json"])
    cap = capsys.readouterr()
    assert "below it" not in cap.out + cap.err
