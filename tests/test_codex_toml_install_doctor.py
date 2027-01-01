"""Codex install/doctor TOML validation for inline mcp_servers tables (#1450)."""

import io
import json
import os
import shutil
import subprocess
import sys
from contextlib import redirect_stdout

import pytest

from agentdescent import cli
from agentdescent import integrations
from agentdescent.integrations import host_status, install


@pytest.mark.parametrize(
    "initial",
    [
        'mcp_servers = { other = { command = "echo", args = ["hi"] } }\n',
        "mcp_servers = {}\n",
    ],
)
def test_install_codex_refuses_inline_mcp_servers_without_mutating_files(tmp_path, initial):
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(parents=True)
    cfg = codex_dir / "config.toml"
    cfg.write_text(initial, encoding="utf-8")

    lines = install("codex", home=str(tmp_path))
    assert any(line.startswith("FAILED:") for line in lines), lines
    assert cfg.read_text(encoding="utf-8") == initial
    assert not (codex_dir / "skills" / "agentdescent" / "SKILL.md").exists()
    assert not (codex_dir / "prompts").exists()

    proc = subprocess.run(
        [sys.executable, "-m", "agentdescent.cli", "install", "codex",
         "--home", str(tmp_path), "--json"],
        capture_output=True, text=True,
    )
    assert proc.returncode == 1, proc.stderr
    payload = json.loads(proc.stdout)
    assert payload["ok"] is False
    assert any(line.startswith("FAILED:") for line in payload["lines"])
    assert cfg.read_text(encoding="utf-8") == initial

    codex_bin = shutil.which("codex")
    if codex_bin:
        check = subprocess.run(
            [codex_bin, "mcp", "list"],
            env={**os.environ, "CODEX_HOME": str(codex_dir)},
            capture_output=True, text=True,
        )
        assert check.returncode == 0, check.stderr


def test_install_codex_keeps_inline_mcp_servers_when_agentdescent_already_present(tmp_path):
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(parents=True)
    cfg = codex_dir / "config.toml"
    initial = 'mcp_servers = { agentdescent = { command = "agentdescent", args = ["mcp"] } }\n'
    cfg.write_text(initial, encoding="utf-8")

    lines = install("codex", home=str(tmp_path))
    assert not any(line.startswith("FAILED:") for line in lines), lines
    assert any("already present" in line for line in lines), lines
    assert cfg.read_text(encoding="utf-8") == initial
    assert (codex_dir / "skills" / "agentdescent" / "SKILL.md").exists()

    info = host_status("codex", home=str(tmp_path))
    assert (info["state"], info["skill"], info["mcp"]) == ("ok", "ok", "ok"), info


def test_install_codex_appends_cleanly_after_dotted_mcp_servers_key(tmp_path):
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(parents=True)
    cfg = codex_dir / "config.toml"
    cfg.write_text('mcp_servers.other = { command = "echo", args = ["hi"] }\n', encoding="utf-8")

    lines = install("codex", home=str(tmp_path))
    assert not any(line.startswith("FAILED:") for line in lines), lines
    data, err = integrations._parse_toml(cfg.read_text(encoding="utf-8"))
    assert err is None and data is not None
    assert "other" in data["mcp_servers"] and "agentdescent" in data["mcp_servers"]

    info = host_status("codex", home=str(tmp_path))
    assert (info["state"], info["skill"], info["mcp"]) == ("ok", "ok", "ok"), info


@pytest.mark.parametrize(
    "corrupt_toml",
    [
        'mcp_servers = { other = { command = "echo", args = ["hi"] } }\n\n'
        '[mcp_servers.agentdescent]\ncommand = "agentdescent"\nargs = ["mcp"]\n',
        "broken = [\n",
    ],
)
@pytest.mark.parametrize("with_skill", [True, False])
def test_doctor_flags_invalid_codex_config_toml_and_exits_1(tmp_path, monkeypatch, corrupt_toml, with_skill):
    monkeypatch.setattr(cli, "mcp_unavailable", lambda: None)
    if with_skill:
        install("codex", home=str(tmp_path))
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(parents=True, exist_ok=True)
    cfg = codex_dir / "config.toml"
    cfg.write_text(corrupt_toml, encoding="utf-8")

    # install also refuses cleanly without modifying the broken file
    lines = install("codex", home=str(tmp_path))
    assert any(line.startswith("FAILED:") for line in lines), lines
    assert cfg.read_text(encoding="utf-8") == corrupt_toml

    info = host_status("codex", home=str(tmp_path))
    assert info["mcp"] == "broken"
    assert info["state"] == "partial"
    assert "invalid TOML" in info.get("mcp_error", "")

    buf = io.StringIO()
    with redirect_stdout(buf):
        rc = cli.main(["doctor", "--home", str(tmp_path)])
    out = buf.getvalue()
    assert rc == 1, out
    assert "invalid TOML" in out
    assert "deleted interpreter" not in out

    buf_json = io.StringIO()
    with redirect_stdout(buf_json):
        rc_json = cli.main(["doctor", "--home", str(tmp_path), "--json"])
    assert rc_json == 1
    rep = json.loads(buf_json.getvalue())
    assert rep["hosts"]["codex"]["mcp"] == "broken"
    assert any("invalid TOML" in p for p in rep["problems"])


def test_python39_fallback_catches_inline_mcp_servers_conflict(tmp_path, monkeypatch):
    monkeypatch.setattr(integrations, "_parse_toml", lambda _text: (None, None))
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir(parents=True)
    cfg = codex_dir / "config.toml"
    initial = 'mcp_servers = { other = { command = "echo", args = ["hi"] } }\n'
    cfg.write_text(initial, encoding="utf-8")

    lines = install("codex", home=str(tmp_path))
    assert any(line.startswith("FAILED:") for line in lines), lines
    assert cfg.read_text(encoding="utf-8") == initial

    corrupt = initial + '\n[mcp_servers.agentdescent]\ncommand = "agentdescent"\nargs = ["mcp"]\n'
    cfg.write_text(corrupt, encoding="utf-8")
    info = host_status("codex", home=str(tmp_path))
    assert info["mcp"] == "broken"
    assert "invalid TOML" in info.get("mcp_error", "")
