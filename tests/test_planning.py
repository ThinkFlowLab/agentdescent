"""The planner must find the action a simulator rewards, within budget."""

import pytest

from agentdescent.planning import (
    MCTSPlanner,
    PlanTransition,
)


class _Fork:
    def actions(self, state):
        return {"root": ("good", "bad"), "mid": ("win",)}.get(state, ())

    def step(self, state, action):
        if state == "root" and action == "good":
            return PlanTransition("good", reward=10, terminal=True)
        if state == "root" and action == "bad":
            return PlanTransition("bad", reward=0, terminal=True)
        if state == "root" and action == "mid":
            return PlanTransition("mid", reward=0)
        if state == "mid" and action == "win":
            return PlanTransition("end", reward=5, terminal=True)
        raise AssertionError((state, action))


def test_finds_the_best_immediate_action():
    planner = MCTSPlanner(_Fork(), lambda _state: 0.0, budget=40, seed=0)
    result = planner.plan("root")
    assert result.action == "good"
    assert result.visits > 0
    assert result.nodes > 1
    assert result.root_visits == 40


def test_finds_a_multistep_path():
    class Fork(_Fork):
        def actions(self, state):
            return {"root": ("bad", "mid"), "mid": ("win",)}.get(state, ())

    planner = MCTSPlanner(Fork(), lambda _state: 0.0, budget=120, seed=2)
    assert planner.plan("root").action == "mid"


def test_value_function_guides_nonterminal_leaves():
    class Fork(_Fork):
        def actions(self, state):
            return {"root": ("a", "b")}.get(state, ())

        def step(self, state, action):
            return PlanTransition(action, reward=0, terminal=False)

    planner = MCTSPlanner(Fork(), lambda state: 10 if state == "a" else 0,
                          budget=50)
    assert planner.plan("root").action == "a"


def test_terminal_return_does_not_decay_with_visits():
    planner = MCTSPlanner(_Fork(), lambda _state: 0.0, budget=100, seed=0)
    result = planner.plan("root")
    assert result.action == "good"
    assert result.value == pytest.approx(10.0)
    assert result.visits > 1


def test_multistep_path_wins_even_when_lexicographic_order_prefers_the_other_arm():
    class Fork(_Fork):
        def actions(self, state):
            return {"root": ("bad", "aaa"), "aaa": ("win",)}.get(state, ())

        def step(self, state, action):
            if state == "root" and action == "aaa":
                return PlanTransition("aaa", reward=0)
            if state == "aaa" and action == "win":
                return PlanTransition("end", reward=5, terminal=True)
            return super().step(state, action)

    planner = MCTSPlanner(Fork(), lambda _state: 0.0, budget=120, seed=2)
    assert planner.plan("root").action == "aaa"


def test_immediate_reward_on_a_nonterminal_edge_is_backed_up():
    class Fork:
        def actions(self, state):
            return ("rewarded", "plain") if state == "root" else ()

        def step(self, state, action):
            return PlanTransition(action, reward=3 if action == "rewarded" else 0)

    planner = MCTSPlanner(Fork(), lambda _state: 0.0, budget=40, seed=1)
    result = planner.plan("root")
    assert result.action == "rewarded"
    assert result.value == pytest.approx(3.0)


def test_cost_weight_penalises_the_expensive_terminal_edge():
    class Fork:
        def actions(self, state):
            return ("expensive", "cheap")

        def step(self, state, action):
            cost = 5 if action == "expensive" else 0
            return PlanTransition(action, reward=10, terminal=True, cost=cost)

    planner = MCTSPlanner(Fork(), lambda _state: 0.0, budget=60,
                          cost_weight=1.0, seed=0)
    result = planner.plan("root")
    assert result.action == "cheap"
    assert result.value == pytest.approx(10.0)


def test_same_seed_is_reproducible():
    one = MCTSPlanner(_Fork(), lambda _s: 0.0, budget=30, seed=7)
    two = MCTSPlanner(_Fork(), lambda _s: 0.0, budget=30, seed=7)
    assert one.plan("root") == two.plan("root")


def test_invalid_simulator_values_and_empty_state_are_refused():
    with pytest.raises(TypeError):
        MCTSPlanner(object(), lambda _s: 0)
    with pytest.raises(TypeError):
        MCTSPlanner(_Fork(), None)
    with pytest.raises(ValueError):
        MCTSPlanner(_Fork(), lambda _s: 0, budget=0)
    class NonTerminal:
        def actions(self, state):
            return ("stay",)

        def step(self, state, action):
            return PlanTransition(state, reward=0, terminal=False)

    with pytest.raises(ValueError):
        MCTSPlanner(NonTerminal(), lambda _s: float("nan"), budget=10).plan("root")
    with pytest.raises(ValueError):
        MCTSPlanner(_Fork(), lambda _s: 0, budget=10).plan("terminal")
    with pytest.raises(ValueError):
        PlanTransition("x", reward=float("nan"))
    with pytest.raises(ValueError):
        PlanTransition("x", cost=-1)


# Cost-cap validation for CLI plan, evolve and resume (#1457).
def _cost_spec():
    return {
        "version": 1,
        "kind": "text",
        "target": "You are a helpful assistant.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "zzz"} for i in range(8)]},
        "agent": {"ref": "echo"},
        "evolve": {"rounds": 1, "n_workers": 1, "seed": 0},
    }


@pytest.fixture
def cost_cli(tmp_path, monkeypatch):
    import json
    from agentdescent import cli, runstore, probe

    spec = _cost_spec()
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec), encoding="utf-8")
    store = tmp_path / "runs"

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid cost options must not probe or run anything")

    monkeypatch.setattr(probe, "probe_payload", forbidden)
    monkeypatch.setattr(cli, "_seed_baseline_score", forbidden)
    monkeypatch.setattr(runstore, "create", forbidden)
    monkeypatch.setattr(runstore, "launch", forbidden)
    monkeypatch.setattr(runstore, "execute", forbidden)

    def invoke(command, options, as_json=False, target=None):
        if target is None:
            target = "missing-run" if command == "resume" else str(path)
        args = ["--store", str(store), command, target] + list(options)
        if as_json:
            args.append("--json")
        return cli.main(args)

    return invoke, store


_INVALID_COST_CASES = [
    (name, value)
    for name in ("--budget", "--usd-per-call")
    for value in ("-1", "nan", "inf", "-inf")
]


@pytest.mark.parametrize("command", ["plan", "evolve", "resume"])
@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("flag,value", _INVALID_COST_CASES)
def test_cli_rejects_negative_or_nonfinite_costs(cost_cli, capsys, command, as_json,
                                                 flag, value):
    import json

    invoke, store = cost_cli
    options = [f"{flag}={value}"]
    if flag == "--budget":
        options.append("--usd-per-call=0.1")
    if command == "plan":
        options += ["--probe", "--baseline-sample", "1"]
    assert invoke(command, options, as_json=as_json) == 2
    captured = capsys.readouterr()
    field = "budget_usd" if flag == "--budget" else "usd_per_call"
    if as_json:
        payload = json.loads(captured.out)
        assert payload["ok"] is False
        error = payload["error"]
    else:
        assert captured.err.startswith("error: ")
        error = captured.err
    assert f"{field}: must be a non-negative number" in error
    assert not store.exists()


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("price", [None, "0"])
def test_cli_plan_budget_requires_price_like_evolve(cost_cli, capsys, as_json, price):
    import json

    invoke, store = cost_cli
    options = ["--budget", "1"]
    if price is not None:
        options += ["--usd-per-call", price]
    errors = []
    for command in ("plan", "evolve"):
        extra = ["--probe"] if command == "plan" else ["--detach"]
        assert invoke(command, options + extra, as_json=as_json) == 2
        captured = capsys.readouterr()
        if as_json:
            payload = json.loads(captured.out)
            assert payload["ok"] is False
            errors.append(payload["error"])
        else:
            errors.append(captured.err)
    assert errors[0] == errors[1]
    assert "budget_usd needs usd_per_call" in errors[0]
    assert not store.exists()


@pytest.mark.parametrize("options", [
    [], ["--usd-per-call", "0"], ["--usd-per-call", "0.1"],
    ["--budget", "0", "--usd-per-call", "0.1"],
    ["--budget", "0.01", "--usd-per-call", "0.1"],
    ["--budget", "1000", "--usd-per-call", "0.1"],
])
def test_cli_plan_accepts_valid_costs(tmp_path, capsys, options):
    import json
    from agentdescent import cli

    path = tmp_path / "spec.json"
    path.write_text(json.dumps(_cost_spec()), encoding="utf-8")
    assert cli.main(["plan", str(path), "--json"] + options) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    estimate = payload["estimate"]
    if "--usd-per-call" in options:
        price = float(options[options.index("--usd-per-call") + 1])
        expected = round(estimate["agent_calls_upper_bound"] * price, 4)
        assert estimate["usd_upper_bound"] == pytest.approx(expected)
    else:
        assert estimate.get("usd_upper_bound") is None
    warned = any("overshoot" in w for w in payload["warnings"])
    assert warned == ("--budget" in options and options[1] != "1000")


@pytest.mark.parametrize("options", [
    [], ["--usd-per-call", "0"],
    ["--budget", "0", "--usd-per-call", "0.1"],
    ["--budget", "1000", "--usd-per-call", "0.1"],
])
def test_cli_evolve_accepts_valid_costs(tmp_path, monkeypatch, options):
    import json
    from agentdescent import cli, runstore

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    path = tmp_path / "spec.json"
    path.write_text(json.dumps(_cost_spec()), encoding="utf-8")
    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        cli.main(["--store", str(tmp_path / "runs"), "evolve", str(path)] + options)


@pytest.mark.parametrize("method", ["launch", "execute", "resume"])
@pytest.mark.parametrize("kwargs", [
    {"budget_usd": -1, "usd_per_call": 0.1},
    {"usd_per_call": float("nan")},
    {"usd_per_call": float("inf")},
])
def test_runstore_rejects_invalid_costs_without_changing_run(tmp_path, method, kwargs):
    from agentdescent import runstore

    store = str(tmp_path / "runs")
    run = runstore.create(_cost_spec(), store=store)
    before = run.status().to_dict()
    with pytest.raises(runstore.RunStoreError, match="must be a non-negative number"):
        if method == "resume":
            runstore.resume(run.run_id, store=store, **kwargs)
        else:
            getattr(runstore, method)(run, **kwargs)
    status = run.status()
    if method == "execute":
        # Executing an existing run records the refusal before starting it.
        assert status.state == "failed"
        assert "must be a non-negative number" in status.error
    else:
        assert status.to_dict() == before
