"""`plan` errors are human-readable unless --json is asked for (#551)."""
import json

import pytest

from agentdescent import cli


def _spec(tmp_path):
    data = tmp_path / "cases.jsonl"
    data.write_text("".join(json.dumps({"prompt": f"q{i}", "gold": "a"}) + "\n"
                            for i in range(10)))
    path = tmp_path / "spec.json"
    path.write_text(json.dumps({"kind": "text", "target": "instruction",
                                "data": {"path": str(data)},
                                "agent": "openai_compatible"}))
    return str(path)


@pytest.mark.parametrize("flags", [["--algorithm", "bogus"],
                                   ["--algorithm", "gepa", "--param", "nope=1"]])
def test_plan_error_is_a_stderr_line_without_json(tmp_path, capsys, flags):
    assert cli.main(["plan", _spec(tmp_path), *flags]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("error: ")


@pytest.mark.parametrize("flags", [["--algorithm", "bogus"],
                                   ["--algorithm", "gepa", "--param", "nope=1"]])
def test_plan_error_stays_json_with_json(tmp_path, capsys, flags):
    assert cli.main(["plan", _spec(tmp_path), *flags, "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]


def _few_tasks_spec(tmp_path, n=3):
    data = tmp_path / "few.jsonl"
    data.write_text("".join(json.dumps({"prompt": f"q{i}", "gold": "a"}) + "\n"
                            for i in range(n)))
    path = tmp_path / "few.json"
    path.write_text(json.dumps({"kind": "text", "target": "instruction",
                                "data": {"path": str(data)}, "score": "contains",
                                "agent": "echo", "reflect": "echo"}))
    return str(path)


def test_plan_hard_check_is_a_stderr_line_without_json(tmp_path, capsys):
    # A spec that compiles but fails a hard check (#343 too few tasks) (#553).
    assert cli.main(["plan", _few_tasks_spec(tmp_path)]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("error: ")
    assert "plan saw 3" in err


def test_plan_hard_check_stays_json_with_json(tmp_path, capsys):
    assert cli.main(["plan", _few_tasks_spec(tmp_path), "--json"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "plan saw 3" in payload["error"]


def test_unreadable_plan_spec_stays_json_with_json(tmp_path, capsys):
    # A missing spec file failed before the guard, so `--json` got a bare
    # stderr line instead of the JSON error object (#648).
    missing = str(tmp_path / "missing.yaml")
    assert cli.main(["plan", missing, "--json"]) == 2
    out, err = capsys.readouterr()
    payload = json.loads(out)
    assert payload["ok"] is False
    assert "missing.yaml" in payload["error"]
    assert err == ""


def test_malformed_plan_spec_stays_json_with_json(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert cli.main(["--json", "plan", str(bad)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["error"]


def test_unreadable_plan_spec_is_a_stderr_line_without_json(tmp_path, capsys):
    assert cli.main(["plan", str(tmp_path / "missing.yaml")]) == 2
    out, err = capsys.readouterr()
    assert out == ""
    assert err.startswith("error: spec ")


# Hand-edited specs must reject invalid rounds and workers before a run exists (#1456).
def _count_spec(tmp_path, counts):
    path = tmp_path / "counts.json"
    path.write_text(json.dumps({
        "kind": "text", "target": "Be helpful.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "a"} for i in range(8)]},
        "agent": "echo",
        "evolve": {"seed": 0, **counts},
    }))
    return str(path)


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("command", ["plan", "evolve", "evolve-detach"])
@pytest.mark.parametrize("field", ["rounds", "n_workers"])
@pytest.mark.parametrize("value", [0, -1, 1.5, True, False, "2"])
def test_cli_rejects_invalid_rounds_and_workers_before_creating_run(
        tmp_path, monkeypatch, capsys, field, value, command, as_json):
    from agentdescent import runstore

    store = tmp_path / "runs"
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid counts must not create or launch a run")

    monkeypatch.setattr(runstore, "create", forbidden)
    monkeypatch.setattr(runstore, "launch", forbidden)
    path = _count_spec(tmp_path, {field: value})
    args = ["--store", str(store), command.split("-")[0], path]
    if command == "evolve-detach":
        args.append("--detach")
    if as_json:
        args.append("--json")
    assert cli.main(args) == 2
    out, err = capsys.readouterr()
    message = json.loads(out)["error"] if as_json else err
    assert f"evolve.{field}: must be an integer >= 1, got {value!r}" in message
    if as_json:
        assert json.loads(out)["ok"] is False
    else:
        prefix = "error: " if command == "plan" else "spec error: "
        assert out == "" and err.startswith(prefix)
    assert not store.exists()
    assert not (tmp_path / "home" / "runs").exists()


@pytest.mark.parametrize("counts", [
    {}, {"rounds": 1, "n_workers": 1}, {"rounds": 2, "n_workers": 3},
    {"rounds": None, "n_workers": None},
])
def test_cli_accepts_valid_rounds_and_workers(tmp_path, monkeypatch, capsys, counts):
    from agentdescent import runstore

    store = tmp_path / "runs"
    path = _count_spec(tmp_path, counts)
    assert cli.main(["--store", str(store), "plan", path, "--json"]) == 0
    planned = json.loads(capsys.readouterr().out)
    assert planned["ok"] is True

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        cli.main(["--store", str(store), "evolve", path])
    assert not store.exists()


# prompt_template validation on every CLI planning and launch path (#1455).
@pytest.mark.parametrize("kind", ["skill_dir", "skill_library", "agent_dir"])
@pytest.mark.parametrize("index", range(4))
def test_cli_rejects_invalid_prompt_template_before_probe_or_run(
        tmp_path, monkeypatch, capsys, kind, index):
    from agentdescent import probe, runstore
    from tests.test_evolvespec import (
        INVALID_PROMPT_TEMPLATES, assert_prompt_template_error, prompt_template_spec,
    )

    calls = []

    def forbidden(*args, **kwargs):
        calls.append(args)
        raise AssertionError("invalid prompt_template must not probe or create a run")

    monkeypatch.setattr(probe, "probe_payload", forbidden)
    monkeypatch.setattr(runstore, "create", forbidden)
    monkeypatch.setattr(runstore, "launch", forbidden)
    monkeypatch.setattr(runstore, "execute", forbidden)
    home = tmp_path / "home"
    monkeypatch.setenv("AGENTDESCENT_HOME", str(home))
    store = tmp_path / "runs"
    template, detail = INVALID_PROMPT_TEMPLATES[index]
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(prompt_template_spec(tmp_path, kind, template)))
    for command in (["plan"], ["plan", "--probe"], ["evolve"], ["evolve", "--detach"]):
        for as_json in (False, True):
            args = ["--store", str(store), command[0], str(path), *command[1:]]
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
            assert_prompt_template_error(message, detail)
    assert calls == []
    assert not store.exists()
    assert not (home / "runs").exists()


@pytest.mark.parametrize("kind", ["skill_dir", "skill_library", "agent_dir"])
@pytest.mark.parametrize("template", [
    "{prompt}", "{tree_dir}", "{name}", "{{literal}}", None, "",
])
def test_cli_accepts_valid_prompt_templates(tmp_path, monkeypatch, capsys, kind, template):
    from agentdescent import probe, runstore
    from tests.test_evolvespec import prompt_template_spec

    probed = []

    def fake_probe(spec):
        probed.append(spec.prompt_template)
        return {"ok": True}

    monkeypatch.setattr(probe, "probe_payload", fake_probe)
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(prompt_template_spec(tmp_path, kind, template)))
    store = str(tmp_path / "runs")
    for flags in ([], ["--probe"]):
        assert cli.main(["--store", store, "plan", str(path), "--json", *flags]) == 0
        assert json.loads(capsys.readouterr().out)["ok"] is True
    assert probed == [template]

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    monkeypatch.setattr(runstore, "create", reached)
    for flags in ([], ["--detach"]):
        with pytest.raises(ReachedCreate):
            cli.main(["--store", store, "evolve", str(path), *flags])
