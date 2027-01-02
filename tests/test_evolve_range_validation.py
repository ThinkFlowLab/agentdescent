"""Evolve split, concurrency and blast-radius validation (#1465)."""

import json
from dataclasses import replace

import pytest

from agentdescent import EvolveSpec, SpecError, cli, compose, evolvespec
from agentdescent.algorithms import Overrides
from agentdescent.mcp import Tools
from tests.test_policy_slot_spec import _spec as policy_spec

FIELDS = ("held_out_frac", "max_concurrency", "blast_radius")
EXPECTED = {
    "held_out_frac": "evolve.held_out_frac: must be a number in (0, 1), a fraction such as 0.3",
    "max_concurrency": "evolve.max_concurrency: must be an integer >= 1",
    "blast_radius": "evolve.blast_radius: must be a number in [0, 1]",
}
COMMON_INVALID = [True, False, "0.3", "", [], {}, float("nan"), float("inf"),
                  float("-inf")]
INVALID = (
    [("held_out_frac", v) for v in [0, 0.0, 1, 1.0, 30, 1.5, -0.1, 10 ** 400]
     + COMMON_INVALID]
    + [("max_concurrency", v) for v in [0, -1, 1.5, 2.0] + COMMON_INVALID]
    + [("blast_radius", v) for v in [-1, -0.01, 1.01, 1.5, 10 ** 400]
       + COMMON_INVALID]
)
VALID = [
    {},
    {"held_out_frac": None},
    {"max_concurrency": None},
    {"blast_radius": None},
    {f: None for f in FIELDS},
    {"held_out_frac": 0.01, "max_concurrency": 1, "blast_radius": 0},
    {"held_out_frac": 0.3, "max_concurrency": 3, "blast_radius": 1},
    {"held_out_frac": 0.9, "blast_radius": 0.0},
    {"blast_radius": 1.0},
    {"blast_radius": 0.5},
]
MISSING = object()


def spec_dict(knobs):
    return {
        "kind": "text", "target": "Be helpful.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "a"} for i in range(8)]},
        "agent": "echo",
        "evolve": {"seed": 0, **knobs},
    }


def make_spec(kind, knobs):
    if kind == "policy_slot":
        return policy_spec(evolve=dict(knobs))
    return EvolveSpec.from_dict(spec_dict(knobs))


def selected(comp):
    return {f: comp.kwargs.get(f, MISSING) for f in FIELDS}


def assert_field_error(message, field, value):
    assert f"{EXPECTED[field]}, got {value!r}" in message, message


@pytest.mark.parametrize("kind", ["text", "policy_slot"])
@pytest.mark.parametrize("field,value", INVALID)
def test_compose_rejects_invalid_ranges(kind, field, value):
    knobs = {field: value}
    with pytest.raises(SpecError) as err:
        evolvespec.check_evolve_knobs(knobs)
    assert_field_error(str(err.value), field, value)
    with pytest.raises(SpecError) as err:
        compose(make_spec(kind, knobs))
    assert_field_error(str(err.value), field, value)
    with pytest.raises(SpecError) as err:
        compose(make_spec(kind, {}), **knobs)
    assert_field_error(str(err.value), field, value)


@pytest.mark.parametrize("field,value,override", [
    ("held_out_frac", 30, 0.25),
    ("held_out_frac", True, 0.25),
    ("held_out_frac", float("nan"), 0.25),
    ("max_concurrency", 0, 2),
    ("max_concurrency", 1.5, 2),
    ("blast_radius", -1, 0),
    ("blast_radius", "0.5", 1),
])
def test_algorithm_ranges_and_overrides(monkeypatch, field, value, override):
    monkeypatch.setattr(evolvespec, "_build_algorithm",
                        lambda *args, **kw: Overrides(knobs={field: value}))
    spec = replace(make_spec("text", {}), algorithm="gepa")
    for knobs in ({}, {field: None}):
        with pytest.raises(SpecError) as err:
            compose(replace(spec, evolve=knobs))
        assert_field_error(str(err.value), field, value)
    explicit = replace(spec, evolve={field: override})
    assert compose(explicit).kwargs[field] == override
    assert compose(spec, **{field: override}).kwargs[field] == override


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.parametrize("kind", ["text", "policy_slot"])
@pytest.mark.parametrize("knobs", VALID)
def test_compose_accepts_valid_ranges_and_defaults(kind, asynchronous, knobs):
    mode = {"asynchronous": True} if asynchronous else {}
    comp = compose(make_spec(kind, {**mode, **knobs}))
    defaults = compose(make_spec(kind, mode))
    for field in FIELDS:
        value = knobs.get(field)
        expected = defaults.kwargs.get(field, MISSING) if value is None else value
        if (field == "max_concurrency" and value is None and kind == "text"
                and not asynchronous):
            # The synchronous default follows the worker count, which depends
            # on how many training tasks the split leaves.
            expected = comp.kwargs["n_workers"]
        actual = comp.kwargs.get(field, MISSING)
        assert actual == expected
        if actual is not MISSING:
            assert type(actual) is type(expected)


@pytest.mark.parametrize("kind", ["text", "policy_slot"])
def test_null_caller_ranges_restore_preceding_values(kind):
    defaults = compose(make_spec(kind, {}))
    nulls = {f: None for f in FIELDS}
    assert selected(compose(make_spec(kind, {}), **nulls)) == selected(defaults)
    values = {"held_out_frac": 0.2, "max_concurrency": 2, "blast_radius": 0}
    assert selected(compose(make_spec(kind, values), **nulls)) == values
    assert selected(compose(make_spec(kind, nulls), **values)) == values


@pytest.mark.parametrize("algorithm_values", [
    {"held_out_frac": 0.2, "max_concurrency": 2, "blast_radius": 0},
    {"held_out_frac": None, "max_concurrency": None, "blast_radius": None},
])
def test_null_ranges_respect_algorithm_defaults(monkeypatch, algorithm_values):
    spec = replace(make_spec("text", {}), algorithm="gepa")
    default = selected(compose(spec))
    monkeypatch.setattr(evolvespec, "_build_algorithm",
                        lambda *args, **kw: Overrides(knobs=dict(algorithm_values)))
    expected = selected(compose(spec))
    for field in FIELDS:
        value = algorithm_values[field]
        if value is not None:
            assert expected[field] == value
    if algorithm_values["held_out_frac"] is None:
        assert expected["held_out_frac"] == default["held_out_frac"]
        assert expected["blast_radius"] == default["blast_radius"]
        assert isinstance(expected["max_concurrency"], int)
    nulled = replace(spec, evolve={f: None for f in FIELDS})
    assert selected(compose(nulled)) == expected


def test_directory_null_ranges_keep_kind_defaults(tmp_path):
    from tests.test_evolvespec import prompt_template_spec

    data = prompt_template_spec(tmp_path)
    data["evolve"] = {}
    default = selected(compose(EvolveSpec.from_dict(data)))
    data["evolve"] = {f: None for f in FIELDS}
    assert selected(compose(EvolveSpec.from_dict(data))) == default
    assert default["blast_radius"] is not MISSING


@pytest.fixture
def no_execution(tmp_path, monkeypatch):
    from agentdescent import probe, runstore

    attempted = []

    def forbidden(*args, **kwargs):
        attempted.append(args)
        raise AssertionError("invalid ranges must not probe, score or create a run")

    monkeypatch.setattr(probe, "probe_payload", forbidden)
    monkeypatch.setattr(cli, "_seed_baseline_score", forbidden)
    for name in ("create", "launch", "execute"):
        monkeypatch.setattr(runstore, name, forbidden)
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    yield
    assert attempted == []
    assert not (tmp_path / "runs").exists()
    assert not (tmp_path / "home" / "runs").exists()


# Keep the CLI and MCP matrices smaller; composition tests cover every edge case.
SURFACE_INVALID = (
    [("held_out_frac", v) for v in [30, 0, 1, 1.5, -0.1]]
    + [("max_concurrency", v) for v in [0, -1, 1.5]]
    + [("blast_radius", v) for v in [-1, 1.5]]
    + [(f, v) for f in FIELDS for v in (True, "0.3", float("nan"), float("inf"))]
)


@pytest.mark.parametrize("field,value", SURFACE_INVALID)
def test_cli_rejects_invalid_ranges(tmp_path, capsys, no_execution, field, value):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec_dict({field: value})))
    commands = [
        ["plan"],
        ["plan", "--probe"],
        ["plan", "--baseline-sample", "1"],
        ["plan", "--probe", "--baseline-sample", "1"],
        ["evolve"],
        ["evolve", "--detach"],
    ]
    for command in commands:
        for as_json in (False, True):
            args = ["--store", str(tmp_path / "runs"), command[0], str(path),
                    *command[1:]]
            if as_json:
                args.append("--json")
            assert cli.main(args) == 2, args
            out, err = capsys.readouterr()
            if as_json:
                payload = json.loads(out)
                assert payload["ok"] is False
                message = payload["error"]
            else:
                assert out == ""
                message = err
            assert_field_error(message, field, value)


@pytest.mark.parametrize("field,value", SURFACE_INVALID)
def test_mcp_rejects_invalid_ranges(tmp_path, no_execution, field, value):
    tools = Tools(str(tmp_path / "runs"))
    spec = spec_dict({field: value})
    for out in (tools.plan(spec), tools.plan(spec, probe=True), tools.start(spec)):
        assert out["ok"] is False, out
        assert_field_error(out["error"], field, value)


@pytest.mark.parametrize("command", ["cli-plan", "cli-probe", "cli-evolve",
                                     "mcp-plan", "mcp-start"])
@pytest.mark.parametrize("field,value", [
    ("held_out_frac", 30), ("max_concurrency", 0), ("blast_radius", -1),
])
def test_policy_slot_surfaces_reject_invalid_ranges(tmp_path, capsys, no_execution,
                                                    command, field, value):
    data = policy_spec(evolve={field: value}).to_dict()
    store = str(tmp_path / "runs")
    if command.startswith("cli"):
        path = tmp_path / "policy.json"
        path.write_text(json.dumps(data))
        args = ["--store", store, "evolve" if command == "cli-evolve" else "plan",
                str(path), "--json"]
        if command == "cli-probe":
            args.append("--probe")
        assert cli.main(args) == 2
        out = json.loads(capsys.readouterr().out)
    else:
        tools = Tools(store)
        out = (tools.plan(data, probe=True) if command == "mcp-plan"
               else tools.start(data))
    assert out["ok"] is False, out
    assert_field_error(out["error"], field, value)


@pytest.mark.parametrize("knobs", VALID)
def test_cli_and_mcp_accept_valid_ranges(tmp_path, monkeypatch, capsys, knobs):
    from agentdescent import probe, runstore

    path = tmp_path / "spec.json"
    spec = spec_dict(knobs)
    path.write_text(json.dumps(spec))
    store = str(tmp_path / "runs")
    assert cli.main(["--store", store, "plan", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True
    monkeypatch.setattr(probe, "probe_payload", lambda spec: {"ok": True})
    assert cli.main(["--store", store, "plan", str(path), "--json", "--probe"]) == 0
    capsys.readouterr()
    tools = Tools(store)
    assert tools.plan(spec)["ok"] is True
    assert tools.plan(spec, probe=True)["ok"] is True

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        cli.main(["--store", store, "evolve", str(path)])
    with pytest.raises(ReachedCreate):
        tools.start(spec)
    assert not (tmp_path / "runs").exists()
