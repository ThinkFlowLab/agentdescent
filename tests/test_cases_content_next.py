"""Malformed cases files get cases-file repair guidance (#1447)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentdescent import cli
from agentdescent.mcp import Tools


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)


# (filename, contents or None for a directory, expected repair phrase)
BAD_CASES = [
    ("cases.jsonl", b'{"prompt": "a", "gold": "b"}\n{"prompt": "c", }\n', "correct the invalid JSON"),
    ("cases.json", b"{bad", "correct the invalid JSON"),
    ("cases.jsonl", b"", "add cases"),
    ("cases.jsonl", b"\n  \n", "add cases"),
    ("cases.json", b"[]", "add cases"),
    ("cases.csv", b"prompt,gold\n", "add cases"),
    ("cases.json", b'{"other": 1}', "write a JSON list of rows"),
    ("cases.jsonl", b"[1, 2]\n", "each case must be an object"),
    ("cases.json", b'["abc"]', "each case must be an object"),
    ("cases.txt", b"hello", "save the cases as .json, .jsonl, .csv or .tsv"),
    ("cases.jsonl", b"\xff\xfe", "readable UTF-8 file"),
    ("cases.tsv", None, "readable UTF-8 file"),
]


@pytest.mark.parametrize("surface", ["cli", "json", "mcp"])
@pytest.mark.parametrize("name,content,phrase", BAD_CASES)
def test_bad_cases_content_names_cases_file(tmp_path, capsys, surface, name, content, phrase):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("be terse\n")
    cases = tmp_path / name
    if content is None:
        cases.mkdir()
    else:
        cases.write_bytes(content)
    out = tmp_path / "spec.json"
    if surface == "mcp":
        r = Tools(None).algorithm_spec(
            "gepa", str(prompt), str(cases), out=str(out),
            model="m", base_url="https://example.test/v1")
        assert r["ok"] is False, r
        nxt = r["next"]
        assert "call plan with the written spec and probe=true" in nxt
        assert "agentdescent plan" not in nxt
    else:
        args = ["algorithms", "run", "gepa", str(prompt), str(cases),
                "--model", "m", "--base-url", "https://example.test/v1",
                "--out", str(out)]
        if surface == "json":
            args.insert(0, "--json")
        assert cli.main(args) == 2
        captured = capsys.readouterr()
        if surface == "json":
            r = json.loads(captured.out)
            assert r["ok"] is False
            assert "_data_repair" not in r
            nxt = r["next"]
        else:
            lines = [line for line in captured.out.splitlines() if line.startswith("next: ")]
            assert len(lines) == 1, captured
            nxt = lines[0][len("next: "):]
        assert nxt.endswith(f", then agentdescent plan {out} --probe")
    assert out.exists()
    written = json.loads(out.read_text())
    assert Path(written["data"]["path"]) == cases
    assert str(cases) in nxt
    assert phrase in nxt
    assert f"fix {out}" not in nxt
    assert "fix the written spec" not in nxt


@pytest.mark.parametrize("surface", ["cli", "json", "mcp"])
def test_gold_mapping_still_points_at_spec(tmp_path, capsys, surface):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("be terse\n")
    # A filename containing error text must not turn a spec refusal into a
    # cases-file refusal.
    cases = tmp_path / "invalid JSON at line tasks_from() got no rows.jsonl"
    cases.write_text('{"prompt": "a"}\n')
    out = tmp_path / "spec.json"
    if surface == "mcp":
        r = Tools(None).algorithm_spec(
            "gepa", str(prompt), str(cases), out=str(out),
            model="m", base_url="https://example.test/v1")
        assert r["error"].startswith("data.gold:"), r
        assert r["next"].startswith("fix the written spec, then call plan")
        return
    args = ["algorithms", "run", "gepa", str(prompt), str(cases),
            "--model", "m", "--base-url", "https://example.test/v1",
            "--out", str(out)]
    if surface == "json":
        args.insert(0, "--json")
    assert cli.main(args) == 2
    captured = capsys.readouterr()
    if surface == "json":
        r = json.loads(captured.out)
        assert r["error"].startswith("data.gold:"), r
        assert r["next"] == f"agentdescent plan {out} --probe"
    else:
        assert "data.gold:" in captured.err
        assert f"next: fix {out}, then agentdescent plan {out} --probe" in captured.out


@pytest.mark.parametrize("error", [
    'data.prompt: no column \'prompt\' in row 0 (columns: invalid JSON at line); '
    'set "data": {"prompt": "<column>"} in the spec',
    'data.gold: score \'contains\' compares answers to a gold column, '
    'but no row has column \'gold\' (columns: tasks_from() got no rows); '
    'set "data": {"gold": "<column>"} in the spec',
    "agent: 'x' cannot read UTF-8 file",
])
def test_other_refusals_are_not_cases_file_repairs(error):
    assert cli._data_repair_step({"data": {"path": "cases.jsonl"}}, error) is None


def test_empty_cases_with_placeholders_names_both_repairs(tmp_path, monkeypatch):
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("be terse\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text("")
    r = Tools(None).algorithm_spec("gepa", str(prompt), str(cases))
    assert r["ok"] is False, r
    assert r["next"].startswith(f"fix {cases} (add cases"), r
    assert "re-call algorithm_spec with" in r["next"]

    spec = json.loads(Path(r["spec_path"]).read_text())
    human = cli._failed_plan_retry_line(r["spec_path"], spec, r["error"])
    assert human.startswith(f"fix {cases} (add cases")
    assert "re-run algorithms run with --model" in human
    bare = cli._plan_failed_next(r["spec_path"], spec, r["error"])
    assert bare and bare.startswith(f"fix {cases} (add cases")
