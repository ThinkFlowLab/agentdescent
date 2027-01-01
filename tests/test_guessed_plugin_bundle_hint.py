"""init / algorithms run / algorithm_spec / plan name --kind plugin when a
guessed skill_dir target is laid out as a Codex or OpenCode plugin bundle.

``guess_kind`` reads only ``.claude-plugin/`` and ``cordis.patch.yml`` as a
plugin, so a Codex bundle (``skills/`` + ``config.toml``) or an OpenCode bundle
(``skill/`` + ``opencode.json(c)``) is guessed ``skill_dir``, and the #1417 note
points at the skill inside it. Nothing said that ``--kind plugin`` evolves the
bundle itself, while a Claude Code or dsh plugin is guessed ``plugin``.
"""

from __future__ import annotations

import json
import os
from dataclasses import replace

import pytest

from agentdescent import cli
from agentdescent.evolvespec import compose
from tests.test_evolvespec import _dir_spec

SKILL = "---\nname: {name}\ndescription: Use when asked to {name}.\n---\nDo {name}.\n"
HINT = "plugin bundle; to evolve the bundle as a plugin instead"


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


def _skill(root, skills_dir="skills", name="agentdescent"):
    _write(os.path.join(root, skills_dir, name, "SKILL.md"), SKILL.format(name=name))


def _codex_bundle(tmp_path, marker="config.toml"):
    root = str(tmp_path / "codexbundle")
    _skill(root)
    if marker == "config.toml":
        _write(os.path.join(root, "config.toml"), "[mcp_servers]\n")
    else:
        os.makedirs(os.path.join(root, ".codex"), exist_ok=True)
    return root


def _opencode_bundle(tmp_path, marker="opencode.jsonc"):
    root = str(tmp_path / "opencodebundle")
    _skill(root, "skill")
    if marker == ".opencode":
        os.makedirs(os.path.join(root, ".opencode"), exist_ok=True)
    else:
        _write(os.path.join(root, marker), "{}\n")
    return root


def _init(capsys, path, out="s.json", *extra):
    rc = cli.main(["init", path, "--data", "cases.jsonl", "--out", out, *extra])
    return rc, json.loads(open(out).read()), capsys.readouterr().out


def _plan_notes(target, base=None):
    spec = replace(_dir_spec(base or os.path.dirname(target)), target=target)
    return compose(spec).notes


# --- init / algorithms run warn, and keep the guessed kind ------------------


@pytest.mark.parametrize("marker", ["config.toml", ".codex"])
def test_init_codex_bundle_names_kind_plugin(tmp_path, capsys, marker):
    root = _codex_bundle(tmp_path, marker)
    rc, spec, out = _init(capsys, root)
    assert rc == 0
    assert spec["kind"] == "skill_dir"          # the guessed kind stays as it is
    assert "host" not in spec
    assert f"kind='skill_dir': {root} has the layout of a Codex plugin bundle" in out
    assert "--kind plugin" in out and '"host": "codex"' in out


@pytest.mark.parametrize("marker", ["opencode.jsonc", "opencode.json", ".opencode"])
def test_init_opencode_bundle_names_kind_plugin(tmp_path, capsys, marker):
    root = _opencode_bundle(tmp_path, marker)
    rc, spec, out = _init(capsys, root)
    assert rc == 0
    assert spec["kind"] == "skill_dir"
    assert f"kind='skill_dir': {root} has the layout of an OpenCode plugin bundle" in out
    assert '"host": "opencode"' in out


def test_init_json_lists_the_hint(tmp_path, capsys):
    root = _codex_bundle(tmp_path)
    rc = cli.main(["init", root, "--data", "cases.jsonl", "--out", "s.json", "--json"])
    assert rc == 0
    obj = json.loads(capsys.readouterr().out)
    assert any(HINT in w for w in obj.get("warnings", [])), obj


def test_algorithms_run_names_kind_plugin(tmp_path, capsys):
    root = _opencode_bundle(tmp_path)
    _write(str(tmp_path / "cases.jsonl"), '{"prompt": "a", "gold": "a"}\n')
    cli.main(["algorithms", "run", "archive_selection", root, "cases.jsonl",
              "--out", "alg.spec.json"])
    out = capsys.readouterr().out
    assert json.loads(open("alg.spec.json").read())["kind"] == "skill_dir"
    assert "layout of an OpenCode plugin bundle" in out


def test_mcp_algorithm_spec_names_kind_plugin(tmp_path):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _write(str(tmp_path / "cases.jsonl"), '{"prompt": "a", "gold": "a"}\n')
    root = _codex_bundle(tmp_path)
    out = Tools(str(tmp_path / "runs")).algorithm_spec(
        "archive_selection", path=root, cases=str(tmp_path / "cases.jsonl"))
    assert HINT in json.dumps(out), out


# --- plan repeats the hint on the guessed spec -------------------------------


def test_plan_notes_name_kind_plugin(tmp_path):
    for i, (root, host) in enumerate(((_codex_bundle(tmp_path), "Codex"),
                                      (_opencode_bundle(tmp_path), "OpenCode"))):
        base = tmp_path / f"spec{i}"
        base.mkdir()
        notes = _plan_notes(root, str(base))
        assert any(HINT in n and f"layout of a{'n' if host == 'OpenCode' else ''} {host}" in n
                   for n in notes), notes


# --- no hint where the layout is not a Codex / OpenCode bundle ---------------


def test_explicit_kind_gets_no_hint(tmp_path, capsys):
    root = _codex_bundle(tmp_path)
    for kind in ("skill_dir", "plugin"):
        _, spec, out = _init(capsys, root, f"{kind}.json", "--kind", kind)
        assert spec["kind"] == kind
        assert HINT not in out


def test_ambiguous_layout_gets_no_hint(tmp_path, capsys):
    root = _codex_bundle(tmp_path)
    _write(os.path.join(root, "opencode.jsonc"), "{}\n")
    _, spec, out = _init(capsys, root)
    assert spec["kind"] == "skill_dir"
    assert HINT not in out


def test_skills_root_and_grok_bot_scaffold_get_no_hint(tmp_path, capsys):
    skills_root = str(tmp_path / "home" / ".codex" / "skills")
    _skill(skills_root)
    grok = str(tmp_path / "home" / ".agentdescent" / "plugins" / "grok-bot")
    _skill(grok)
    _write(os.path.join(grok, "HOST.md"), "# Grok Bot\n")
    # `skill/` is an OpenCode marker, but with no skill below the root there is
    # no bundle to point at.
    no_skill = str(tmp_path / "lib")
    _write(os.path.join(no_skill, "skill", "notes.md"), "x\n")
    for root in (skills_root, grok, no_skill):
        _, spec, out = _init(capsys, root)
        assert spec["kind"] == "skill_dir"
        assert HINT not in out, root
        if root != no_skill:
            assert not any(HINT in n for n in _plan_notes(root))


def test_claude_code_and_dsh_plugins_still_guessed_plugin(tmp_path, capsys):
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for rel, host in (("integrations/claude-code", "claude_code"),
                      ("integrations/dsh-agentdescent", "dsh")):
        _, spec, out = _init(capsys, os.path.join(repo, rel))
        assert spec["kind"] == "plugin"
        assert spec["host"] == host
        assert HINT not in out
