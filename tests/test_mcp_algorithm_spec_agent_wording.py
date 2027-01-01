"""MCP algorithm_spec worker-selection notes/warnings name tools, not CLI (#1325)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.mcp import Tools, _mcp_gate_wording

from tests.test_mcp_algorithm_spec import _FLAGS
from tests.test_mcp_algorithm_spec_placeholder_wording import _clear_provider_keys

_ALL = ("claude", "codex", "dsh", "opencode")


def _path_has(monkeypatch, *present):
    """Make exactly ``present`` worker CLIs look installed to doctor_report."""
    real = cli.doctor_report

    def fake():
        rep = real()
        clis = dict(rep["agent_clis"])
        for name in _ALL:
            clis[name] = f"/fake/{name}" if name in present else None
        return {**rep, "agent_clis": clis}

    monkeypatch.setattr(cli, "doctor_report", fake)


def _skill_and_cases(tmp_path):
    skill = tmp_path / "myskill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("---\nname: s\ndescription: d\n---\nbody\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(8)))
    return skill, cases


def test_mcp_gate_wording_rewrites_worker_selection_phrases():
    note = "agent: `opencode` (the worker CLI found on PATH; override with `--agent <ref>`)"
    rewritten = _mcp_gate_wording(note)
    assert "re-call algorithm_spec with `agent`" in rewritten
    assert "--agent" not in rewritten
    assert "`opencode`" in rewritten

    warning = (
        "no worker CLI (claude, codex, dsh, opencode) is on PATH; wrote the "
        "placeholder agent `claude_code`. Run `agentdescent doctor`, install a "
        "CLI, or re-run with `--agent <ref>` / edit `agent.ref` before `plan`"
    )
    rewritten_warn = _mcp_gate_wording(warning)
    assert "Call `doctor`" in rewritten_warn
    assert "re-call algorithm_spec with `agent`" in rewritten_warn
    assert "agentdescent doctor" not in rewritten_warn
    assert "--agent" not in rewritten_warn
    assert "`claude_code`" in rewritten_warn


def test_mcp_algorithm_spec_auto_picked_worker_note_names_agent_field(
        tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    # A provider key keeps the missing-key warning out of the way so this
    # row is about the auto-picked worker note, not `--key-env`.
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    _path_has(monkeypatch, "opencode")
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    skill, cases = _skill_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "evoskill", str(skill), str(cases), **_FLAGS,
    )
    assert r.get("ok") is True, r
    notes = " ".join(n for n in (r.get("notes") or []) if isinstance(n, str))
    assert "agent" in notes
    assert "algorithm_spec" in notes
    assert "--agent" not in notes


def test_mcp_algorithm_spec_no_worker_cli_warning_names_doctor_and_agent(
        tmp_path, monkeypatch):
    _clear_provider_keys(monkeypatch)
    # A provider key keeps the missing-key warning (`agentdescent doctor` /
    # `--key-env`) out of the way so this row is about the no-worker-CLI
    # warning, matching the issue's measured path.
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    _path_has(monkeypatch)
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    skill, cases = _skill_and_cases(tmp_path)
    r = Tools(None).algorithm_spec(
        "evoskill", str(skill), str(cases), **_FLAGS,
    )
    warns = " ".join(w for w in (r.get("warnings") or []) if isinstance(w, str))
    assert "doctor" in warns, (r, warns)
    assert "agent" in warns
    assert "agentdescent doctor" not in warns
    assert "--agent" not in warns


def test_cli_init_still_speaks_agent_flags(tmp_path, capsys, monkeypatch):
    _clear_provider_keys(monkeypatch)
    _path_has(monkeypatch, "opencode")
    skill, _ = _skill_and_cases(tmp_path)
    rc = cli.main([
        "--json", "init", str(skill), "--algorithm", "evoskill",
        "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
        "--out", str(tmp_path / "cli.spec.json"),
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    text = json.dumps(payload)
    assert "override with `--agent <ref>`" in text
    assert "re-call algorithm_spec" not in text


def test_cli_init_and_algorithms_run_still_name_doctor_when_no_worker(
        tmp_path, capsys, monkeypatch):
    _clear_provider_keys(monkeypatch)
    _path_has(monkeypatch)
    skill, cases = _skill_and_cases(tmp_path)
    rc = cli.main([
        "--json", "init", str(skill), "--algorithm", "evoskill",
        "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
        "--out", str(tmp_path / "init.spec.json"),
    ])
    assert rc == 0
    init_text = json.dumps(json.loads(capsys.readouterr().out))
    assert "Run `agentdescent doctor`" in init_text
    assert "--agent <ref>" in init_text
    assert "Call `doctor`" not in init_text
    assert "re-call algorithm_spec" not in init_text

    rc = cli.main([
        "--json", "algorithms", "run", "evoskill", str(skill), str(cases),
        "--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"],
        "--out", str(tmp_path / "run.spec.json"),
    ])
    # Plan may refuse a missing worker CLI; the wording must still be CLI.
    out = capsys.readouterr().out
    payload = json.loads(out)
    text = json.dumps(payload)
    assert "Run `agentdescent doctor`" in text
    assert "--agent <ref>" in text
    assert "Call `doctor`" not in text
    assert "re-call algorithm_spec" not in text
    assert rc is not None
