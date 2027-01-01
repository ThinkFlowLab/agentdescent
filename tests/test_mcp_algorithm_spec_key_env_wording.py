"""MCP algorithm_spec missing-key warnings name tools, not CLI (#1329)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.mcp import Tools, _mcp_gate_wording

from tests.test_mcp_algorithm_spec import _FLAGS
from tests.test_mcp_algorithm_spec_agent_wording import (
    _path_has,
    _skill_and_cases,
)
from tests.test_mcp_algorithm_spec_placeholder_wording import _clear_provider_keys

_SUFFIX = (
    "Export a provider key (`agentdescent doctor` lists the ones it knows), "
    "or pass `--key-env NAME` for one that is set"
)


def test_mcp_gate_wording_rewrites_missing_key_suffix():
    rewritten = _mcp_gate_wording(
        "`reflect` is `openai_compatible` and OPENAI_API_KEY is not set, "
        "so every call would fail and the run would learn nothing. " + _SUFFIX
    )
    assert "call `doctor`" in rewritten
    assert "re-call algorithm_spec with `key_env`" in rewritten
    assert "agentdescent doctor" not in rewritten
    assert "--key-env" not in rewritten
    assert "`openai_compatible`" in rewritten
    assert "OPENAI_API_KEY" in rewritten


def test_mcp_algorithm_spec_missing_key_warning_names_doctor_and_key_env(
        tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    _path_has(monkeypatch, "opencode")
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    skill, cases = _skill_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "evoskill", str(skill), str(cases), **_FLAGS,
    )
    assert r.get("ok") is True, r
    warns = " ".join(w for w in (r.get("warnings") or []) if isinstance(w, str))
    assert "doctor" in warns, (r, warns)
    assert "key_env" in warns
    assert "agentdescent doctor" not in warns
    assert "--key-env" not in warns


def test_cli_init_still_names_doctor_and_key_env_when_key_missing(
        tmp_path, capsys, monkeypatch):
    _clear_provider_keys(monkeypatch)
    _path_has(monkeypatch, "opencode")
    skill, _ = _skill_and_cases(tmp_path)
    rc = cli.main([
        "--json", "init", str(skill), "--algorithm", "evoskill",
        "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
        "--out", str(tmp_path / "cli.spec.json"),
    ])
    assert rc == 0
    text = json.dumps(json.loads(capsys.readouterr().out))
    assert _SUFFIX in text
    assert "re-call algorithm_spec with `key_env`" not in text
    assert "call `doctor` for the ones it knows" not in text
