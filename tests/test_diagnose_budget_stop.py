"""`diagnose` names a run that stopped on its call/dollar cap as `budget-stop`.

Before, a demo run stopped by `evolve --max-calls N` (status `done ...
[budget: max_calls: N call(s) made, cap N]`) was reported as `agent-failures`
("fix the skill/prompt or add cases"), or as `partial-improvement` ("raise
rounds") when a candidate had committed, and nothing pointed at the cap or at
`resume --max-calls`.
"""

from __future__ import annotations

import json

import pytest

from agentdescent import cli, demo, diagnose_payload, runstore
from agentdescent.mcp import Tools


def _patch(monkeypatch, payload):
    import agentdescent.cli as cli_mod
    monkeypatch.setattr(cli_mod, "show_payload",
                        lambda run_id, store=None, **kw: payload)


_FAILING = [{"task_id": "10", "output": "10", "gold": "152", "reward": 0.0}]


def test_budget_stop_with_failing_samples_is_not_agent_failures(monkeypatch):
    _patch(monkeypatch, {
        "run_id": "r1", "state": "done", "stop_reason": "budget",
        "stop_detail": "max_calls: 3 call(s) made, cap 3",
        "final_reward": 0.0, "outcomes": {}, "samples": _FAILING})
    report = diagnose_payload("r1")
    assert report.verdict == "budget-stop"
    assert "max_calls: 3 call(s) made, cap 3" in report.summary
    assert report.evidence["stop_detail"] == "max_calls: 3 call(s) made, cap 3"
    text = " ".join(report.recommendations)
    assert "`agentdescent resume r1 --max-calls <N>`" in text
    assert "fix the skill" not in text


def test_budget_stop_after_a_commit_is_not_partial_improvement(monkeypatch):
    _patch(monkeypatch, {
        "run_id": "r2", "state": "done", "stop_reason": "budget",
        "stop_detail": "max_calls: 12 call(s) made, cap 12",
        "initial_reward": 0.0, "final_reward": 0.5,
        "outcomes": {"committed": 1}})
    report = diagnose_payload("r2")
    assert report.verdict == "budget-stop"
    assert "0.500" in report.summary
    assert "raise rounds" not in " ".join(report.recommendations)


def test_dollar_cap_points_at_the_spec_not_resume(monkeypatch):
    _patch(monkeypatch, {
        "run_id": "r3", "state": "done", "stop_reason": "budget",
        "stop_detail": "max_usd: $0.0000 spent, cap $0.0000",
        "final_reward": 0.0, "outcomes": {}, "samples": _FAILING})
    report = diagnose_payload("r3")
    assert report.verdict == "budget-stop"
    text = " ".join(report.recommendations)
    assert "evolve.max_usd" in text
    assert "resume" not in text


def test_budget_stop_that_reached_the_target_is_still_solved(monkeypatch):
    _patch(monkeypatch, {
        "run_id": "r4", "state": "done", "stop_reason": "budget",
        "stop_detail": "max_calls: 20 call(s) made, cap 20",
        "final_reward": 1.0, "outcomes": {"committed": 1}})
    assert diagnose_payload("r4").verdict == "solved"


def test_uncapped_failing_run_is_still_agent_failures(monkeypatch):
    _patch(monkeypatch, {
        "run_id": "r5", "state": "done", "stop_reason": "rounds",
        "final_reward": 0.0, "outcomes": {}, "samples": _FAILING})
    assert diagnose_payload("r5").verdict == "agent-failures"


def _capped_demo_run(tmp_path, monkeypatch, cap):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    demo_dir = tmp_path / "demo"
    demo.build(str(demo_dir))
    cli.main(["evolve", str(demo_dir / "spec.json"), "--max-calls", str(cap)])
    runs = runstore.list_runs()
    return runstore.get(runs[0].run_id)


def test_real_capped_demo_run_cli_and_mcp(tmp_path, monkeypatch, capsys):
    rd = _capped_demo_run(tmp_path, monkeypatch, 2)
    st = rd.status()
    assert st.stop_reason == "budget"
    report = diagnose_payload(rd.run_id)
    assert report.verdict == "budget-stop"

    capsys.readouterr()
    assert cli.main(["diagnose", rd.run_id, "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["verdict"] == "budget-stop"

    mcp = Tools().diagnose(rd.run_id)
    assert mcp["verdict"] == "budget-stop"
    text = " ".join(mcp["recommendations"])
    assert "call resume with this run_id and max_calls=<N>" in text
    assert "agentdescent" not in text
