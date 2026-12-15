"""apply --install-to refuses a kind=plugin run instead of writing the bundle into a skills root (#1429)."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from agentdescent import cli

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OFFLINE = {"agent": {"ref": "agentdescent.demo:offline_agent"},
           "reflect": {"ref": "agentdescent.demo:offline_reflector", "call": False}}

_HOSTS = {
    "opencode": (".config", "opencode", "skill"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "dsh": (".dsh", "skills"),
}


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    # The plugin host check needs the host binary, and CI has none.
    bindir = tmp_path / "bin"
    bindir.mkdir()
    for name in ("codex", "opencode", "claude", "dsh"):
        stub = bindir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    monkeypatch.chdir(tmp_path)


def _run(capsys, *args):
    rc = cli.main([*args])
    cap = capsys.readouterr()
    out = cap.out
    return rc, json.loads(out) if out.strip().startswith("{") else out, cap.err


def _cases(tmp_path):
    path = tmp_path / "cases.jsonl"
    rows = [{"prompt": "What is the total?", "gold": "3",
             "fixtures": {"data.csv": "id,amount\n1,1\n2,2\n"}}] * 6
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def _plugin_run(tmp_path, capsys, host="codex"):
    home = tmp_path / "H"
    rc, _, err = _run(capsys, "install", host, "--home", str(home))
    assert rc == 0, err
    target = {"codex": home / ".codex", "opencode": home / ".config" / "opencode"}[host]
    spec = dict(kind="plugin", target=str(target), host=host,
                data={"path": _cases(tmp_path), "prompt": "prompt", "gold": "gold"},
                score="contains", evolve={"rounds": 1, "n_workers": 1, "seed": 0},
                **OFFLINE)
    path = tmp_path / f"{host}-plugin.json"
    path.write_text(json.dumps(spec))
    rc, _, err = _run(capsys, "evolve", str(path), "--max-calls", "4")
    assert rc == 0, err
    runs = sorted(os.listdir(tmp_path / "ad-home" / "runs"))
    return target, runs[-1]


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_plugin_run_install_to_host_is_refused_and_writes_nothing(tmp_path, capsys, host):
    _, rid = _plugin_run(tmp_path, capsys)
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])
    for extra in ([], ["--dry-run"]):
        rc, out, err = _run(capsys, "apply", rid, "--install-to", host, "--home", str(home),
                            "--json", *extra)
        assert rc == 2
        assert "kind=plugin bundle" in out["error"]
        assert f"agentdescent apply {rid}`" in out["error"]
        assert "--to <plugin dir>" in out["error"]
        assert not root.exists()
        assert not home.exists()


def test_plugin_run_install_to_path_is_refused(tmp_path, capsys):
    _, rid = _plugin_run(tmp_path, capsys)
    dest = tmp_path / "manual-skills"
    rc, out, _ = _run(capsys, "apply", rid, "--install-to", str(dest), "--json")
    assert rc == 2
    assert "kind=plugin bundle" in out["error"]
    assert not dest.exists()


def test_plugin_run_install_to_grok_bot_is_refused_not_listed_as_user_skill(tmp_path, capsys):
    _, rid = _plugin_run(tmp_path, capsys)
    rc, out, err = _run(capsys, "apply", rid, "--install-to", "grok-bot",
                        "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    assert "kind=plugin bundle" in out["error"]
    assert "as a user skill" not in out["error"] + err
    assert "config.toml" not in out["error"]


def test_plugin_run_plain_apply_and_to_still_work(tmp_path, capsys):
    target, rid = _plugin_run(tmp_path, capsys)
    rc, out, err = _run(capsys, "apply", rid, "--dry-run")
    assert rc == 0, err
    assert out["dest"] == str(target)
    copy = tmp_path / "bundle-copy"
    rc, out, err = _run(capsys, "apply", rid, "--to", str(copy))
    assert rc == 0, err
    assert (copy / "skills" / "agentdescent" / "SKILL.md").is_file()


def test_skill_dir_run_install_to_is_unchanged(tmp_path, capsys):
    d = tmp_path / "sd"
    rc, _, err = _run(capsys, "demo", "--dir", str(d), "--json")
    assert rc == 0, err
    runs = sorted(os.listdir(tmp_path / "ad-home" / "runs"))
    home = tmp_path / "h"
    rc, out, err = _run(capsys, "apply", runs[-1], "--install-to", "codex",
                        "--home", str(home), "--dry-run")
    assert rc == 0, err
    assert out["dest"] == str(home / ".codex" / "skills" / "csv-total")


def test_mcp_plugin_install_to_is_refused(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, rid = _plugin_run(tmp_path, capsys)
    home = tmp_path / "h"
    for host in ("codex", "grok-bot"):
        out = Tools().apply(rid, install_to=host, home=str(home), dry_run=True)
        assert "error" in out, out
        assert "kind=plugin bundle" in out["error"]
        assert "install_to" in out["error"] and "to=<plugin dir>" in out["error"]
        assert "--install-to" not in out["error"]
    assert not home.exists()
