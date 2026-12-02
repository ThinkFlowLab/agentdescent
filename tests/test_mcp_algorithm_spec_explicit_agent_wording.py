"""MCP algorithm_spec explicit-agent refusals name tools, not CLI (#1331)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.mcp import Tools, _mcp_gate_wording

from tests.test_mcp_algorithm_spec import _FLAGS, _prompt_and_cases
from tests.test_mcp_algorithm_spec_placeholder_wording import _clear_provider_keys

_MISMATCH = (
    "--agent opencode: kind='text' needs a plain Completion "
    "(openai_compatible / host_model / claude), not a WorkspaceAgent; "
    "`opencode` is a file-editing agent and would cost a whole agent "
    "session per case; pick a matching ref (see `agentdescent doctor`) "
    "or omit --agent for the default"
)

_UNKNOWN = (
    "--agent nope: not a known agent; use one of claude_code, codex, "
    "dsh, opencode, cli_agent, openai_compatible, host_model, claude, "
    "echo or a custom 'module:attribute'"
)

_HOST = (
    "--agent grok-bot: not a known agent; use one of claude_code, "
    "codex, dsh, opencode, cli_agent, openai_compatible, host_model, "
    "claude, echo or a custom 'module:attribute'; `grok-bot` is an "
    "install host with no worker CLI, so pick a worker that runs on "
    "its computer (`agentdescent doctor` lists them), e.g. "
    "`--agent openai_compatible --model M --key-env K`, or omit "
    "--agent for the default"
)

_DID_YOU_MEAN = (
    "--agent deepseek-harness: not a known agent; use one of "
    "claude_code, codex, dsh, opencode, cli_agent, openai_compatible, "
    "host_model, claude, echo or a custom 'module:attribute' "
    "(did you mean `--agent dsh`? `deepseek-harness` is the install "
    "host name)"
)


def _assert_path_a(text: str):
    assert "`agent`" in text or "agent" in text
    assert "doctor" in text or "not a known agent" in text
    assert "--agent" not in text
    assert "agentdescent doctor" not in text
    assert "--model" not in text
    assert "--key-env" not in text


def test_mcp_gate_wording_rewrites_explicit_agent_refusals():
    mismatch = _mcp_gate_wording(_MISMATCH)
    assert mismatch.startswith("`agent` opencode:")
    assert "call `doctor`" in mismatch
    assert "omit `agent` for the default" in mismatch
    _assert_path_a(mismatch)
    assert "`opencode`" in mismatch

    unknown = _mcp_gate_wording(_UNKNOWN)
    assert unknown.startswith("`agent` nope:")
    assert "not a known agent" in unknown
    assert "--agent" not in unknown

    host = _mcp_gate_wording(_HOST)
    assert host.startswith("`agent` grok-bot:")
    assert "call `doctor` for the list" in host
    assert "re-call algorithm_spec with `agent` openai_compatible" in host
    assert "`model` M" in host
    assert "`key_env` K" in host
    assert "omit `agent` for the default" in host
    _assert_path_a(host)

    typo = _mcp_gate_wording(_DID_YOU_MEAN)
    assert typo.startswith("`agent` deepseek-harness:")
    assert "did you mean `agent` dsh?" in typo
    assert "`deepseek-harness`" in typo
    assert "--agent" not in typo


def _text_target(tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    return _prompt_and_cases(tmp_path, n=12)


def test_mcp_algorithm_spec_kind_mismatch_names_agent_and_doctor(
        tmp_path, monkeypatch):
    prompt, cases = _text_target(tmp_path, monkeypatch)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases), agent="opencode",
        rounds=1, workers=1, **_FLAGS,
    )
    assert r.get("ok") is False, r
    err = r.get("error") or ""
    assert err.startswith("`agent` opencode:"), err
    assert "kind='text'" in err
    assert "call `doctor`" in err
    assert "omit `agent`" in err
    _assert_path_a(err)


def test_mcp_algorithm_spec_unknown_agent_names_agent_field(
        tmp_path, monkeypatch):
    prompt, cases = _text_target(tmp_path, monkeypatch)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases), agent="nope",
        rounds=1, workers=1, **_FLAGS,
    )
    assert r.get("ok") is False, r
    err = r.get("error") or ""
    assert err.startswith("`agent` nope:"), err
    assert "not a known agent" in err
    assert "--agent" not in err
    assert "agentdescent doctor" not in err


def test_mcp_algorithm_spec_host_name_names_doctor_model_and_key_env(
        tmp_path, monkeypatch):
    prompt, cases = _text_target(tmp_path, monkeypatch)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases), agent="grok-bot",
        rounds=1, workers=1, **_FLAGS,
    )
    assert r.get("ok") is False, r
    err = r.get("error") or ""
    assert err.startswith("`agent` grok-bot:"), err
    assert "call `doctor` for the list" in err
    assert "re-call algorithm_spec with `agent` openai_compatible" in err
    assert "`model` M" in err and "`key_env` K" in err
    _assert_path_a(err)


def test_cli_algorithms_run_and_init_still_name_agent_flags(
        tmp_path, capsys, monkeypatch):
    prompt, cases = _text_target(tmp_path, monkeypatch)

    def _run(*extra):
        rc = cli.main([
            "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
            "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
            "--out", str(tmp_path / "run.spec.json"), *extra,
        ])
        payload = json.loads(capsys.readouterr().out)
        return rc, json.dumps(payload), payload

    rc, text, payload = _run("--agent", "opencode")
    assert rc != 0
    assert payload.get("ok") is False
    assert "--agent opencode:" in text
    assert "see `agentdescent doctor`" in text
    assert "omit --agent for the default" in text
    assert "call `doctor`" not in text
    assert "omit `agent`" not in text
    assert "re-call algorithm_spec" not in text

    rc, text, payload = _run("--agent", "nope")
    assert rc != 0
    assert "--agent nope:" in text
    assert "`agent` nope:" not in text
    assert "re-call algorithm_spec" not in text

    rc, text, payload = _run("--agent", "grok-bot")
    assert rc != 0
    assert "--agent grok-bot:" in text
    assert "(`agentdescent doctor` lists them)" in text
    assert "`--agent openai_compatible --model M --key-env K`" in text
    assert "call `doctor` for the list" not in text
    assert "re-call algorithm_spec" not in text
    assert "--key-env" in text and "--model" in text

    rc = cli.main([
        "--json", "init", str(prompt), "--kind", "text",
        "--algorithm", "gepa", "--agent", "opencode",
        "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
        "--out", str(tmp_path / "init.spec.json"),
    ])
    init_text = json.dumps(json.loads(capsys.readouterr().out))
    assert rc != 0
    assert "--agent opencode:" in init_text
    assert "see `agentdescent doctor`" in init_text
    assert "omit --agent for the default" in init_text
    assert "re-call algorithm_spec" not in init_text
    assert "call `doctor`" not in init_text
