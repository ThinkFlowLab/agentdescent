"""A max_calls stop whose every model call failed is run-failed, not unknown (#1345)."""

from __future__ import annotations

import json

from agentdescent import cli, diagnose_payload
from agentdescent.agents import Usage
from agentdescent.evolution import EvolutionResult
from agentdescent.mcp import Tools
from agentdescent import demo, runstore


def _patch(monkeypatch, payload):
    import agentdescent.cli as cli_mod
    monkeypatch.setattr(cli_mod, "show_payload",
                        lambda run_id, store=None, **kw: payload)


def _failed_usage_payload(**extra):
    payload = {
        "run_id": "r",
        "state": "done",
        "stop_reason": "budget",
        "error": None,
        "final_reward": 0.0,
        "initial_reward": None,
        "outcomes": {},
        "usage": {"calls": 19, "failures": 19, "tokens": 0},
    }
    payload.update(extra)
    return payload


def test_all_failed_calls_are_run_failed_not_unknown(monkeypatch):
    _patch(monkeypatch, _failed_usage_payload())
    report = diagnose_payload("r")
    assert report.verdict == "run-failed"
    assert "19 of 19" in report.summary
    text = " ".join(report.recommendations)
    assert "agentdescent doctor" in text
    assert "samples/rejected" not in text
    assert report.evidence["usage"]["failures"] == 19
    assert report.evidence["stop_reason"] == "budget"


def test_clean_budget_stop_with_no_failures_stays_unknown(monkeypatch):
    """#1166: a genuine cap after work (or with failures=0) is not run-failed.

    It is named `budget-stop` rather than `unknown`, so the next step is a
    higher cap instead of "read samples/rejected".
    """
    _patch(monkeypatch, {
        "run_id": "r",
        "state": "done",
        "stop_reason": "budget",
        "error": None,
        "final_reward": 0.2,
        "outcomes": {},
        "usage": {"calls": 19, "failures": 0, "tokens": 80},
    })
    report = diagnose_payload("r")
    assert report.verdict == "budget-stop"
    assert report.verdict != "run-failed"


def test_partial_failures_are_not_run_failed_when_samples_exist(monkeypatch):
    _patch(monkeypatch, {
        "final_reward": 0.0,
        "outcomes": {"below-threshold": 2},
        "usage": {"calls": 19, "failures": 3, "tokens": 40},
        "samples": [{"task_id": "t", "output": "21", "gold": "321", "reward": 0.0}],
    })
    assert diagnose_payload("r").verdict == "agent-failures"


def _run_with_usage(tmp_path, monkeypatch, usage, *, stop_reason="budget",
                    final_reward=0.0, initial_reward=None, error=None):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    spec = demo.build(str(tmp_path / "demo"))
    spec["evolve"] = dict(spec["evolve"], rounds=1, n_workers=1)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("COLUMN: id\n")
    spec["kind"] = "text"
    spec["target"] = str(prompt)
    rd = runstore.create(spec)
    result = EvolutionResult(
        state={},
        rendered="COLUMN: id\n",
        final_reward=final_reward,
        history=[],
        ledger_log=[],
        initial_reward=initial_reward,
        error=error,
        stop_reason=stop_reason,
        usage=usage,
    )
    result.save(rd.result_path)
    rd.update_status(state="done", stop_reason=stop_reason, error=error,
                     last_reward=final_reward, initial_reward=initial_reward)
    return rd


def test_show_and_status_surface_usage_failures(tmp_path, monkeypatch):
    rd = _run_with_usage(tmp_path, monkeypatch, Usage(calls=19, failures=19))
    show = cli.show_payload(rd.run_id)
    assert show["usage"] == {"calls": 19, "failures": 19, "tokens": 0}
    assert show["error"] is None
    assert show["stop_reason"] == "budget"
    status = cli.status_payload(rd.run_id)
    assert status["usage"] == {"calls": 19, "failures": 19, "tokens": 0}
    assert status["error"] is None
    assert status["state"] == "done"
    # The on-disk status file is unchanged: no usage key.
    assert "usage" not in _status_json(rd)


def _status_json(rd):
    import os
    path = os.path.join(rd.path, "status.json")
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def test_healthy_budget_stop_omits_usage_and_stays_clean(tmp_path, monkeypatch):
    rd = _run_with_usage(tmp_path, monkeypatch, Usage(calls=19, failures=0,
                                                     prompt_tokens=10,
                                                     completion_tokens=5),
                        final_reward=0.4, initial_reward=0.3)
    show = cli.show_payload(rd.run_id)
    assert "usage" not in show
    assert show["error"] is None
    assert show["stop_reason"] == "budget"
    status = cli.status_payload(rd.run_id)
    assert "usage" not in status
    assert status["error"] is None
    report = diagnose_payload(rd.run_id)
    assert report.verdict != "run-failed"


def test_diagnose_on_failed_calls_from_result(tmp_path, monkeypatch):
    rd = _run_with_usage(tmp_path, monkeypatch, Usage(calls=19, failures=19))
    report = diagnose_payload(rd.run_id)
    assert report.verdict == "run-failed"
    assert "agentdescent doctor" in " ".join(report.recommendations)
    mcp = Tools(store=None).diagnose(rd.run_id)
    text = " ".join(mcp["recommendations"])
    assert mcp["verdict"] == "run-failed"
    assert "call doctor before retrying" in text
    assert "agentdescent" not in text
    assert "show --json" not in text
    assert "samples/rejected" not in text
