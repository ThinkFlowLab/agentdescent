"""Starter specs from `algorithms run` / `init` are readable from any cwd (#1374).

The CLI writers copied `target` / `data.path` as typed, so a spec written with
relative paths planned fine where it was written and failed from any other
directory. MCP `algorithm_spec` already absolutized its inputs.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agentdescent import cli


def _fixture(tmp_path: Path):
    work = tmp_path / "work"
    repo = tmp_path / "repo"
    elsewhere = work / "elsewhere"
    for d in (work, repo, elsewhere):
        d.mkdir()
    (work / "prompt.txt").write_text("be terse\n")
    (work / "cases.jsonl").write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n" for i in range(6)))
    return work, repo, elsewhere


_MODEL = ["--model", "m", "--base-url", "u"]


def _write(writer: str, out: Path) -> int:
    if writer == "algorithms_run":
        return cli.main(["algorithms", "run", "gepa", "../work/prompt.txt",
                         "../work/cases.jsonl", *_MODEL, "--out", str(out)])
    return cli.main(["init", "../work/prompt.txt", "--data", "../work/cases.jsonl",
                     *_MODEL, "--out", str(out)])


@pytest.mark.parametrize("writer", ["algorithms_run", "init"])
def test_starter_spec_written_with_relative_inputs_is_absolute(
        tmp_path, monkeypatch, writer):
    work, repo, _ = _fixture(tmp_path)
    monkeypatch.chdir(repo)
    out = repo / f"{writer}.spec.json"
    _write(writer, out)
    spec = json.loads(out.read_text())
    assert spec["target"] == str(work / "prompt.txt")
    assert spec["data"]["path"] == str(work / "cases.jsonl")
    assert os.path.isabs(spec["target"]) and os.path.isabs(spec["data"]["path"])


@pytest.mark.parametrize("writer", ["algorithms_run", "init"])
def test_starter_spec_plans_from_another_cwd(tmp_path, monkeypatch, capsys, writer):
    work, repo, elsewhere = _fixture(tmp_path)
    monkeypatch.chdir(repo)
    out = repo / f"{writer}.spec.json"
    _write(writer, out)
    capsys.readouterr()
    monkeypatch.chdir(elsewhere)
    assert cli.main(["plan", str(out)]) == 0
    captured = capsys.readouterr()
    assert str(work / "prompt.txt") in captured.out


@pytest.mark.parametrize("writer", ["algorithms_run", "init"])
def test_starter_spec_evolves_from_another_cwd(tmp_path, monkeypatch, writer):
    work, repo, elsewhere = _fixture(tmp_path)
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(repo)
    out = repo / f"{writer}.spec.json"
    _write(writer, out)
    monkeypatch.chdir(elsewhere)
    assert cli.main(["evolve", str(out), "--max-calls", "1"]) == 0


def test_mcp_algorithm_spec_output_unchanged(tmp_path, monkeypatch):
    from agentdescent import mcp

    work, repo, _ = _fixture(tmp_path)
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(repo)
    tools = mcp.Tools()
    out = repo / "mcp.spec.json"
    tools.algorithm_spec("gepa", "../work/prompt.txt", cases="../work/cases.jsonl",
                         model="m", base_url="u", out=str(out))
    spec = json.loads(out.read_text())
    assert spec["target"] == str(work / "prompt.txt")
    assert spec["data"]["path"] == str(work / "cases.jsonl")
    # No cases passed: the default placeholder stays as it was.
    out2 = repo / "mcp-nodata.spec.json"
    tools.algorithm_spec("gepa", "../work/prompt.txt", model="m", base_url="u",
                         out=str(out2))
    assert json.loads(out2.read_text())["data"]["path"] == "eval/cases.jsonl"


def test_default_data_path_and_non_path_targets_stay_as_typed(tmp_path, monkeypatch):
    _, repo, _ = _fixture(tmp_path)
    monkeypatch.chdir(repo)
    out = repo / "nodata.spec.json"
    assert cli.main(["init", "../work/prompt.txt", *_MODEL, "--out", str(out)]) == 0
    assert json.loads(out.read_text())["data"]["path"] == "eval/cases.jsonl"
    inline = repo / "inline.spec.json"
    cli.main(["init", "You are a helpful assistant.", "--kind", "text",
              "--out", str(inline)])
    assert json.loads(inline.read_text())["target"] == "You are a helpful assistant."
    slot = repo / "slot.spec.json"
    cli.main(["init", "selection", "--kind", "policy_slot", "--out", str(slot)])
    assert json.loads(slot.read_text())["target"] == "selection"


def test_hand_written_relative_spec_keeps_cwd_resolution(
        tmp_path, monkeypatch, capsys):
    _, repo, elsewhere = _fixture(tmp_path)
    monkeypatch.chdir(repo)
    out = repo / "written.spec.json"
    _write("init", out)
    spec = json.loads(out.read_text())
    spec["target"] = "../work/prompt.txt"
    spec["data"]["path"] = "../work/cases.jsonl"
    hand = repo / "hand.spec.json"
    hand.write_text(json.dumps(spec))
    capsys.readouterr()
    assert cli.main(["plan", str(hand)]) == 0
    monkeypatch.chdir(elsewhere)
    assert cli.main(["plan", str(hand)]) == 2
