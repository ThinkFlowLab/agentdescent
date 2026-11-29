"""MCP diagnose recommendations name Path A tools, not CLI verbs (#1311)."""

from __future__ import annotations

from agentdescent.diagnose import diagnose_payload
from agentdescent.mcp import TOOL_DESCRIPTIONS, Tools


RUN_ID = "20260101-000000-abc123"


def _patch(monkeypatch, payload):
    import agentdescent.cli as cli_mod
    payload = {"run_id": RUN_ID, **payload}
    monkeypatch.setattr(cli_mod, "show_payload",
                        lambda run_id, store=None, **kw: payload)


def _recs(monkeypatch, payload):
    _patch(monkeypatch, payload)
    return Tools(store=None).diagnose("latest")


def _text(result):
    return " ".join(result["recommendations"])


def test_solved_names_show_and_apply_not_cli(monkeypatch):
    r = _recs(monkeypatch, {"final_reward": 1.0, "outcomes": {"committed": 1}})
    assert r["verdict"] == "solved"
    assert r["run_id"] == RUN_ID
    text = _text(r)
    assert "call show with this run_id" in text
    assert "call apply with this run_id and dry_run=true" in text
    assert "then call apply without dry_run" in text
    assert "agentdescent" not in text
    assert "--dry-run" not in text
    assert "latest" not in text


def test_running_names_status_not_watch(monkeypatch):
    r = _recs(monkeypatch, {"state": "running"})
    assert r["verdict"] == "running"
    text = _text(r)
    assert "poll it with status, then call diagnose when it ends" in text
    assert "watch" not in text
    assert "agentdescent" not in text
    assert "latest" not in text


def test_cancelled_names_resume_not_cli(monkeypatch):
    r = _recs(monkeypatch, {"state": "cancelled"})
    assert r["verdict"] == "cancelled"
    text = _text(r)
    assert "call resume with this run_id" in text
    assert "agentdescent" not in text
    assert "latest" not in text


def test_run_failed_names_show_and_doctor_not_cli(monkeypatch):
    r = _recs(monkeypatch, {"error": "boom"})
    assert r["verdict"] == "run-failed"
    text = _text(r)
    assert "call show with this run_id for the first failure" in text
    assert "call doctor before retrying" in text
    assert "agentdescent" not in text


def test_reflector_error_names_doctor_not_cli(monkeypatch):
    r = _recs(monkeypatch, {"final_reward": 0.0, "propose_errors": 3,
                            "propose_error": "KeyError: answers"})
    assert r["verdict"] == "reflector-error"
    text = _text(r)
    assert "call doctor" in text
    assert "agentdescent" not in text


def test_partial_improvement_names_show_not_cli(monkeypatch):
    r = _recs(monkeypatch, {
        "final_reward": 0.5, "initial_reward": 0.0,
        "outcomes": {"committed": 1},
        "samples": [{"output": "297", "gold": "999", "reward": 0.0}]})
    assert r["verdict"] == "partial-improvement"
    text = _text(r)
    assert "call show with this run_id and inspect the remaining failures" in text
    assert "agentdescent" not in text
    assert "--json" not in text


def test_unknown_and_scoring_mismatch_name_tools_not_cli(monkeypatch):
    unknown = _recs(monkeypatch, {"final_reward": 0.2, "outcomes": {}})
    assert unknown["verdict"] == "unknown"
    text = _text(unknown)
    assert "call show with this run_id and read samples/rejected" in text
    assert "agentdescent" not in text
    assert "show --json" not in text

    mismatch = _recs(monkeypatch, {
        "final_reward": 0.0, "outcomes": {},
        "samples": [{"task_id": "t", "output": "321", "gold": "321",
                     "reward": 0.0}]})
    assert mismatch["verdict"] == "scoring-mismatch"
    text = _text(mismatch)
    assert "call plan with the same spec" in text
    assert "agentdescent" not in text
    assert "re-run `plan`" not in text


def test_cli_diagnose_still_names_cli_verbs(monkeypatch):
    """The shared payload, and CLI diagnose --json, keep the CLI verbs."""
    import agentdescent.cli as cli_mod
    payload = {"run_id": RUN_ID, "final_reward": 1.0,
               "outcomes": {"committed": 1}}
    monkeypatch.setattr(cli_mod, "show_payload",
                        lambda run_id, store=None, **kw: payload)
    report = diagnose_payload("latest")
    text = " ".join(report.recommendations)
    assert f"agentdescent show {RUN_ID}" in text
    assert f"agentdescent apply {RUN_ID} --dry-run" in text
    mcp_text = _text(Tools(store=None).diagnose("latest"))
    assert "agentdescent" not in mcp_text
    assert "call show with this run_id" in mcp_text


def test_diagnose_tool_description_names_tool_language_recommendations():
    text = TOOL_DESCRIPTIONS["diagnose"]
    assert "recommendations" in text
    assert "dry_run=true" in text
    assert "status" in text
    assert "watch" in text  # named as what not to say
    assert "CLI verbs" in text or "not CLI" in text
