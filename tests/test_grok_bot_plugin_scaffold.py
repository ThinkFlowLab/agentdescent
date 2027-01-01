"""A Grok Bot scaffold targeted as a plugin gets a Grok Bot-specific refusal (#1442)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from agentdescent import cli, integrations
from agentdescent.evolvespec import EvolveSpec, SpecError, compose
from agentdescent.mcp import Tools


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    home = tmp_path / "H"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "adh"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR",
                "AGENTDESCENT_GROK_BOT_SKILLS", "AGENTDESCENT_SURFACE_WRITE_DIRS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("dsh", "pnpm", "codex", "opencode", "claude"):
        stub = bindir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))


@pytest.fixture
def scaffold(tmp_path):
    home = tmp_path / "gb-home"
    integrations.install("grok-bot", home=str(home))
    return home / ".agentdescent" / "plugins" / "grok-bot"


@pytest.fixture
def cases(tmp_path):
    data = tmp_path / "cases.jsonl"
    data.write_text("".join(json.dumps({"prompt": f"{i}+{i}", "gold": str(2 * i)}) + "\n"
                            for i in range(12)))
    return str(data)


MODEL = ["--agent", "codex", "--model", "test-model", "--base-url", "https://example.invalid/v1"]


def assert_refusal(text, skill):
    assert "Grok Bot" in text, text
    assert "no headless" in text and "plugin" in text, text
    assert "skill_dir" in text, text
    assert str(skill) in text, text
    for bad in ("dsh", "package.json", "ERR_PNPM_NO_PKG_MANIFEST"):
        assert bad not in text, text


def make_spec(tmp_path, target, cases, host="dsh", kind="plugin"):
    spec = {"kind": kind, "target": str(target),
            "data": {"path": cases, "prompt": "prompt", "gold": "gold"},
            "score": "contains", "agent": {"ref": "codex"},
            "reflect": {"ref": "agentdescent.demo:offline_reflector", "call": False},
            "evolve": {"rounds": 1, "n_workers": 1}}
    if host is not None:
        spec["host"] = host
    path = tmp_path / "existing.json"
    path.write_text(json.dumps(spec))
    return spec, str(path)


def no_runs(tmp_path):
    root = tmp_path / "adh"
    return not root.exists() or not list(root.rglob("status.json"))


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("existing", [False, True])
def test_init_refuses_grok_bot_plugin(tmp_path, scaffold, cases, capsys, as_json, existing):
    out = tmp_path / "spec.json"
    if existing:
        out.write_text("previous contents\n")
    capsys.readouterr()
    args = ["init", str(scaffold), "--kind", "plugin", "--data", cases,
            "--out", str(out), *MODEL]
    rc = cli.main(args + (["--json"] if as_json else []))
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert rc == 2, text
    assert_refusal(text, scaffold / "skills" / "agentdescent")
    assert "--kind skill_dir" in text
    assert "apply --to <dir>" in text
    if as_json:
        assert json.loads(captured.out)["ok"] is False
    if existing:
        assert out.read_text() == "previous contents\n"
    else:
        assert not out.exists()
    assert not list(tmp_path.glob("spec.json.bak*"))


@pytest.mark.parametrize("as_json", [False, True])
def test_algorithms_run_refuses_grok_bot_plugin(tmp_path, scaffold, cases, capsys, as_json):
    out = tmp_path / "alg.json"
    capsys.readouterr()
    args = ["algorithms", "run", "archive_selection", str(scaffold), cases,
            "--kind", "plugin", "--out", str(out), *MODEL]
    rc = cli.main(args + (["--json"] if as_json else []))
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert rc != 0, text
    assert_refusal(text, scaffold / "skills" / "agentdescent")
    assert not out.exists()


def test_mcp_algorithm_spec_refuses_grok_bot_plugin(tmp_path, scaffold, cases):
    out = tmp_path / "mcp.json"
    result = Tools().algorithm_spec(
        "archive_selection", str(scaffold), cases=cases, kind="plugin",
        agent="codex", model="test-model", base_url="https://example.invalid/v1",
        out=str(out))
    assert result["ok"] is False, result
    assert_refusal(json.dumps(result), scaffold / "skills" / "agentdescent")
    assert not out.exists()


def test_direct_starter_spec_refuses_grok_bot_plugin(scaffold, cases):
    with pytest.raises(ValueError) as exc:
        cli.starter_spec(str(scaffold), kind="plugin", data=cases, agent="codex")
    assert_refusal(str(exc.value), scaffold / "skills" / "agentdescent")


@pytest.mark.parametrize("command", [
    ["plan"], ["plan", "--json"], ["plan", "--probe", "--json"],
    ["plan", "--baseline-sample", "1", "--json"],
    ["evolve", "--json"], ["evolve", "--detach", "--json"],
])
def test_saved_plugin_spec_refused_before_running(tmp_path, scaffold, cases, capsys,
                                                  monkeypatch, command):
    _, path = make_spec(tmp_path, scaffold, cases)

    def unexpected(*args, **kwargs):
        raise AssertionError("a refused scaffold must not probe a model")

    monkeypatch.setattr(cli, "_probe_if_asked", unexpected)
    capsys.readouterr()
    rc = cli.main([command[0], path, *command[1:]])
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert rc == 2, text
    assert_refusal(text, scaffold / "skills" / "agentdescent")
    assert no_runs(tmp_path)


@pytest.mark.parametrize("host", [None, "dsh", "grok-bot", "codex", "claude_code", "opencode"])
def test_mcp_plan_and_start_refuse_saved_plugin_spec(tmp_path, scaffold, cases, host):
    spec, _ = make_spec(tmp_path, scaffold, cases, host=host)
    with pytest.raises(SpecError) as exc:
        compose(EvolveSpec.from_dict(spec))
    assert_refusal(str(exc.value), scaffold / "skills" / "agentdescent")
    tools = Tools()
    planned = tools.plan(spec, probe=True)
    started = tools.start(spec)
    for result in (planned, started):
        assert result["ok"] is False, result
        assert_refusal(json.dumps(result), scaffold / "skills" / "agentdescent")
    assert no_runs(tmp_path)


@pytest.mark.parametrize("names", [["custom"], ["agentdescent", "custom"], []])
def test_hint_points_at_skills_present_in_copied_scaffold(tmp_path, scaffold, cases, names):
    copied = tmp_path / "copied scaffold"
    shutil.copytree(scaffold, copied)
    original = (copied / "skills" / "agentdescent" / "SKILL.md").read_text()
    shutil.rmtree(copied / "skills")
    (copied / "skills").mkdir()
    for name in names:
        folder = copied / "skills" / name
        folder.mkdir()
        (folder / "SKILL.md").write_text(original)
    spec, _ = make_spec(tmp_path, str(copied) + "/", cases)
    result = Tools().plan(spec)
    assert result["ok"] is False, result
    for name in names or ["agentdescent"]:
        assert_refusal(result["error"], copied / "skills" / name)


def test_relative_and_home_paths_are_recognized(tmp_path, scaffold, cases):
    home_copy = Path(os.environ["HOME"]) / "scaffold"
    shutil.copytree(scaffold, home_copy)
    for target in (os.path.relpath(scaffold, tmp_path), "~/scaffold"):
        result = cli.algorithms_run_payload(
            "archive_selection", target, kind="Plugin", cases=cases, agent="codex",
            out=str(tmp_path / "unused.json"))
        assert result["ok"] is False, result
        assert_refusal(result["error"], os.path.join(target, "skills", "agentdescent"))


def test_nested_skill_can_still_be_evolved(tmp_path, scaffold, cases, capsys):
    skill = scaffold / "skills" / "agentdescent"
    out = tmp_path / "skill.json"
    assert cli.main(["init", str(skill), "--kind", "skill_dir", "--data", cases,
                     "--out", str(out), *MODEL]) == 0
    written = json.loads(out.read_text())
    assert written["kind"] == "skill_dir"
    assert "host" not in written
    assert cli.main(["plan", str(out), "--json"]) == 0, capsys.readouterr()
    # The scaffold root can also be used with its guessed kind, as before.
    root_out = tmp_path / "root.json"
    assert cli.main(["init", str(scaffold), "--data", cases,
                     "--out", str(root_out), *MODEL]) == 0
    assert json.loads(root_out.read_text())["kind"] == "skill_dir"


@pytest.mark.parametrize("marker", [None, "HOST.md", "mcp.example.json"])
def test_partial_markers_keep_unknown_plugin_behavior(tmp_path, cases, marker):
    root = tmp_path / "unknown"
    root.mkdir()
    if marker:
        (root / marker).write_text("{}")
    spec = cli.starter_spec(str(root), kind="plugin", data=cases, agent="codex")
    assert spec["host"] == "dsh"
    assert "no host layout marker found" in cli.detect_plugin_host(str(root))[1]


def test_directory_named_like_a_marker_is_not_a_scaffold(tmp_path, cases):
    root = tmp_path / "unknown"
    (root / "HOST.md").mkdir(parents=True)
    (root / "mcp.example.json").write_text("{}")
    assert cli.starter_spec(str(root), kind="plugin", data=cases, agent="codex")["host"] == "dsh"


@pytest.mark.parametrize("markers,host", [
    ([".claude-plugin/plugin.json"], "claude_code"),
    (["cordis.patch.yml", "package.json"], "dsh"),
    (["config.toml"], "codex"),
    (["opencode.jsonc"], "opencode"),
])
def test_supported_plugin_layouts_keep_working(tmp_path, cases, markers, host):
    root = tmp_path / "other-plugin"
    root.mkdir()
    (root / "README.md").write_text("# plugin")
    for extra in (False, True):
        for name in markers:
            p = root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("{}")
        if extra:
            (root / "HOST.md").write_text("# notes")
            (root / "mcp.example.json").write_text("{}")
        assert cli.starter_spec(str(root), kind="plugin", data=cases,
                                agent="codex")["host"] == host
        spec, _ = make_spec(tmp_path, root, cases, host=host)
        result = Tools().plan(spec)
        assert result["ok"] is True, result
