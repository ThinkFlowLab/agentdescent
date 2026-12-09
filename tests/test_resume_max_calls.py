"""`resume` keeps the call cap the caller gave the run, as a total (#1375).

A run started with `--max-calls N` that stopped at that cap was relaunched by
`resume` (CLI and MCP) with no call cap at all: it kept making model calls past
N, while its status still printed the old cap as the denominator and the old
stop detail. The caller's cap is now stored with the run
(`status.user_max_calls`) and a resume re-applies it as a **total** over every
launch: the resumed child counts the calls earlier launches made against it, so
a cap that is already spent stops the run before its first call and says so.
`resume --max-calls M` / MCP `resume(run_id, max_calls=M)` names a new total.

The operator ceiling `AGENTDESCENT_MAX_CALLS` and the MCP Ticket keep their
per-launch behaviour (#1214, #1244, #1253).
"""

from __future__ import annotations

import os
import time

import pytest

from agentdescent import cli, runstore
from agentdescent.evolvespec import EvolveSpec
from agentdescent.mcp import Tools

def _calls_file() -> str:
    """One line per model call, shared with the detached children."""
    return os.environ["TEST_RESUME_CALLS_FILE"]


def _calls() -> int:
    try:
        with open(_calls_file()) as fh:
            return sum(1 for _ in fh)
    except FileNotFoundError:
        return 0


def counting_agent(*, usage=None, tag="agent"):
    def complete(prompt):
        with open(_calls_file(), "a") as fh:
            fh.write("x\n")
        return "ok"

    return complete


def _spec(**evolve):
    model = {"ref": "tests.test_resume_max_calls:counting_agent", "tag": "agent"}
    knobs = {"rounds": 4, "n_workers": 2, "seed": 0, "patience": 10}
    knobs.update(evolve)
    return EvolveSpec(
        kind="text", target="You are a helpful assistant.",
        data={"inline": [{"prompt": f"q{i}", "gold": f"a{i}"} for i in range(8)]},
        agent=model, reflect=model, allow=["tests."], evolve=knobs)


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    monkeypatch.delenv("AGENTDESCENT_MAX_CALLS", raising=False)
    monkeypatch.setenv("TEST_RESUME_CALLS_FILE", str(tmp_path / "calls.txt"))


def _wait(rd, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = rd.status()
        if st.state in ("done", "failed", "cancelled"):
            return st
        time.sleep(0.1)
    raise AssertionError(rd.status())


def _started(tmp_path, max_calls):
    """A foreground run started with the caller's `--max-calls`."""
    rd = runstore.create(_spec().to_dict(), store=str(tmp_path / "runs"))
    runstore.execute(rd, max_calls=max_calls, user_max_calls=max_calls)
    return rd


def test_resume_without_a_new_cap_does_not_exceed_the_stored_cap(tmp_path):
    rd = _started(tmp_path, 2)
    assert _calls() == 2
    st = rd.status()
    assert (st.calls, st.calls_cap, st.user_max_calls) == (2, 2, 2), st

    runstore.resume(rd.run_id, store=str(tmp_path / "runs"))
    after = _wait(rd)
    # The cap is spent: no further model call, and the status says so.
    assert _calls() == 2, _calls()
    assert after.state == "done", after
    assert after.stop_reason == "budget", after
    assert after.calls_cap == 2, after
    assert after.calls == 2, after
    assert after.stop_detail == "max_calls: 2 call(s) made, cap 2", after.stop_detail


def test_resume_with_a_higher_total_cap_continues_up_to_it(tmp_path):
    rd = _started(tmp_path, 2)
    assert _calls() == 2

    runstore.resume(rd.run_id, store=str(tmp_path / "runs"), caller_max_calls=5)
    after = _wait(rd)
    assert _calls() == 5, _calls()
    assert after.state == "done", after
    assert (after.calls, after.calls_cap) == (5, 5), after
    assert after.user_max_calls == 5, after
    assert after.stop_detail == "max_calls: 5 call(s) made, cap 5", after.stop_detail

    # The new total is stored: a later bare resume keeps it.
    runstore.resume(rd.run_id, store=str(tmp_path / "runs"))
    again = _wait(rd)
    assert _calls() == 5, _calls()
    assert again.calls_cap == 5, again


def test_a_relaunch_clears_the_previous_stop_detail(tmp_path):
    rd = _started(tmp_path, 2)
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"),
                         caller_max_calls=5)
    # The reply of `resume` is the relaunch: the old stop is not this launch's.
    assert st.stop_detail is None, st
    _wait(rd)


def test_cli_resume_accepts_max_calls(tmp_path, capsys):
    rd = _started(tmp_path, 2)
    rc = cli.main(["--store", str(tmp_path / "runs"), "resume", rd.run_id,
                   "--max-calls", "4"])
    assert rc == 0
    after = _wait(rd)
    assert _calls() == 4, _calls()
    assert (after.calls, after.calls_cap) == (4, 4), after


def test_mcp_resume_accepts_max_calls_and_keeps_the_stored_cap(tmp_path):
    store = str(tmp_path / "runs")
    tools = Tools(store)
    started = tools.start(_spec().to_dict(), max_calls=2)
    assert started["ok"] is True, started
    rd = runstore.get(started["run_id"], store=store)
    _wait(rd)
    assert _calls() == 2

    tools.resume(started["run_id"])
    after = _wait(rd)
    assert _calls() == 2, _calls()
    assert after.calls_cap == 2, after
    assert "cap 2" in (after.stop_detail or ""), after.stop_detail

    reply = tools.resume(started["run_id"], max_calls=5)
    assert reply.get("stop_detail") is None, reply
    after = _wait(rd)
    assert _calls() == 5, _calls()
    assert (after.calls, after.calls_cap) == (5, 5), after


def test_the_operator_ceiling_is_still_per_launch_on_resume(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_MAX_CALLS", "3")
    rd = runstore.create(_spec().to_dict(), store=str(tmp_path / "runs"))
    runstore.execute(rd, max_calls=3)
    assert _calls() == 3
    assert rd.status().user_max_calls is None

    runstore.resume(rd.run_id, store=str(tmp_path / "runs"))
    _wait(rd)
    # Unchanged: the ceiling is applied to the relaunch as before.
    assert _calls() == 6, _calls()


def test_an_uncapped_run_resumes_uncapped_and_writes_no_new_keys(tmp_path):
    rd = runstore.create(_spec(rounds=1).to_dict(), store=str(tmp_path / "runs"))
    runstore.execute(rd)
    payload = rd.status().to_dict()
    assert "user_max_calls" not in payload, payload


def test_the_resume_reply_shows_the_cap_this_launch_enforces(tmp_path):
    """The reply of `resume` used to keep the previous launch's `calls_cap`,
    so `resume --max-calls 5` on a run stopped at 2/2 answered `calls=2/2`
    while `user_max_calls` was 5 (#1384)."""
    rd = _started(tmp_path, 2)
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"),
                         caller_max_calls=5)
    assert (st.calls, st.calls_cap, st.user_max_calls) == (2, 5, 5), st
    after = _wait(rd)
    assert (after.calls, after.calls_cap) == (5, 5), after

    # Lowered: the reply names the new, smaller total too.
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"),
                         caller_max_calls=4)
    assert (st.calls_cap, st.user_max_calls) == (4, 4), st
    _wait(rd)


def test_the_resume_reply_counts_the_spec_cap_as_a_per_launch_allowance(tmp_path):
    spec = _spec(max_calls=3).to_dict()
    rd = runstore.create(spec, store=str(tmp_path / "runs"))
    runstore.execute(rd, max_calls=2, user_max_calls=2)
    assert _calls() == 2
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"),
                         caller_max_calls=20)
    # 2 earlier calls + the spec's 3 per launch.
    assert (st.calls_cap, st.user_max_calls) == (5, 20), st
    after = _wait(rd)
    assert (after.calls, after.calls_cap) == (5, 5), after


def test_the_resume_reply_counts_the_operator_ceiling_per_launch(tmp_path, monkeypatch):
    rd = _started(tmp_path, 2)
    monkeypatch.setenv("AGENTDESCENT_MAX_CALLS", "3")
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"),
                         caller_max_calls=20)
    # 2 earlier calls + a ceiling of 3 for this launch.
    assert (st.calls_cap, st.user_max_calls) == (5, 20), st
    after = _wait(rd)
    assert (after.calls, after.calls_cap) == (5, 5), after


def test_an_uncapped_resume_reply_writes_no_calls_cap(tmp_path):
    rd = runstore.create(_spec(rounds=1).to_dict(), store=str(tmp_path / "runs"))
    runstore.execute(rd)
    st = runstore.resume(rd.run_id, store=str(tmp_path / "runs"))
    assert st.calls_cap is None, st
    assert "calls_cap" not in st.to_dict(), st.to_dict()
    _wait(rd)
