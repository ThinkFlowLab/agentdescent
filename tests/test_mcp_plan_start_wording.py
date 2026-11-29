"""MCP plan/start/resume/algorithm_spec refusals name tools, not CLI (#1317)."""

from __future__ import annotations

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, Tools, _mcp_gate_wording

from tests.test_missing_cli_kind_remedy import _clis, _skill_spec
from tests.test_resume_quota_exhausted import RESET, _failed_run


def test_shared_helpers_still_speak_cli(tmp_path, monkeypatch):
    _clis(monkeypatch)
    msgs = cli._missing_cli_messages(_skill_spec(tmp_path))
    text = " ".join(msgs)
    assert "see `agentdescent doctor`" in text
    assert "call `doctor`" not in text

    store, rd = _failed_run(tmp_path)
    try:
        cli.require_resume_not_quota_exhausted(rd.run_id, store=store)
    except cli.SpecError as e:
        quota = str(e)
    else:
        raise AssertionError("expected a quota refusal")
    assert "pass --force" in quota
    assert "force=true" not in quota


def test_mcp_gate_wording_rewrites_known_phrases():
    assert _mcp_gate_wording(
        "install `claude`, or switch `agent.ref` to a CLI that is on PATH "
        "(`codex`); see `agentdescent doctor`"
    ) == (
        "install `claude`, or switch `agent.ref` to a CLI that is on PATH "
        "(`codex`); call `doctor`"
    )
    assert "--force" not in _mcp_gate_wording(
        "wait for the reset, or pass --force to retry now")
    assert "force=true" in _mcp_gate_wording(
        "wait for the reset, or pass --force to retry now")
    assert "--model" not in _mcp_gate_wording(
        "re-run init / `algorithms run` with `--model` / `--base-url`, or "
        "write the full agent block (see docs/plugins.md)")
    assert "algorithm_spec" in _mcp_gate_wording(
        "re-run init / `algorithms run` with `--model` / `--base-url`, or "
        "write the full agent block (see docs/plugins.md)")
    assert "pass `kind`" in _mcp_gate_wording(
        "if that is wrong, pass --kind (one of ['skill_dir'])")
    assert "agentdescent" not in _mcp_gate_wording(
        "see `agentdescent doctor`")


def test_mcp_plan_and_start_name_doctor_not_cli(tmp_path, monkeypatch):
    _clis(monkeypatch)
    spec = _skill_spec(tmp_path).to_dict()
    tools = Tools(str(tmp_path / "runs"))
    planned = tools.plan(spec)
    started = tools.start(spec)
    for out, label in ((planned, "plan"), (started, "start")):
        err = out.get("error") or ""
        assert out.get("ok") is False, (label, out)
        assert "call `doctor`" in err, (label, err)
        assert "agentdescent doctor" not in err, (label, err)
        assert "agentdescent" not in err, (label, err)


def test_mcp_resume_names_force_true_not_flag(tmp_path):
    store, rd = _failed_run(tmp_path)
    err = Tools(store).resume(rd.run_id).get("error") or ""
    assert "QuotaExhausted" in err
    assert RESET in err
    assert "force=true" in err
    assert "--force" not in err


def test_plan_start_resume_descriptions_name_tool_language():
    plan = TOOL_DESCRIPTIONS["plan"]
    start = TOOL_DESCRIPTIONS["start"]
    resume = TOOL_DESCRIPTIONS["resume"]
    assert "error" in plan and "doctor" in plan
    assert "agentdescent doctor" in plan  # named as what not to say
    assert "error" in start and "doctor" in start
    assert "force=true" in resume and "--force" in resume
