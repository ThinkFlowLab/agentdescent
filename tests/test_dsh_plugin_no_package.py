"""A dsh plugin target without package.json is refused before any run (#1432)."""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli
from agentdescent.mcp import Tools


def _cases(tmp_path, n=12):
    data = tmp_path / "cases.jsonl"
    data.write_text("".join(json.dumps({"prompt": f"{i}+{i}", "gold": str(2 * i)}) + "\n"
                            for i in range(n)))
    return str(data)


def _stub_bins(tmp_path, monkeypatch):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for name in ("dsh", "pnpm", "codex", "opencode", "claude"):
        stub = bindir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.setenv("HOME", str(tmp_path / "H"))
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "adh"))
    (tmp_path / "H").mkdir(exist_ok=True)


def _dsh_home(tmp_path):
    """The harness home `install dsh` writes: cordis patch + skills, no package.json."""
    home = tmp_path / "dsh-home"
    (home / "skills" / "agentdescent").mkdir(parents=True)
    (home / "cordis.patch.yml").write_text("- insert: []\n")
    (home / "skills" / "agentdescent" / "SKILL.md").write_text(
        "---\nname: agentdescent\ndescription: d\n---\n# A\n")
    (home / "skills" / "agentdescent" / "hooks.json").write_text("{}\n")
    return home


def _spec(tmp_path, target, host, name="spec.json"):
    spec = {"kind": "plugin", "host": host, "target": str(target),
            "data": {"path": _cases(tmp_path), "prompt": "prompt", "gold": "gold"},
            "score": "contains", "agent": {"ref": host if host != "claude_code" else "claude_code"},
            "reflect": {"ref": "agentdescent.demo:offline_reflector", "call": False},
            "evolve": {"rounds": 2, "n_workers": 1, "seed": 0}}
    path = tmp_path / name
    path.write_text(json.dumps(spec))
    return spec, str(path)


def _runs(tmp_path):
    root = tmp_path / "adh"
    if not root.exists():
        return []
    return [p for p in root.rglob("status.json")]


def test_plan_refuses_dsh_home_without_package_json(tmp_path, monkeypatch, capsys):
    _stub_bins(tmp_path, monkeypatch)
    home = _dsh_home(tmp_path)
    _, spec = _spec(tmp_path, home, "dsh")
    assert cli.main(["plan", spec]) == 2
    out, err = capsys.readouterr()
    text = out + err
    assert "package.json" in text
    assert "integrations/dsh-agentdescent" in text
    assert "kind: skill_dir" in text
    assert os.path.join(str(home), "skills", "agentdescent") in text
    assert _runs(tmp_path) == []


def test_evolve_refuses_dsh_home_without_package_json(tmp_path, monkeypatch, capsys):
    _stub_bins(tmp_path, monkeypatch)
    home = _dsh_home(tmp_path)
    _, spec = _spec(tmp_path, home, "dsh")
    assert cli.main(["evolve", spec]) == 2
    out, err = capsys.readouterr()
    assert "package.json" in out + err
    assert _runs(tmp_path) == []


def test_mcp_plan_and_start_refuse_dsh_home(tmp_path, monkeypatch):
    _stub_bins(tmp_path, monkeypatch)
    home = _dsh_home(tmp_path)
    spec, _ = _spec(tmp_path, home, "dsh")
    tools = Tools()
    planned = tools.plan(spec)
    assert planned["ok"] is False
    assert "package.json" in planned["error"]
    assert "integrations/dsh-agentdescent" in planned["error"]
    started = tools.start(spec)
    assert started["ok"] is False
    assert "package.json" in started["error"]
    assert _runs(tmp_path) == []


def test_init_warns_for_dsh_home(tmp_path, monkeypatch, capsys):
    _stub_bins(tmp_path, monkeypatch)
    home = _dsh_home(tmp_path)
    out_spec = tmp_path / "dsh.json"
    rc = cli.main(["init", str(home), "--kind", "plugin", "--data", _cases(tmp_path),
                   "--out", str(out_spec)])
    assert rc == 0
    written = json.loads(out_spec.read_text())
    assert written["host"] == "dsh"
    text = "".join(capsys.readouterr())
    assert "package.json" in text
    assert "integrations/dsh-agentdescent" in text
    assert "kind: skill_dir" in text


def test_dsh_plugin_package_with_package_json_still_plans(tmp_path, monkeypatch, capsys):
    _stub_bins(tmp_path, monkeypatch)
    pkg = tmp_path / "dsh-plugin"
    pkg.mkdir()
    (pkg / "package.json").write_text(json.dumps({"name": "p", "dsh": {}}) + "\n")
    (pkg / "cordis.patch.yml").write_text("- insert: []\n")
    _, spec = _spec(tmp_path, pkg, "dsh")
    assert cli.main(["plan", spec]) == 0
    text = "".join(capsys.readouterr())
    assert "integrations/dsh-agentdescent" not in text


@pytest.mark.parametrize("host,marker", [("codex", "config.toml"), ("opencode", "opencode.jsonc"),
                                         ("claude_code", ".claude-plugin")])
def test_other_plugin_hosts_without_package_json_unchanged(tmp_path, monkeypatch, capsys, host, marker):
    _stub_bins(tmp_path, monkeypatch)
    target = tmp_path / host
    target.mkdir()
    if marker == ".claude-plugin":
        (target / marker).mkdir()
        (target / marker / "plugin.json").write_text('{"name": "p"}\n')
    else:
        (target / marker).write_text("{}\n")
    (target / "README.md").write_text("# p\n")
    _, spec = _spec(tmp_path, target, host)
    rc = cli.main(["plan", spec])
    text = "".join(capsys.readouterr())
    assert "integrations/dsh-agentdescent" not in text
    assert rc == 0, text
