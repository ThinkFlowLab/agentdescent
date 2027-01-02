"""Text templates are validated before probing, baseline scoring or starting (#1463)."""

import json

import pytest

from agentdescent import EvolveSpec, SpecError, Task, algorithms, cli, compose
from agentdescent.mcp import Tools


BASE = "{skill}\n{prompt}\n"
INVALID = [
    (BASE + '{"answer": "..."}', '"answer"'),
    (BASE + "Use {output_format}", "{output_format}"),
    (BASE + "stray }", "Single '}'"),
    (BASE + "{skill", "invalid syntax"),
    (BASE + "{0}", "{0}"),
    (BASE + "{}", "{}"),
    (BASE + "{skill.missing}", "{skill.missing}"),
    (BASE + "{prompt!z}", "{prompt!z}"),
    (BASE + "{prompt:d}", "{prompt:d}"),
    (BASE + "{prompt:{missing}}", "{missing}"),
    (123, "must be a string"),
    (None, "must be a string"),
    (["{skill}", "{prompt}"], "must be a string"),
    ({"skill": "x"}, "must be a string"),
    (False, "must be a string"),
]
VALID = [
    "{skill}\n\n{prompt}",
    "{prompt} -> {skill}",
    BASE + 'Return JSON: {{"answer": "..."}}',
    BASE + "{skill!s} {prompt!r}",
    BASE + "{skill:.3}",
]
TEXT_ALGORITHMS = [None] + [a.name for a in algorithms.listing("text")]

calls = []


def recording_agent(prompt: str) -> str:
    calls.append(prompt)
    return prompt


def spec_dict(template=None, *, default=False, algorithm="gepa"):
    spec = {
        "kind": "text",
        "target": "Be helpful.",
        "data": {"inline": [{"prompt": f"q{i}", "gold": "a"} for i in range(8)]},
        "agent": {"ref": "tests.test_text_template_validation:recording_agent",
                  "call": False},
        "allow": ["tests."],
        "evolve": {"rounds": 1, "n_workers": 1, "seed": 0},
    }
    if algorithm is not None:
        spec["algorithm"] = algorithm
    if not default:
        spec["template"] = template
    return spec


def assert_error(message, detail):
    assert "template:" in message, message
    assert detail in message, message
    assert "{skill}" in message and "{prompt}" in message, message
    assert "{{" in message and "}}" in message, message
    assert "{tree_dir}" not in message, message
    assert "Traceback" not in message, message


@pytest.fixture
def no_execution(tmp_path, monkeypatch):
    from agentdescent import probe, runstore

    attempted = []
    calls.clear()

    def forbidden(*args, **kwargs):
        attempted.append(args)
        raise AssertionError("invalid template must not probe, score or create a run")

    monkeypatch.setattr(probe, "probe_payload", forbidden)
    monkeypatch.setattr(cli, "_seed_baseline_score", forbidden)
    for name in ("create", "launch", "execute"):
        monkeypatch.setattr(runstore, name, forbidden)
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    yield
    assert attempted == []
    assert calls == []
    assert not (tmp_path / "runs").exists()
    assert not (tmp_path / "home" / "runs").exists()


@pytest.mark.parametrize("template,detail", INVALID)
def test_cli_rejects_invalid_text_template(tmp_path, capsys, no_execution,
                                           template, detail):
    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec_dict(template)))
    store = str(tmp_path / "runs")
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
            args = ["--store", store, command[0], str(path), *command[1:]]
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
            assert_error(message, detail)


@pytest.mark.parametrize("template,detail", INVALID)
def test_mcp_rejects_invalid_text_template(tmp_path, no_execution, template, detail):
    tools = Tools(str(tmp_path / "runs"))
    spec = spec_dict(template)
    results = [tools.plan(spec), tools.plan(spec, probe=True), tools.start(spec)]
    for out in results:
        assert out["ok"] is False, out
        assert_error(out["error"], detail)
        assert out["error"] == results[0]["error"]


@pytest.mark.parametrize("algorithm", TEXT_ALGORITHMS)
@pytest.mark.parametrize("template", VALID + [None])
def test_valid_text_templates_render_for_every_algorithm(tmp_path, monkeypatch,
                                                         algorithm, template):
    from agentdescent import probe, runstore

    default = template is None
    spec = spec_dict(template, default=default, algorithm=algorithm)
    calls.clear()
    comp = compose(EvolveSpec.from_dict(spec))
    expected = ("{literal}\n\n{other}" if default else
                template.format(skill="{literal}", prompt="{other}"))
    assert comp.kwargs["run"]("{literal}", Task("t", "{other}")) == expected

    path = tmp_path / "spec.json"
    path.write_text(json.dumps(spec))
    store = str(tmp_path / "runs")
    monkeypatch.setattr(probe, "probe_payload", lambda spec: {"ok": True})
    assert cli.main(["--store", store, "plan", str(path), "--json", "--probe"]) == 0
    tools = Tools(store)
    assert tools.plan(spec)["ok"] is True

    class ReachedCreate(Exception):
        pass

    def reached(*args, **kwargs):
        raise ReachedCreate()

    monkeypatch.setattr(runstore, "create", reached)
    with pytest.raises(ReachedCreate):
        cli.main(["--store", store, "evolve", str(path)])
    with pytest.raises(ReachedCreate):
        tools.start(spec)


@pytest.mark.parametrize("algorithm", TEXT_ALGORITHMS)
def test_invalid_text_template_fails_before_resolving_agents(monkeypatch, algorithm):
    from agentdescent import evolvespec

    def forbidden(*args, **kwargs):
        raise AssertionError("invalid template must fail before resolving anything")

    monkeypatch.setattr(evolvespec, "_resolve", forbidden)
    with pytest.raises(SpecError) as err:
        compose(EvolveSpec.from_dict(spec_dict(BASE + "{missing}", algorithm=algorithm)))
    assert_error(str(err.value), "{missing}")


@pytest.mark.parametrize("template", ["", "{skill}", "{prompt}"])
def test_text_template_still_requires_both_slots(template):
    with pytest.raises(SpecError, match=r"template must contain \{skill\} and \{prompt\}"):
        compose(EvolveSpec.from_dict(spec_dict(template)))


def test_directory_kind_still_ignores_text_template(tmp_path):
    from tests.test_evolvespec import prompt_template_spec

    spec = prompt_template_spec(tmp_path)
    spec["template"] = 123
    assert compose(EvolveSpec.from_dict(spec)).kwargs["run"] is not None
