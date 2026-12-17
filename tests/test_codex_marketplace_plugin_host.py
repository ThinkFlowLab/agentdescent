"""The Claude Code plugin package Codex installs from its marketplace gets host codex (#1437)."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from agentdescent import cli

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HINT = 'Codex reads the same plugin format; set "host": "codex"'


def _write(path, text="x"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "H"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)
    _write(str(tmp_path / "cases.jsonl"), '{"prompt": "a", "gold": "a"}\n')
    return h


def _path_with(tmp_path, monkeypatch, *names):
    bindir = tmp_path / "bin"
    bindir.mkdir(exist_ok=True)
    for f in bindir.iterdir():
        f.unlink()
    for name in names:
        stub = bindir / name
        stub.write_text("#!/bin/sh\nexit 0\n")
        stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir))


def _codex_installed(root):
    """A copy of the shared package where `codex plugin add` puts it."""
    dst = os.path.join(str(root), "plugins", "cache", "agentdescent", "agentdescent", "0.12.1")
    shutil.copytree(os.path.join(REPO, "integrations", "claude-code"), dst)
    return dst


def _init(capsys, path, out):
    rc = cli.main(["init", path, "--data", "cases.jsonl", "--out", out])
    return rc, json.loads(open(out).read()), "".join(capsys.readouterr())


def test_init_codex_installed_plugin_gets_host_codex(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    plugin = _codex_installed(home / ".codex")
    rc, spec, text = _init(capsys, plugin, "codex-plugin.json")
    assert rc == 0
    assert spec["kind"] == "plugin"
    assert spec["host"] == "codex"
    assert "claude" not in text


def test_init_codex_home_installed_plugin_gets_host_codex(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    ch = tmp_path / "custom-codex"
    monkeypatch.setenv("CODEX_HOME", str(ch))
    plugin = _codex_installed(ch)
    _, spec, _ = _init(capsys, plugin, "codex-home.json")
    assert spec["host"] == "codex"


def test_algorithms_run_codex_installed_plugin_gets_host_codex(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    plugin = _codex_installed(home / ".codex")
    cli.main(["algorithms", "run", "archive_selection", plugin, "cases.jsonl",
              "--out", "alg.json"])
    capsys.readouterr()
    assert json.loads(open("alg.json").read())["host"] == "codex"


def test_mcp_algorithm_spec_codex_installed_plugin_gets_host_codex(home, tmp_path, monkeypatch):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _path_with(tmp_path, monkeypatch, "codex")
    plugin = _codex_installed(home / ".codex")
    out = Tools(str(tmp_path / "runs")).algorithm_spec(
        "archive_selection", path=plugin, cases=str(tmp_path / "cases.jsonl"))
    specs = list(_find_specs(out))
    assert specs, json.dumps(out)
    assert specs[0]["host"] == "codex", json.dumps(out)


def _find_specs(obj):
    if isinstance(obj, dict):
        if obj.get("kind") == "plugin" and "host" in obj:
            yield obj
        for v in obj.values():
            yield from _find_specs(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _find_specs(v)
    elif isinstance(obj, str) and obj.endswith(".json") and os.path.isfile(obj):
        try:
            yield from _find_specs(json.loads(open(obj).read()))
        except ValueError:
            pass


def test_claude_code_locations_keep_claude_code(home, tmp_path, monkeypatch):
    _path_with(tmp_path, monkeypatch, "codex")
    src = os.path.join(REPO, "integrations", "claude-code")
    assert cli.detect_plugin_host(src) == ("claude_code", None)
    installed = home / ".agentdescent" / "plugins" / "claude-code"
    shutil.copytree(src, installed)
    assert cli.detect_plugin_host(str(installed)) == ("claude_code", None)
    # A sibling of Codex's plugin directory is not inside it.
    sibling = home / ".codex" / "plugins-other" / "p"
    shutil.copytree(src, sibling)
    assert cli.detect_plugin_host(str(sibling)) == ("claude_code", None)


def test_plan_codex_installed_plugin_does_not_ask_for_claude(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    plugin = _codex_installed(home / ".codex")
    _, spec, _ = _init(capsys, plugin, "codex-plugin.json")
    assert spec["host"] == "codex"
    cli.main(["plan", "codex-plugin.json"])
    text = "".join(capsys.readouterr())
    assert "needs `claude`" not in text


def _claude_code_spec(tmp_path, target):
    spec = cli.starter_spec(target, kind="plugin", data="cases.jsonl")
    spec["host"] = "claude_code"
    out = str(tmp_path / "cc.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(spec, fh)
    return out


def test_init_warning_names_codex_when_only_codex_is_on_path(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    src = os.path.join(REPO, "integrations", "claude-code")
    _, spec, text = _init(capsys, src, "cc.json")
    assert spec["host"] == "claude_code"
    assert "needs `claude`" in text and HINT in text


def test_plan_refusal_names_codex_when_only_codex_is_on_path(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    out = _claude_code_spec(tmp_path, os.path.join(REPO, "integrations", "claude-code"))
    rc = cli.main(["plan", out])
    text = "".join(capsys.readouterr())
    assert rc != 0
    assert "needs `claude`" in text and HINT in text


def test_refusal_does_not_name_codex_without_codex(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch)
    out = _claude_code_spec(tmp_path, os.path.join(REPO, "integrations", "claude-code"))
    cli.main(["plan", out])
    text = "".join(capsys.readouterr())
    assert "needs `claude`" in text and HINT not in text


def test_refusal_for_other_hosts_does_not_name_codex(home, tmp_path, monkeypatch, capsys):
    _path_with(tmp_path, monkeypatch, "codex")
    spec = cli.starter_spec(os.path.join(REPO, "integrations", "claude-code"),
                            kind="plugin", data="cases.jsonl")
    spec["host"] = "dsh"
    out = str(tmp_path / "dsh.json")
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(spec, fh)
    cli.main(["plan", out])
    text = "".join(capsys.readouterr())
    assert HINT not in text
