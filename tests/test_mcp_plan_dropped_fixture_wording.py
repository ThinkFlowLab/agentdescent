"""MCP plan notes for dropped text fixtures name tools, not CLI (#1333)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.mcp import Tools, _mcp_gate_wording

from tests.test_text_dropped_fixtures import _fixture_cases, _skill_dir

_NOTE = (
    "kind='text': the cases carry fixtures ('data.csv') that the text "
    "runner never stages -- it sends {skill} + {prompt} only, so the "
    "model cannot read them; inline each file's body into its prompt, "
    "or start from the cases `agentdescent demo --algorithm ace --dir <dir>` "
    "writes (#1251)"
)


def _write_text_fixture_spec(tmp_path, capsys, monkeypatch):
    monkeypatch.chdir(tmp_path)
    cases = _fixture_cases(tmp_path / "cases.jsonl")
    out = tmp_path / "ace.spec.json"
    assert cli.main([
        "algorithms", "run", "ace",
        str(_skill_dir(tmp_path) / "SKILL.md"), str(cases),
        "--kind", "text", "--model", "m",
        "--base-url", "https://example.test/v1", "--out", str(out),
    ]) == 0
    printed = capsys.readouterr().out
    return out, printed


def test_mcp_gate_wording_rewrites_dropped_fixture_demo_phrase():
    rewritten = _mcp_gate_wording(_NOTE)
    assert "a `demo` call with algorithm=ace writes" in rewritten
    assert "data.csv" in rewritten and "inline" in rewritten
    assert "agentdescent demo" not in rewritten
    assert "--algorithm" not in rewritten
    assert "--dir" not in rewritten


def test_mcp_plan_dropped_fixture_note_names_demo_not_cli(
        tmp_path, capsys, monkeypatch):
    out, printed = _write_text_fixture_spec(tmp_path, capsys, monkeypatch)
    assert "demo --algorithm ace" in printed
    spec = json.loads(out.read_text())
    planned = Tools(str(tmp_path / "runs")).plan(spec)
    notes = " ".join(
        n for n in (planned.get("notes") or []) if isinstance(n, str))
    assert "data.csv" in notes and "inline" in notes
    assert "a `demo` call with algorithm=ace writes" in notes
    assert "agentdescent demo" not in notes
    assert "--algorithm" not in notes
    assert "--dir" not in notes


def test_cli_plan_json_still_names_demo_algorithm(
        tmp_path, capsys, monkeypatch):
    out, printed = _write_text_fixture_spec(tmp_path, capsys, monkeypatch)
    assert "demo --algorithm ace" in printed
    assert cli.main(["plan", str(out), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    notes = " ".join(payload["notes"])
    assert "agentdescent demo --algorithm ace --dir <dir>" in notes
    assert "a `demo` call with algorithm=" not in notes
