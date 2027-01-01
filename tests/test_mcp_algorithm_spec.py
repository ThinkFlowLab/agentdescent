"""MCP ``algorithm_spec`` = ``algorithms run --json`` for hosts (#723)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, Tools, _mcp_gate_wording

@pytest.fixture(autouse=True)
def _write_allowlist(tmp_path, monkeypatch):
    """The tool honours the operator's allowlist (#1018): allow the run dir."""
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))


_FLAGS = dict(model="deepseek-v4-flash",
              base_url="https://ark.cn-beijing.volces.com/api/coding/v3")


def _prompt_and_cases(tmp_path: Path, n: int = 8):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("be terse\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(n)))
    return prompt, cases


def test_builds_plans_and_returns_a_startable_spec(tmp_path):
    prompt, cases = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec("GEPA", str(prompt), str(cases),
                                   params={"seed": 3}, rounds=1, workers=1, **_FLAGS)
    assert r["ok"] is True, r
    out = tmp_path / "agentdescent.gepa.spec.json"
    assert r["spec_path"] == str(out) and out.exists()
    assert r["algorithm"]["name"] == "gepa" and r["algorithm"]["params"]["seed"] == 3
    assert r["estimate"]["rounds"] == 1 and r["estimate"]["n_workers"] == 1
    spec = r["spec"]
    assert spec["algorithm"] == {"name": "gepa", "params": {"seed": 3}}
    assert spec["target"] == str(prompt) and spec["data"]["path"] == str(cases)
    assert "start" in r["next"]
    bound = r["estimate"]["agent_calls_upper_bound"]
    assert bound > 0
    assert "probe=true" in r["next"]
    assert f"max_calls={bound}" in r["next"]
    assert "do not start" in r["next"]
    assert r["next"].startswith("show the user this estimate; after their yes, ")
    assert not any(k.startswith("_") for k in r)
    # The returned dict plans the same way through the MCP plan tool.
    planned = Tools(None).plan(spec)
    assert planned["ok"] is True
    assert "probe=true" in planned["next"]
    assert f"max_calls={bound}" in planned["next"]


def test_relative_paths_are_absolutised_and_default_out_is_beside_target(
        tmp_path, monkeypatch):
    prompt, cases = _prompt_and_cases(tmp_path)
    monkeypatch.chdir(tmp_path)
    r = Tools(None).algorithm_spec("rrsi", "prompt.md", "cases.jsonl", **_FLAGS)
    assert r["ok"] is True, r
    assert r["spec_path"] == str(tmp_path / "agentdescent.rrsi.spec.json")
    assert r["spec"]["target"] == str(prompt)


def test_directory_target_spec_is_not_written_inside_it(tmp_path):
    skill = tmp_path / "myskill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    _, cases = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec("archive_selection", str(skill), str(cases),
                                   agent="claude_code")
    assert r.get("spec_path") == str(tmp_path / "agentdescent.archive_selection.spec.json")
    assert sorted(p.name for p in skill.iterdir()) == ["SKILL.md"]


def test_refusals_match_the_cli_and_write_nothing(tmp_path):
    prompt, cases = _prompt_and_cases(tmp_path)
    t = Tools(None)
    assert "unknown algorithm" in t.algorithm_spec("nope", str(prompt))["error"]
    assert "needs a directory target" in t.algorithm_spec(
        "evoskill", str(prompt), str(cases))["error"]
    assert "no parameter" in t.algorithm_spec(
        "gepa", str(prompt), str(cases), params={"bogus": 1})["error"]
    assert "params must be an object" in t.algorithm_spec(
        "gepa", str(prompt), str(cases), params=[1])["error"]
    kind_err = t.algorithm_spec(
        "gepa", str(prompt), str(cases), kind="nope")["error"]
    assert "kind must be one of" in kind_err
    assert "--kind" not in kind_err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_missing_cases_names_the_field_not_a_positional(tmp_path):
    prompt, _ = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec("gepa", str(prompt), str(tmp_path / "nope.jsonl"),
                                   **_FLAGS)
    assert r["ok"] is False and "does not exist" in r["error"]
    assert "third argument" not in r["error"] and "`cases`" in r["error"]
    assert "spec" not in r       # no path string masquerading as the spec dict
    assert r["spec_path"].endswith("agentdescent.gepa.spec.json")
    # #1305: the failed path names the MCP plan retry, not a CLI verb.
    # #1382: and the cases file as the repair, not the spec.
    assert r["next"] == (
        f"create {tmp_path / 'nope.jsonl'} (one JSON object per line with "
        "prompt/gold keys, at least 4 lines), then call plan with the written "
        "spec and probe=true; if that refuses, follow its next and do not start")
    assert "fix the written spec" not in r["next"]
    assert "agentdescent plan" not in r["next"]
    assert "evolve" not in r["next"]
    assert "call start" not in r["next"]


def test_failed_plan_next_is_mcp_plan_probe_not_cli(tmp_path):
    """#1305: a plan refusal (too few cases) also rewrites the CLI retry."""
    prompt, cases = _prompt_and_cases(tmp_path, n=1)
    r = Tools(None).algorithm_spec("gepa", str(prompt), str(cases), **_FLAGS)
    assert r["ok"] is False and "at least 4 tasks" in r["error"], r
    assert r["spec_path"].endswith("agentdescent.gepa.spec.json")
    # #1382: too few cases is a cases-file repair, not a spec edit.
    assert r["next"] == (
        f"add cases to {cases} until it has at least 4, then call plan with "
        "the written spec and probe=true; if that refuses, follow its next "
        "and do not start")
    assert "fix the written spec" not in r["next"]
    assert "agentdescent plan" not in r["next"]
    assert "evolve" not in r["next"]
    assert "call start" not in r["next"]


def test_missing_cases_with_placeholders_names_both_repairs(tmp_path, monkeypatch):
    """#1382: a missing cases file is named even when model/URL are unfilled."""
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    prompt, _ = _prompt_and_cases(tmp_path)
    missing = tmp_path / "nope.jsonl"
    r = Tools(None).algorithm_spec("gepa", str(prompt), str(missing))
    assert r["ok"] is False, r
    if "placeholder" not in json.dumps(r):
        pytest.skip("no placeholder starter on this machine's provider keys")
    assert r["next"].startswith(f"create {missing} ("), r["next"]
    assert "re-call algorithm_spec with `model` and `base_url`" in r["next"]
    assert "agentdescent plan" not in r["next"]


def test_same_object_as_algorithms_run_json(tmp_path, capsys):
    """Shared plan payload matches; MCP missing-key warnings use Path A (#1329)."""
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "cli.spec.json"
    assert cli.main(["--json", "algorithms", "run", "gepa", str(prompt), str(cases),
                     "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
                     "--out", str(out)]) == 0
    from_cli = json.loads(capsys.readouterr().out)
    r = Tools(None).algorithm_spec("gepa", str(prompt), str(cases),
                                   out=str(tmp_path / "mcp.spec.json"), **_FLAGS)
    for key in ("ok", "tasks", "algorithm", "estimate"):
        assert r[key] == from_cli[key], key
    # #1329: MCP rewrites missing-key warnings (and any notes) through
    # `_mcp_gate_wording` to Path A (`doctor`, `key_env`). CLI
    # `algorithms run --json` still names `agentdescent doctor` /
    # `--key-env NAME`.
    for key in ("warnings", "notes"):
        raw = from_cli[key]
        if isinstance(raw, list):
            assert r[key] == [
                _mcp_gate_wording(item) if isinstance(item, str) else item
                for item in raw
            ], key
        elif isinstance(raw, str):
            assert r[key] == _mcp_gate_wording(raw), key
        else:
            assert r[key] == raw, key
    cli_warns = " ".join(w for w in from_cli["warnings"] if isinstance(w, str))
    mcp_warns = " ".join(w for w in r["warnings"] if isinstance(w, str))
    if "pass `--key-env NAME`" in cli_warns:
        assert "`agentdescent doctor`" in cli_warns
        assert "re-call algorithm_spec with `key_env`" not in cli_warns
        assert "call `doctor` for the ones it knows" in mcp_warns
        assert "re-call algorithm_spec with `key_env`" in mcp_warns
        assert "--key-env" not in mcp_warns
        assert "agentdescent doctor" not in mcp_warns


def test_description_is_written_for_the_model():
    text = TOOL_DESCRIPTIONS["algorithm_spec"]
    assert "algorithms run" in text and "start" in text and "never guess" in text
    # #1228: the tool itself still only builds + plans; the description must
    # require a follow-up probe and a capped start, not a bare start.
    assert "probe=true" in text and "max_calls" in text
    # #1305: a failed plan's next is the plan tool, not a CLI command.
    assert "not a CLI `plan` command" in text


def test_params_object_is_passed_through_not_re_split(tmp_path):
    # #729: params used to be re-encoded as `--param k=v` strings, so a key
    # with `=` was split and an empty key's error named the CLI flag.
    prompt, cases = _prompt_and_cases(tmp_path)
    t = Tools(None)
    r = t.algorithm_spec("gepa", str(prompt), str(cases),
                         params={"seed=9": 3}, **_FLAGS)
    assert r["ok"] is False and "'seed=9'" in r["error"], r
    assert "expected int" not in r["error"]
    r = t.algorithm_spec("gepa", str(prompt), str(cases), params={"": 1}, **_FLAGS)
    assert r["ok"] is False and "params key" in r["error"]
    assert "--param" not in r["error"]
    r = t.algorithm_spec("gepa", str(prompt), str(cases),
                         params={"seed": 1, " seed ": 2}, **_FLAGS)
    assert r["ok"] is False and "more than once" in r["error"]
    assert "--param" not in r["error"]
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))
    # Names are stripped like the CLI's `--param`.
    r = t.algorithm_spec("gepa", str(prompt), str(cases),
                         params={" seed ": 4}, rounds=1, workers=1, **_FLAGS)
    assert r["ok"] is True and r["spec"]["algorithm"]["params"] == {"seed": 4}, r



def test_algorithm_spec_includes_plan_notes(tmp_path):
    """MCP algorithm_spec keeps plan notes, same as algorithms run --json (#1368)."""
    prompt, cases = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "skillopt", str(prompt), str(cases),
        out=str(tmp_path / "skillopt.spec.json"), **_FLAGS)
    assert r["ok"] is True, r
    assert any("algorithm skillopt: a strict full-held-out gate" in n
               for n in r["notes"])
    assert not any(k.startswith("_") for k in r)


def test_call_false_refusal_next_names_the_edit_in_tool_wording(tmp_path):
    prompt, cases = _prompt_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "gepa", str(prompt), str(cases),
        agent="agentdescent.demo:offline_text_agent")
    assert r["ok"] is False and "set call=False" in r["error"], r
    out = r["spec_path"]
    assert r["next"] == (
        f'set "call": false on "agent" in {out} '
        f'({{"agent": {{"ref": "agentdescent.demo:offline_text_agent", '
        f'"call": false}}}}), then call plan with the written spec and '
        "probe=true; if that refuses, follow its next and do not start")
    assert "agentdescent plan" not in r["next"]
