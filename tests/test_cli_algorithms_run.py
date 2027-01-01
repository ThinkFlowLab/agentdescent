"""``agentdescent algorithms run`` = init + plan in one step (#674)."""
from __future__ import annotations

import json
import os
from pathlib import Path

from agentdescent import cli


def _prompt_and_cases(tmp_path: Path, n: int = 8):
    prompt = tmp_path / "prompt.md"
    prompt.write_text("be terse\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(n)))
    return prompt, cases


def test_algorithms_run_writes_spec_and_plans(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "out.spec.json"
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "deepseek-v4-flash",
        "--base-url", "https://ark.cn-beijing.volces.com/api/coding/v3",
        "--out", str(out),
    ]) == 0
    captured = capsys.readouterr()
    assert f"wrote {out}" in captured.out
    # #1201: the next step is the preflight plus the per-call cap, not a bare
    # `evolve` that names neither.
    assert "next: agentdescent plan" in captured.out
    assert "--probe" in captured.out
    assert "--max-calls" in captured.out
    assert str(out) in captured.out
    spec = json.loads(out.read_text())
    assert spec["algorithm"] == "gepa"
    assert spec["kind"] == "text"
    assert spec["data"]["path"] == str(cases)
    # Did not start a run.
    assert not (tmp_path / ".agentdescent" / "runs").exists()
    assert "started" not in captured.out.lower()


def test_algorithms_run_default_out_path(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
    ]) == 0
    out = tmp_path / "agentdescent.gepa.spec.json"
    assert out.exists()
    assert json.loads(out.read_text())["algorithm"] == "gepa"
    printed = capsys.readouterr().out
    assert f"next: agentdescent plan {out.name} --probe" in printed
    assert f"then agentdescent evolve {out.name} --max-calls " in printed


def test_algorithms_run_json_one_object(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "s.json"
    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out),
    ]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["spec_path"] == str(out)
    assert payload["algorithm"]["name"] == "gepa"
    nxt = payload["next"]
    assert nxt.startswith(f"agentdescent plan {out} --probe, then ")
    assert f"agentdescent evolve {out} --max-calls " in nxt
    assert payload["tasks"] >= 4


def test_algorithms_run_unknown_name(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    assert cli.main([
        "algorithms", "run", "nope", str(prompt), str(cases),
    ]) == 2
    err = capsys.readouterr().err
    assert "unknown algorithm 'nope'" in err
    assert "agentdescent algorithms list" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_unknown_name_json(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    assert cli.main(["--json", "algorithms", "run", "nope", str(prompt)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"ok", "error"}
    assert payload["ok"] is False
    assert "unknown algorithm 'nope'" in payload["error"]
    assert "agentdescent algorithms list" in payload["error"]


def test_algorithms_run_kind_mismatch(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = tmp_path / "sk"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(8)))
    assert cli.main([
        "algorithms", "run", "gepa", str(skill), str(cases),
        "--model", "m",
    ]) == 2
    err = capsys.readouterr().err
    assert "'gepa' applies to kind ['text'], not 'skill_dir'" in err
    assert "evoskill" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_kind_mismatch_speaks_run_not_init(tmp_path, capsys, monkeypatch):
    # The name is positional: no phantom --algorithm flag, and the one-file
    # route is `algorithms run ... --kind text`, not `init` (#702).
    monkeypatch.chdir(tmp_path)
    skill = tmp_path / "sk"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    assert cli.main(["algorithms", "run", "gepa", str(skill)]) == 2
    err = capsys.readouterr().err
    assert "--algorithm" not in err
    assert "agentdescent init" not in err
    assert (
        f"agentdescent algorithms run gepa {skill / 'SKILL.md'} --kind text "
        "--model <model> [--base-url <url>]"
    ) in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_text_only_card_on_a_library_says_it_is_text_only(
        tmp_path, capsys, monkeypatch):
    # #846: "applies to kind ['text']" alone leaves a library user guessing
    # whether the card can see their skills at all; say the card is text-only
    # and keep naming the cards that do apply.
    monkeypatch.chdir(tmp_path)
    library = tmp_path / "library"
    for name in ("alpha", "beta"):
        (library / name).mkdir(parents=True)
        (library / name / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: d\n---\nbody\n")
    _prompt, cases = _prompt_and_cases(tmp_path)
    assert cli.main(["algorithms", "run", "gepa", str(library), str(cases),
                     "--kind", "skill_library", "--model", "m"]) == 2
    err = capsys.readouterr().err
    assert "'gepa' is text-only" in err
    assert "not a skill_library target" in err
    assert "archive_selection" in err and "evoskill" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_kind_mismatch_on_file_says_it_needs_a_directory(
        tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, _cases = _prompt_and_cases(tmp_path)
    assert cli.main(["--json", "algorithms", "run", "evoskill", str(prompt)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert set(payload) == {"ok", "error"} and payload["ok"] is False
    assert payload["error"].startswith("algorithm 'evoskill' applies to kind")
    assert "--algorithm" not in payload["error"]
    assert "is a file, so its kind is 'text'" in payload["error"]
    assert "needs a directory target" in payload["error"]


def test_algorithms_run_guessed_dir_kind_names_kind_flag(tmp_path, capsys, monkeypatch):
    # A directory's kind is only a guess; say so and name --kind (#702).
    from agentdescent import algorithms
    from agentdescent.algorithms import Algorithm, Overrides

    monkeypatch.chdir(tmp_path)
    algorithms.register(Algorithm(name="_agent_dir_only", summary="s",
                                  kinds=("agent_dir",), fidelity="preset",
                                  params=(), build=lambda ctx, p: Overrides()),
                        replace=True)
    try:
        skill = tmp_path / "sk"
        skill.mkdir()
        assert cli.main(["algorithms", "run", "_agent_dir_only", str(skill)]) == 2
        err = capsys.readouterr().err
        assert f"kind 'skill_dir' was guessed from {skill}" in err
        assert "pass --kind (one of ['agent_dir'])" in err
        # An explicit --kind is not a guess: no such hint.
        assert cli.main(["algorithms", "run", "_agent_dir_only", str(skill),
                         "--kind", "skill_dir"]) == 2
        assert "was guessed" not in capsys.readouterr().err
    finally:
        algorithms._REGISTRY.pop("_agent_dir_only")


def test_algorithms_run_kind_mismatch_json(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = tmp_path / "sk"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    assert cli.main(["--json", "algorithms", "run", "gepa", str(skill)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "kind" in payload["error"]


def test_algorithms_list_and_show_unchanged(capsys):
    assert cli.main(["algorithms", "list"]) == 0
    listed = capsys.readouterr().out
    assert "gepa" in listed and "rrsi" in listed
    assert cli.main(["algorithms", "show", "gepa"]) == 0
    assert "gepa" in capsys.readouterr().out


def _skill(tmp_path: Path) -> Path:
    skill = tmp_path / "sk"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    return skill


def test_algorithms_run_plan_failure_still_reports_written_spec(tmp_path, capsys, monkeypatch):
    # #688: the spec is on disk even when plan fails; plain mode must say so.
    # #692: a missing cases path the user passed is named in the tip.
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    missing = tmp_path / "missing.jsonl"
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(missing),
        "--model", "m", "--base-url", "https://example.test/v1",
    ]) == 2
    captured = capsys.readouterr()
    assert "wrote agentdescent.gepa.spec.json" in captured.out
    assert "does not exist" in captured.err
    assert "check the cases path you passed" in captured.err
    # #1382: the repair is the cases file, then the same preflight.
    assert (f"next: create {missing} (one JSON object per line with prompt/gold "
            "keys, at least 4 lines), then agentdescent plan "
            "agentdescent.gepa.spec.json --probe") in captured.out
    assert "next: fix agentdescent.gepa.spec.json" not in captured.out
    assert "then agentdescent plan agentdescent.gepa.spec.json\n" not in captured.out
    assert "agentdescent evolve" not in captured.out
    assert (tmp_path / "agentdescent.gepa.spec.json").exists()


def test_algorithms_run_group_kind_validated(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    assert cli.main(["algorithms", "--kind", "bogus", "run", "gepa", str(prompt)]) == 2
    err = capsys.readouterr().err
    assert "--kind must be one of" in err and "'bogus'" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_group_kind_validated_json(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    assert cli.main(["--json", "algorithms", "--kind", "bogus", "run", "gepa",
                     str(prompt)]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "--kind must be one of" in payload["error"]


def test_algorithms_run_agent_passthrough(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = _skill(tmp_path)
    _, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "s.json"
    rc = cli.main(["algorithms", "run", "evoskill", str(skill), str(cases),
                   "--agent", "dsh", "--out", str(out)])
    # Plan may still exit 2 when `dsh` is not on PATH; the agent must be written.
    assert rc in (0, 2)
    assert out.exists()
    capsys.readouterr()
    spec = json.loads(out.read_text())
    assert spec["agent"] == {"ref": "dsh"}
    assert spec["algorithm"] == {"name": "evoskill", "params": {"batch_size": 1}}


def test_algorithms_run_param_hyphen_alias(tmp_path, capsys, monkeypatch):
    """#876: `--param batch-size=2` is the same as `batch_size=2`."""
    monkeypatch.chdir(tmp_path)
    skill = _skill(tmp_path)
    _, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "s.json"
    rc = cli.main(["algorithms", "run", "evoskill", str(skill), str(cases),
                   "--param", "batch-size=2", "--out", str(out)])
    assert rc in (0, 2)
    capsys.readouterr()
    spec = json.loads(out.read_text())
    assert spec["algorithm"]["params"]["batch_size"] == 2


def test_algorithms_run_param_choice_hyphen_alias(tmp_path, capsys, monkeypatch):
    """#888: `--param sampling=sigmoid-novelty` stores the canonical choice."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "s.json"
    rc = cli.main(["algorithms", "run", "archive_selection", str(prompt), str(cases),
                   "--param", "sampling=sigmoid-novelty",
                   "--model", "m", "--base-url", "https://example.test/v1",
                   "--out", str(out)])
    assert rc in (0, 2)
    capsys.readouterr()
    spec = json.loads(out.read_text())
    params = spec["algorithm"]["params"] if isinstance(spec["algorithm"], dict) else None
    assert params is not None and params["sampling"] == "sigmoid_novelty"


def test_algorithms_run_invalid_choice_names_near_miss(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    assert cli.main(["algorithms", "run", "archive_selection", str(prompt), str(cases),
                     "--param", "sampling=novlty"]) == 2
    err = capsys.readouterr().err
    assert "must be one of" in err and "did you mean 'novelty'?" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_unknown_param_names_near_miss(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = _skill(tmp_path)
    assert cli.main(["algorithms", "run", "evoskill", str(skill),
                     "--param", "bacth_size=1"]) == 2
    err = capsys.readouterr().err
    assert "no parameter" in err and "did you mean 'batch_size'?" in err
    assert not list(tmp_path.glob("agentdescent.*.spec.json"))


def test_algorithms_run_agent_mismatch_refused(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    skill = _skill(tmp_path)
    out = tmp_path / "s.json"
    assert cli.main(["algorithms", "run", "evoskill", str(skill),
                     "--agent", "openai_compatible", "--out", str(out)]) == 2
    assert "--agent openai_compatible" in capsys.readouterr().err
    assert not out.exists()

def test_algorithms_run_omitted_cases_tips_third_arg(tmp_path, capsys, monkeypatch):
    # #692: default eval/cases.jsonl missing → tip the optional third argument.
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    out = tmp_path / "o.json"
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out),
    ]) == 2
    captured = capsys.readouterr()
    assert f"wrote {out}" in captured.out
    assert "does not exist" in captured.err
    assert "pass a cases.jsonl as the third argument" in captured.err
    assert "agentdescent algorithms run --help" in captured.err
    assert out.exists()


def test_algorithms_run_omitted_cases_tips_third_arg_json(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "p.md"
    prompt.write_text("x\n")
    out = tmp_path / "o.json"
    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out),
    ]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["spec"] == str(out)
    # #694: same keys as the failed-plan shape, and never `evolve` next.
    assert payload["spec_path"] == str(out)
    # #1382: the default cases path is what needs creating.
    assert payload["next"] == (
        "create eval/cases.jsonl (one JSON object per line with prompt/gold "
        f"keys, at least 4 lines), then agentdescent plan {out} --probe")
    assert payload["next"] != f"agentdescent plan {out}"
    assert "pass a cases.jsonl as the third argument" in payload["error"]
    assert "does not exist" in payload["error"]


def test_algorithms_run_failed_plan_json_next_is_plan_not_evolve(
        tmp_path, capsys, monkeypatch):
    # #694: plan refuses the spec (too few cases); `next` must not say evolve.
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path, n=1)
    out = tmp_path / "s.json"
    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out),
    ]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "at least 4 tasks" in payload["error"]
    assert payload["spec_path"] == str(out)
    # #1382: too few cases is fixed in the cases file, not the spec.
    assert payload["next"] == (
        f"add cases to {cases} until it has at least 4, then "
        f"agentdescent plan {out} --probe")
    assert "evolve" not in payload["next"]
    assert out.exists()


def test_algorithms_run_failed_plan_plain_next_is_plan(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path, n=1)
    out = tmp_path / "s.json"
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out),
    ]) == 2
    captured = capsys.readouterr()
    assert f"wrote {out}" in captured.out
    assert "at least 4 tasks" in captured.err
    assert (f"next: add cases to {cases} until it has at least 4, then "
            f"agentdescent plan {out} --probe") in captured.out
    assert f"next: fix {out}" not in captured.out
    assert f"then agentdescent plan {out}\n" not in captured.out
    assert "agentdescent evolve" not in captured.out


def test_algorithms_run_resolves_a_case_variant_to_the_registered_name(
        tmp_path, capsys, monkeypatch):
    # #696: `algorithms run GEPA` failed as unknown; it now writes the
    # canonical name into the spec and the default file name.
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    assert cli.main([
        "algorithms", "run", "GEPA", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
    ]) == 0
    out = tmp_path / "agentdescent.gepa.spec.json"
    assert out.exists()
    assert json.loads(out.read_text())["algorithm"] == "gepa"
    printed = capsys.readouterr().out
    assert f"next: agentdescent plan {out.name} --probe" in printed
    assert f"then agentdescent evolve {out.name} --max-calls " in printed


def test_algorithms_run_plan_failure_keeps_backup_note(tmp_path, capsys, monkeypatch):
    """A failed plan still says where the overwritten spec went (#749)."""
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("be terse\n")
    out = tmp_path / "out.spec.json"
    out.write_text('{"edited": 1}\n')
    # No cases.jsonl: the spec is written, then plan refuses it.
    assert cli.main(["algorithms", "run", "gepa", str(prompt),
                     "--out", str(out)]) == 2
    captured = capsys.readouterr()
    backup = f"{out}.bak-0"
    assert Path(backup).read_text() == '{"edited": 1}\n'
    assert f"wrote {out}" in captured.out
    assert f"note: {out} already existed" in captured.out
    assert backup in captured.out
    assert "error:" in captured.err


def test_algorithms_run_plan_failure_json_has_notes(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt = tmp_path / "prompt.md"
    prompt.write_text("be terse\n")
    out = tmp_path / "out.spec.json"
    out.write_text('{"edited": 1}\n')
    assert cli.main(["algorithms", "run", "gepa", str(prompt),
                     "--out", str(out), "--json"]) == 2
    obj = json.loads(capsys.readouterr().out)
    assert obj["ok"] is False
    assert isinstance(obj["warnings"], list)
    assert any(f"{out}.bak-0" in n for n in obj["notes"])
    assert not any(k.startswith("_") for k in obj)


def test_algorithms_run_probe_success_next_is_capped_evolve_only(
        tmp_path, capsys, monkeypatch):
    """#1301: after a successful --probe, next is the capped evolve only, like plan --probe."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "out.spec.json"
    monkeypatch.setattr(
        cli, "_probe_if_asked",
        lambda a, spec: {"ok": True, "rows": [
            {"field": "agent", "state": "ok", "model": "m"}]})
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out), "--probe",
    ]) == 0
    printed = capsys.readouterr().out
    nxt = [line for line in printed.splitlines() if line.startswith("next:")]
    assert nxt, printed
    line = nxt[-1]
    assert line.startswith(f"next: agentdescent evolve {out} --max-calls "), line
    assert "--probe" not in line
    assert "then: " not in printed

    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out), "--probe",
    ]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["ready"] is True
    assert payload["probe"]["ok"] is True
    assert payload["next"].startswith(f"agentdescent evolve {out} --max-calls ")
    assert "--probe" not in payload["next"]


def test_algorithms_run_probe_refusal_keeps_repair_next(
        tmp_path, capsys, monkeypatch):
    """#1301: a refused --probe still names the repair, not evolve."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "out.spec.json"
    repair = ("renew the subscription at the provider, or point api_key_env / "
              "model at another plan")
    monkeypatch.setattr(
        cli, "_probe_if_asked",
        lambda a, spec: {
            "ok": False,
            "rows": [{"field": "agent", "state": "failed", "model": "m",
                      "next": repair}],
        })
    assert cli.main([
        "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out), "--probe",
    ]) == 1
    captured = capsys.readouterr()
    printed = captured.out
    nxt = [line for line in printed.splitlines() if line.startswith("next:")]
    assert nxt, printed
    assert nxt[-1] == f"next: {repair}"
    assert f"then: agentdescent plan {out} --probe" in printed
    assert "evolve" not in nxt[-1]

    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out), "--probe",
    ]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["ready"] is False
    assert payload["next"] == repair
    assert "evolve" not in payload["next"]



def test_algorithms_run_json_keeps_plan_notes(tmp_path, capsys, monkeypatch):
    """Successful --json keeps plan notes and init's .bak-N note (#1368)."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "skillopt.spec.json"
    out.write_text('{"edited": 1}\n')
    assert cli.main([
        "algorithms", "run", "skillopt", str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--out", str(out), "--json",
    ]) == 0
    obj = json.loads(capsys.readouterr().out)
    assert obj["ok"] is True
    notes = obj["notes"]
    assert any("algorithm skillopt: a strict full-held-out gate" in n for n in notes)
    assert any(f"{out}.bak-0" in n for n in notes)
    assert not any(k.startswith("_") for k in obj)
    # plan --json is unchanged and is a subset of algorithms run --json notes.
    assert cli.main(["plan", str(out), "--json"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert any("algorithm skillopt: a strict full-held-out gate" in n
               for n in plan["notes"])
    for n in plan["notes"]:
        assert n in notes


def _no_frontmatter_library(tmp_path: Path) -> Path:
    root = tmp_path / "lib"
    for name in ("csv-total", "csv-mean"):
        skill = root / name
        skill.mkdir(parents=True)
        (skill / "SKILL.md").write_text(f"# {name}\nsum the column\n")
    return root


def _workspace_cli_on_path(tmp_path: Path, monkeypatch) -> Path:
    """Put a stub ``claude`` on PATH so plan can succeed without a host CLI.

    ``algorithms run`` plans before it returns, and plan hard-refuses a
    skill_library spec whose worker CLI is not installed (#346). CI has no
    claude/codex/dsh/opencode, so this row failed there with exit 2 before
    the evoskill plan notes under test could appear (#1368).
    """
    binary = tmp_path / "bin" / "claude"
    binary.parent.mkdir()
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)
    monkeypatch.setenv(
        "PATH", str(binary.parent) + os.pathsep + os.environ.get("PATH", ""))
    return binary


def test_algorithms_run_json_lists_every_evoskill_plan_note(
        tmp_path, capsys, monkeypatch):
    """Human '+N more; --json lists every note' is true for evoskill (#1368)."""
    monkeypatch.chdir(tmp_path)
    _workspace_cli_on_path(tmp_path, monkeypatch)
    lib = _no_frontmatter_library(tmp_path)
    _, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "evoskill.spec.json"
    args = [
        "algorithms", "run", "evoskill", str(lib), str(cases),
        "--kind", "skill_library",
        "--model", "m", "--base-url", "https://example.test/v1",
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ]
    assert cli.main(args) == 0
    human = capsys.readouterr()
    assert "algorithm evoskill: a bounded top-K frontier" in human.out
    assert "--json lists every note" in human.out
    assert cli.main(args + ["--json"]) == 0
    obj = json.loads(capsys.readouterr().out)
    notes = obj["notes"]
    assert any("algorithm evoskill: a bounded top-K frontier" in n for n in notes)
    assert any("layout=LIBRARY" in n for n in notes)
    assert any("the per-skill SKILL.md gate is off" in n for n in notes)


def test_algorithms_run_call_false_refusal_names_the_call_false_edit(
        tmp_path, capsys, monkeypatch):
    # A `module:attribute` ref that is the callable itself (the offline text
    # agent) is written with the default call: true; plan refuses it and says
    # "set call=False". `next` must name that edit of the written spec, in
    # human and --json output alike, not a bare `plan --probe` that fails again.
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / "spec.json"
    argv = ["algorithms", "run", "gepa", str(prompt), str(cases),
            "--agent", "agentdescent.demo:offline_text_agent", "--out", str(out)]
    assert cli.main(argv) == 2
    captured = capsys.readouterr()
    expected = (f'set "call": false on "agent" in {out} '
                f'({{"agent": {{"ref": "agentdescent.demo:offline_text_agent", '
                f'"call": false}}}}), then agentdescent plan {out} --probe')
    assert f"next: {expected}" in captured.out
    assert f"next: fix {out}" not in captured.out
    assert cli.main(["--json", *argv]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["next"] == expected
    assert not any(k.startswith("_") for k in payload)
