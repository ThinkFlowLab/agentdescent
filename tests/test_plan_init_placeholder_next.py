"""Bare `plan` on an `init` starter spec names a repair the user can run.

The Path A recipe writes the starter spec with `init` (`demo` footer, `init`
`then:`). When `plan` refused that spec because `model` / `default_base_url`
were still placeholders, its `next:` said `re-run algorithms run with --model /
--base-url`: a verb the `init` user never ran, whose positional `name` (the
algorithm) they never chose. Bare `plan` now names both starter writers, as the
error text does ("re-run init / `algorithms run`").

When the refusal was also too few cases, the placeholder-only line hid the
cases-file repair that `algorithms run`'s own `next` names (#1382). Bare `plan`
now names it first.
"""

import io
import json
from contextlib import redirect_stderr, redirect_stdout

from agentdescent import cli


def _cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue() + err.getvalue()


def _fixture(tmp_path, n=6):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("Answer the question.\n", encoding="utf-8")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n"
        for i in range(n)), encoding="utf-8")
    return prompt, cases


def _init(tmp_path, prompt, cases, name="spec.json", *extra):
    spec = tmp_path / name
    code, text = _cli(["init", str(prompt), "--kind", "text", "--data",
                       str(cases), "--out", str(spec), *extra])
    assert code == 0, text
    return spec


def test_plan_on_init_placeholder_spec_names_init_too(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _fixture(tmp_path)
    spec = _init(tmp_path, prompt, cases)
    want = (f"re-run init / algorithms run with --model / --base-url, or fill "
            f"the placeholders in {spec}, then agentdescent plan {spec} --probe")
    code, text = _cli(["plan", str(spec)])
    assert code == 2, text
    assert f"next: {want}" in text, text
    assert "next: re-run algorithms run with" not in text, text
    code, text = _cli(["plan", str(spec), "--probe"])
    assert code == 2, text
    assert f"next: {want}" in text, text
    code, text = _cli(["--json", "plan", str(spec)])
    assert code == 2, text
    payload = json.loads(text)
    assert payload["ok"] is False
    assert payload["next"] == want, payload["next"]


def test_init_rerun_with_model_flags_repairs_the_spec(tmp_path, monkeypatch):
    """The named `init` re-run fills the placeholders in the same --out."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _fixture(tmp_path)
    spec = _init(tmp_path, prompt, cases)
    code, text = _cli(["init", str(prompt), "--kind", "text", "--data",
                       str(cases), "--out", str(spec), "--model", "m",
                       "--base-url", "https://example.invalid/v1"])
    assert code == 0, text
    body = json.loads(spec.read_text(encoding="utf-8"))
    assert body["agent"]["model"] == "m"
    assert body["agent"]["default_base_url"] == "https://example.invalid/v1"


def test_plan_too_few_cases_with_placeholders_names_the_cases_file(
        tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _fixture(tmp_path, n=3)
    spec = _init(tmp_path, prompt, cases)
    code, text = _cli(["plan", str(spec)])
    assert code == 2, text
    assert "need at least 4 tasks" in text, text
    assert (f"next: add cases to {cases} until it has at least 4, and re-run "
            f"init / algorithms run with --model / --base-url or fill the "
            f"placeholders in {spec}, then agentdescent plan {spec} --probe"
            ) in text, text


def test_plan_too_few_cases_alone_keeps_stderr_only_error(tmp_path, monkeypatch):
    """A data-only refusal keeps its stderr-only `error:` line (#553)."""
    monkeypatch.chdir(tmp_path)
    prompt, cases = _fixture(tmp_path, n=3)
    spec = _init(tmp_path, prompt, cases, "filled.json", "--model", "m",
                 "--base-url", "https://example.invalid/v1")
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(["plan", str(spec)])
    assert code == 2
    assert out.getvalue() == ""
    assert "need at least 4 tasks" in err.getvalue()


def test_algorithms_run_placeholder_next_still_names_itself(
        tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    prompt, cases = _fixture(tmp_path)
    out = tmp_path / "ar.json"
    code, text = _cli(["algorithms", "run", "gepa", str(prompt), str(cases),
                       "--out", str(out)])
    assert code != 0, text
    assert (f"next: re-run algorithms run with --model / --base-url, or fill "
            f"the placeholders in {out}, then agentdescent plan {out} --probe"
            ) in text, text
