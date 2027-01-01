"""The first-run surfaces name the probe and the per-call cap (#1201).

#1166 / #1184 added the per-call cap (`agentdescent evolve --max-calls` /
`--max-usd`), and `docs/start.md` documents it. The surfaces a new user or host
agent actually follows did not name it: the shared host skill, the
plugin-quickstart habits, the budget paragraph in `docs/plugins.md`, and the
`next:` line `algorithms run` / `demo --algorithm` print. A first real run is
started from those lines, so the preflight and the cap have to be readable
there, together with the `--budget` overshoot warning they do not replace.

The rendered plugin copies are not compared here: `tests/test_integrations.py`
re-renders and diffs them already, and these rows only pin the words a reader
sees.
"""

import io
import json
import os
import re
from contextlib import redirect_stdout

import pytest

from agentdescent import cli
from agentdescent.integrations import ALGORITHMS_COMMAND, EVOLVE_COMMAND, skill_text

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALGORITHMS = ("gepa", "archive_selection")


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as fh:
        return fh.read()


def _run(argv):
    buf = io.StringIO()
    with redirect_stdout(buf):
        code = cli.main(argv)
    return code, buf.getvalue()


def _prompt_and_cases(tmp_path):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Answer the question.\n", encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(4)),
        encoding="utf-8")
    return prompt, cases


def test_shared_host_skill_names_the_per_call_cap():
    text = skill_text()
    assert "--max-calls" in text
    assert "--max-usd" in text
    assert "--probe" in text            # the preflight stays the first step


def test_slash_commands_name_the_probe_and_the_cap():
    """#1228: /evolve and /algorithms run must name the same first-run
    preflight and per-call cap as SKILL.md / the CLI next: line."""
    for text in (EVOLVE_COMMAND, ALGORITHMS_COMMAND):
        assert "probe" in text
        assert "max_calls" in text or "--max-calls" in text
    run_branch = ALGORITHMS_COMMAND.split("**`run", 1)[1]
    assert "probe" in run_branch
    assert "--max-calls" in run_branch
    assert "max_calls" in run_branch
    # The run branch must not still tell the host to start from
    # algorithm_spec / a bare algorithms run with no cap.
    assert "then `evolve` after yes" not in run_branch


def test_plugin_quickstart_habits_name_the_per_call_cap():
    text = _read("docs", "plugin-quickstart.md")
    assert "--max-calls" in text
    assert "--max-usd" in text
    assert "overshoot" in text          # the weaker cap keeps its warning


def test_plugins_budget_paragraph_names_the_per_call_cap():
    text = _read("docs", "plugins.md")
    budget = text.split("A dollar budget", 1)[1].split("\n## ", 1)[0]
    assert "--max-calls" in budget
    assert "overshoot" in budget


@pytest.mark.parametrize("name", ALGORITHMS)
def test_algorithms_run_next_names_the_probe_then_the_cap(tmp_path, monkeypatch, name):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / f"{name}.spec.json"
    code, text = _run([
        "algorithms", "run", name, str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ])
    assert code == 0, text
    nxt = [line for line in text.splitlines() if line.startswith("next:")]
    assert nxt, text
    line = nxt[-1]
    assert "plan" in line and "--probe" in line
    # The cap is the plan's own upper bound, not a placeholder.
    bound = re.search(r"up to (\d+) agent calls", text)
    assert bound, text
    assert f"--max-calls {bound.group(1)}" in line

    code, text = _run([
        "--json", "algorithms", "run", name, str(prompt), str(cases),
        "--model", "m", "--base-url", "https://example.test/v1",
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ])
    assert code == 0, text
    payload = json.loads(text)
    assert "--probe" in payload["next"]
    assert f"--max-calls {bound.group(1)}" in payload["next"]


@pytest.mark.parametrize("name", ALGORITHMS)
def test_demo_algorithm_footer_names_the_probe_then_the_cap(tmp_path, monkeypatch, name):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, text = _run(["--store", str(tmp_path / "runs"), "demo",
                       "--dir", str(tmp_path / "work"), "--algorithm", name])
    assert code == 0, text
    assert f"agentdescent algorithms run {name} " in text
    assert "--out spec.json" in text
    assert "agentdescent plan spec.json --probe" in text
    assert "agentdescent evolve spec.json --max-calls <N>" in text
    assert "agentdescent doctor" in text

    code, text = _run(["--store", str(tmp_path / "runs2"), "demo",
                       "--dir", str(tmp_path / "work2"), "--algorithm", name,
                       "--json"])
    assert code == 0, text
    steps = json.loads(text)["next"]
    assert "agentdescent plan spec.json --probe" in steps
    assert "agentdescent evolve spec.json --max-calls <N>" in steps

def test_default_demo_footer_names_the_probe_then_the_cap(tmp_path, monkeypatch):
    # #1217: the README path (`demo`, then "your own run") had the same
    # gap #1201 closed for `demo --algorithm` / `algorithms run`.
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, text = _run(["--store", str(tmp_path / "runs"), "demo",
                       "--dir", str(tmp_path / "work")])
    assert code == 0, text
    assert "agentdescent plan spec.json --probe" in text
    assert "agentdescent evolve spec.json --max-calls <N>" in text
    assert "--out spec.json" in text
    assert "agentdescent doctor" in text
    # #1287: the default init recipe must name the flags plan requires.
    assert "--model <model>" in text and "[--base-url <url>]" in text

    code, text = _run(["--store", str(tmp_path / "runs2"), "demo",
                       "--dir", str(tmp_path / "work2"), "--json"])
    assert code == 0, text
    steps = json.loads(text)["next"]
    assert "agentdescent plan spec.json --probe" in steps
    assert "agentdescent evolve spec.json --max-calls <N>" in steps
    init_steps = [s for s in steps if " init " in s]
    assert init_steps and "--model <model>" in init_steps[0] and "[--base-url <url>]" in init_steps[0], steps


def test_demo_kind_skill_library_footer_names_the_probe_then_the_cap(
        tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, text = _run(["--store", str(tmp_path / "runs"), "demo",
                       "--kind", "skill_library",
                       "--dir", str(tmp_path / "work"), "--json"])
    assert code == 0, text
    steps = json.loads(text)["next"]
    assert "agentdescent plan spec.json --probe" in steps
    assert "agentdescent evolve spec.json --max-calls <N>" in steps
    assert any("--kind skill_library" in s for s in steps)
    init_steps = [s for s in steps if " init " in s]
    assert init_steps and "--model <model>" in init_steps[0] and "[--base-url <url>]" in init_steps[0], steps


def test_demo_kind_text_footer_names_model_and_base_url(tmp_path, monkeypatch):
    # #1287: the --kind text footer had the same bare-init gap.
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, text = _run(["--store", str(tmp_path / "runs"), "demo",
                       "--kind", "text",
                       "--dir", str(tmp_path / "work"), "--json"])
    assert code == 0, text
    steps = json.loads(text)["next"]
    assert "agentdescent plan spec.json --probe" in steps
    assert "agentdescent evolve spec.json --max-calls <N>" in steps
    init_steps = [s for s in steps if " init " in s]
    assert init_steps and "--kind text" in init_steps[0], steps
    assert "--model <model>" in init_steps[0] and "[--base-url <url>]" in init_steps[0], steps


def test_bare_plan_next_names_the_probe_then_the_cap(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({
        "kind": "text", "target": str(prompt),
        "data": {"path": str(cases)}, "score": "contains",
        "agent": "echo", "reflect": "echo",
        "evolve": {"rounds": 1, "n_workers": 1, "seed": 0},
    }), encoding="utf-8")

    code, text = _run(["plan", str(spec)])
    assert code == 0, text
    nxt = [line for line in text.splitlines() if line.startswith("next:")]
    assert nxt, text
    line = nxt[-1]
    assert "plan" in line and "--probe" in line
    bound = re.search(r"up to (\d+) agent calls", text)
    assert bound, text
    assert f"--max-calls {bound.group(1)}" in line

    code, text = _run(["--json", "plan", str(spec)])
    assert code == 0, text
    payload = json.loads(text)
    assert payload["next"] == (
        f"agentdescent plan {spec} --probe, then "
        f"agentdescent evolve {spec} --max-calls {bound.group(1)}")
    assert "ready" not in payload and "probe" not in payload

def _first_init_my_skill_block(text):
    """The first fenced command block that contains the README-style init line."""
    parts = text.split("```")
    for i, part in enumerate(parts):
        if "init ./my-skill" in part:
            body = part
            if body.startswith("bash"):
                body = body.split("\n", 1)[1]
            return body
    raise AssertionError("no init ./my-skill command block")


def _section_after(text, heading):
    assert heading in text, heading
    return text.split(heading, 1)[1]


def test_readme_quickstart_names_the_probe_and_the_cap():
    # #1232: the README "your own run" block still started uncapped after #1229.
    block = _first_init_my_skill_block(_read("README.md"))
    assert "plan spec.json --probe" in block
    assert "evolve spec.json --max-calls" in block
    init_line = [ln for ln in block.splitlines() if "init ./my-skill" in ln][0]
    assert "--model <model>" in init_line and "[--base-url <url>]" in init_line, init_line


def test_start_page_opening_cli_block_names_the_probe_and_the_cap():
    # The later --probe / --max-calls sections on this page do not count:
    # the opening CLI path is what a new user copies.
    opening = _read("docs", "start.md").split("## With a real model", 1)[0]
    block = _first_init_my_skill_block(opening)
    assert "plan spec.json --probe" in block
    assert "evolve spec.json --max-calls" in block
    init_line = [ln for ln in block.splitlines() if "init ./my-skill" in ln][0]
    assert "--model <model>" in init_line and "[--base-url <url>]" in init_line, init_line


def test_plugin_quickstart_command_block_names_the_cap():
    # Habits paragraphs already named --max-calls; the copied block did not.
    block = _first_init_my_skill_block(_read("docs", "plugin-quickstart.md"))
    assert "plan spec.json --probe" in block
    assert "evolve spec.json --max-calls" in block
    init_line = [ln for ln in block.splitlines() if "init ./my-skill" in ln][0]
    assert "--model <model>" in init_line and "[--base-url <url>]" in init_line, init_line


def test_skill_without_mcp_cheatsheet_names_the_probe_and_the_cap():
    cheat = _section_after(skill_text(), "## Without MCP")
    fence = cheat.split("```", 2)[1]
    assert "--probe" in fence
    assert "--max-calls" in fence
    # The bare evolve line must not remain in this cheatsheet.
    assert "evolve spec.json --detach\n" not in fence


def test_grok_bot_host_md_names_the_probe_and_the_cap():
    from agentdescent.integrations import grok_bot_host_md
    drive = _section_after(grok_bot_host_md(), "Drive AgentDescent")
    drive = drive.split("MCP (optional", 1)[0]
    assert "plan --probe" in drive
    assert "evolve --max-calls" in drive
    assert "evolve the written" not in drive


def test_skill_library_path_a_init_recipes_name_model_and_base_url():
    """#1289: leftover skill-library Path A fences must name the flags plan requires."""
    for rel in (
        ("docs", "quickstart-skill.md"),
        ("docs", "algorithm-decision-tree.md"),
    ):
        text = _read(*rel)
        # Odd-indexed parts after split("```") are fenced bodies; prose
        # before the first fence also mentions these tokens.
        block = None
        for part in text.split("```")[1::2]:
            body = part
            if body.startswith("bash"):
                body = body.split("\n", 1)[1]
            if "--kind skill_library" in body and "archive_selection" in body and "init " in body:
                block = body
                break
        assert block is not None, rel
        # Flags must sit on the init command (which may wrap with backslashes),
        # before the plan line that follows it in the same fence.
        fence = block
        assert "--model <model>" in fence and "[--base-url <url>]" in fence, (rel, fence)
        assert "plan spec.json --probe" in fence, (rel, fence)
        init_idx = fence.find("init ")
        plan_idx = fence.find("plan spec.json --probe")
        flags_idx = fence.find("--model <model>")
        assert init_idx != -1 and plan_idx != -1 and flags_idx != -1
        assert init_idx < flags_idx < plan_idx, (rel, fence)


def test_first_run_algorithms_run_recipes_name_model_and_base_url():
    """#1275: leftover first-run recipes must name the flags plan requires."""
    from agentdescent.integrations import grok_bot_host_md

    skill = skill_text()
    # #1366: Path A names tool fields; CLI --model / --base-url sit behind
    # Without MCP, not in the unlabelled "or" fallback after algorithm_spec.
    offer = skill.split("`algorithm_spec`", 1)[1].split("## The procedure", 1)[0]
    mcp, cli_alt = offer.split("Without MCP:", 1)
    assert "`model`" in mcp and "`base_url`" in mcp, mcp
    assert "--model" not in mcp and "--base-url" not in mcp, mcp
    assert "agentdescent algorithms run" in cli_alt
    assert "--model" in cli_alt and "--base-url" in cli_alt, cli_alt
    look = skill.split("For a quick first look at a named method", 1)[1]
    look_mcp, look_cli = look.split("Without MCP:", 1)
    assert "`model`" in look_mcp and "`base_url`" in look_mcp, look_mcp
    assert "agentdescent algorithms run" in look_cli
    assert "--model" in look_cli and "--base-url" in look_cli, look_cli

    run_branch = ALGORITHMS_COMMAND.split("**`run", 1)[1]
    assert "--model" in run_branch and "--base-url" in run_branch, run_branch
    assert "`model`" in run_branch and "`base_url`" in run_branch, run_branch

    drive = _section_after(grok_bot_host_md(), "Drive AgentDescent")
    drive = drive.split("MCP (optional", 1)[0]
    assert "algorithms run" in drive
    assert "--model" in drive and "--base-url" in drive, drive

    cheat = _read("docs", "algorithms.md").split("```bash", 1)[1].split("```", 1)[0]
    run_line = [ln for ln in cheat.splitlines() if "algorithms run" in ln]
    assert run_line and "--model" in run_line[0] and "--base-url" in run_line[0], cheat
    init_line = [ln for ln in cheat.splitlines() if "init PATH --algorithm" in ln]
    assert init_line and "--model" in init_line[0] and "--base-url" in init_line[0], cheat

    pointer = _read("docs", "plugin-quickstart.md")
    pointer = pointer.split("Pass `--algorithm", 1)[1].split("## 3.", 1)[0]
    assert "algorithms run" in pointer
    assert "--model" in pointer and "--base-url" in pointer, pointer


def test_bare_init_without_model_flags_still_writes_placeholders(tmp_path, monkeypatch):
    """#1287: docs teach the flags; a bare init still writes placeholders and plan refuses them."""
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    work = tmp_path / "demo-default"
    code, text = _run(["--store", str(tmp_path / "runs"), "demo", "--dir", str(work)])
    assert code == 0, text
    skill = work / "csv-total"
    cases = work / "cases.jsonl"
    spec = tmp_path / "spec.json"
    code, text = _run([
        "init", str(skill), "--data", str(cases), "--out", str(spec),
    ])
    assert code == 0, text
    assert "<your-model>" in text or "placeholder" in text.lower(), text
    assert f"then: re-run with --model / --base-url, or fill the placeholders in {spec}" in text
    assert f"then agentdescent plan {spec} --probe" in text
    assert f"then: agentdescent plan {spec}" not in text
    payload = json.loads(spec.read_text(encoding="utf-8"))
    assert payload["reflect"]["model"] == cli.PLACEHOLDER_MODEL
    code, text = _run(["--json", "plan", str(spec)])
    assert code != 0, text
    plan = json.loads(text)
    assert plan.get("ok") is False
    assert "ready" not in plan and "probe" not in plan
    err = plan.get("error", "")
    assert "placeholder" in err.lower() or "your-model" in err, plan
    nxt = plan.get("next") or ""
    assert "--model" in nxt and "--base-url" in nxt, nxt
    assert "placeholders" in nxt, nxt
    assert "algorithms run" in nxt, nxt
    assert nxt != f"agentdescent plan {spec} --probe"


def _skill_library(root):
    for name in ("alpha", "beta"):
        d = root / name
        d.mkdir(parents=True)
        (d / "SKILL.md").write_text(
            f"---\nname: {name}\ndescription: {name} skill.\n---\n# {name}\n",
            encoding="utf-8")


def test_init_then_names_plan_probe_when_spec_is_plan_ready(tmp_path, monkeypatch):
    """#1295: a successful init names the same plan --probe preflight as other first-run surfaces."""
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    flags = ["--model", "m", "--base-url", "https://example.test/v1",
             "--rounds", "1", "--workers", "1"]

    def _check(argv, out):
        code, text = _run(argv)
        assert code == 0, text
        assert f"then: agentdescent plan {out} --probe" in text, text
        assert f"then: agentdescent plan {out}\n" not in text
        code, text = _run(["--json", *argv])
        assert code == 0, text
        payload = json.loads(text)
        assert payload["next"][-1] == f"agentdescent plan {out} --probe", payload["next"]

    out = tmp_path / "spec.json"
    _check(["init", str(prompt), "--kind", "text", "--data", str(cases),
            "--out", str(out), *flags], out)

    out_ace = tmp_path / "spec-ace.json"
    _check(["init", str(prompt), "--kind", "text", "--data", str(cases),
            "--algorithm", "ace", "--out", str(out_ace), *flags], out_ace)

    lib = tmp_path / "skills"
    _skill_library(lib)
    out_lib = tmp_path / "spec-lib.json"
    _check(["init", str(lib), "--kind", "skill_library", "--algorithm", "evoskill",
            "--data", str(cases), "--out", str(out_lib), *flags], out_lib)


def test_bare_init_json_next_names_the_placeholder_repair(tmp_path, monkeypatch):
    """#1295: a bare init --json must not recommend plan on a placeholder spec."""
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    spec = tmp_path / "spec-nomodel.json"
    code, text = _run([
        "init", str(prompt), "--kind", "text", "--data", str(cases),
        "--out", str(spec), "--json",
    ])
    assert code == 0, text
    payload = json.loads(text)
    nxt = payload["next"][-1]
    assert "--model" in nxt and "--base-url" in nxt, nxt
    assert "placeholders" in nxt, nxt
    assert f"then agentdescent plan {spec} --probe" in nxt, nxt
    assert nxt != f"agentdescent plan {spec}"
    assert nxt != f"agentdescent plan {spec} --probe"


@pytest.mark.parametrize("name", ALGORITHMS)

def test_bare_algorithms_run_without_model_flags_still_refuses(tmp_path, monkeypatch, name):
    """#1275: docs teach the flags; a bare run must still refuse placeholders."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / f"{name}.spec.json"
    code, text = _run([
        "algorithms", "run", name, str(prompt), str(cases),
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ])
    assert code != 0, text
    assert "<your-model>" in text or "placeholder" in text.lower(), text
    # #1360: next names the repair, not only plan --probe.
    assert f"next: re-run algorithms run with --model / --base-url, or fill the placeholders in {out}, then agentdescent plan {out} --probe" in text
    assert f"next: fix {out}, then agentdescent plan {out} --probe" not in text
    assert f"next: agentdescent plan {out} --probe" not in text


@pytest.mark.parametrize("name", ALGORITHMS)
def test_bare_algorithms_run_json_next_names_the_placeholder_repair(
        tmp_path, monkeypatch, name):
    """#1360: algorithms run --json next agrees with the human repair line."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    out = tmp_path / f"{name}.spec.json"
    code, text = _run([
        "--json", "algorithms", "run", name, str(prompt), str(cases),
        "--rounds", "1", "--workers", "1", "--out", str(out),
    ])
    assert code != 0, text
    payload = json.loads(text)
    assert payload.get("ok") is False, payload
    nxt = payload.get("next") or ""
    assert nxt == (
        f"re-run algorithms run with --model / --base-url, or fill the "
        f"placeholders in {out}, then agentdescent plan {out} --probe"
    ), nxt
    assert "re-call algorithm_spec" not in nxt
    assert nxt != f"agentdescent plan {out} --probe"


def test_plan_on_placeholder_spec_names_the_repair(tmp_path, monkeypatch):
    """#1360: plan (human and --json) on a placeholder spec names the repair."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _prompt_and_cases(tmp_path)
    spec = tmp_path / "spec.json"
    code, text = _run([
        "init", str(prompt), "--kind", "text", "--data", str(cases),
        "--out", str(spec),
    ])
    assert code == 0, text
    # Bare `plan` does not know which starter verb wrote the spec, and this
    # spec came from `init`, so it names both writers.
    want = (
        f"re-run init / algorithms run with --model / --base-url, or fill the "
        f"placeholders in {spec}, then agentdescent plan {spec} --probe"
    )
    code, text = _run(["--json", "plan", str(spec)])
    assert code != 0, text
    payload = json.loads(text)
    assert payload.get("ok") is False, payload
    assert payload.get("next") == want, payload.get("next")
    code, text = _run(["plan", str(spec)])
    assert code != 0, text
    assert f"next: {want}" in text
    assert f"next: agentdescent plan {spec} --probe" not in text


@pytest.mark.parametrize("as_json", [False, True])
def test_algorithms_run_too_few_cases_next_names_the_cases_file(
        tmp_path, monkeypatch, as_json):
    """#1382: too few cases is fixed in the cases file, not in the spec."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AD_TEST_KEY_1382", "x")
    prompt, cases = _prompt_and_cases(tmp_path)
    cases.write_text(json.dumps({"prompt": "q", "gold": "a"}) + "\n",
                     encoding="utf-8")
    out = tmp_path / "gepa.spec.json"
    argv = ["algorithms", "run", "gepa", str(prompt), str(cases),
            "--model", "m", "--base-url", "http://127.0.0.1:9/v1",
            "--key-env", "AD_TEST_KEY_1382", "--out", str(out)]
    code, text = _run((["--json"] if as_json else []) + argv)
    assert code == 2, text
    want = (f"add cases to {cases} until it has at least 4, then "
            f"agentdescent plan {out} --probe")
    if as_json:
        payload = json.loads(text)
        assert payload["next"] == want, payload
        assert not any(k.startswith("_") for k in payload)
    else:
        assert f"next: {want}" in text, text
        assert f"next: fix {out}" not in text


def test_algorithms_run_missing_cases_next_names_both_repairs(tmp_path, monkeypatch):
    """#1382: a missing cases file stays in next next to the placeholder repair."""
    monkeypatch.chdir(tmp_path)
    prompt, _ = _prompt_and_cases(tmp_path)
    missing = tmp_path / "nope.jsonl"
    out = tmp_path / "gepa.spec.json"
    code, text = _run(["--json", "algorithms", "run", "gepa", str(prompt),
                       str(missing), "--out", str(out)])
    assert code == 2, text
    nxt = json.loads(text)["next"]
    assert nxt.startswith(f"create {missing} ("), nxt
    assert nxt.endswith(f"then agentdescent plan {out} --probe"), nxt
    assert "fix " + str(out) not in nxt
