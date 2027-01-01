"""Directory-kind starters refuse a file target before writing anything (#1443).

``kind=text`` already refused an existing directory before writing (#755), but
the five directory kinds accepted a regular file: ``init`` / ``algorithms run``
/ MCP ``algorithm_spec`` wrote a spec (and, for OpenCode, a providers file)
that ``plan`` then refused with "is not a directory".
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentdescent import cli
from agentdescent.mcp import Tools

DIR_KINDS = ("skill_dir", "skill_library", "agent_dir", "agent_code", "plugin")
MODES = [pytest.param(False, id="text"), pytest.param(True, id="json")]

_FLAGS = dict(model="deepseek-v4-flash",
              base_url="https://ark.cn-beijing.volces.com/api/coding/v3")


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))


def _cases(tmp_path: Path) -> Path:
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n"
        for i in range(8)), encoding="utf-8")
    return cases


def _file(tmp_path: Path) -> Path:
    target = tmp_path / "agent.py"
    target.write_text("def run(x): return x\n", encoding="utf-8")
    return target


def _assert_error(err: str, target: Path) -> None:
    assert str(target.parent) in err, err
    assert "--kind text" in err, err
    assert "not a directory" in err, err
    assert "host" not in err.lower(), err


@pytest.mark.parametrize("kind", DIR_KINDS)
@pytest.mark.parametrize("as_json", MODES)
def test_init_refuses_file_target_for_every_directory_kind(
        tmp_path, capsys, kind, as_json):
    target = _file(tmp_path)
    out = tmp_path / f"init-{kind}.json"
    argv = (["--json"] if as_json else []) + [
        "init", str(target), "--kind", kind, "--data", str(_cases(tmp_path)),
        "--agent", "cli_agent", "--out", str(out),
    ]
    assert cli.main(argv) == 2
    cap = capsys.readouterr()
    assert "Traceback" not in cap.err and "Traceback" not in cap.out
    if as_json:
        assert cap.err == ""
        payload = json.loads(cap.out)
        assert set(payload) == {"ok", "error"}
        assert payload["ok"] is False
        err = payload["error"]
    else:
        assert cap.out == ""
        lines = [line for line in cap.err.splitlines() if line]
        assert len(lines) == 1, cap.err
        assert lines[0].startswith("error: ")
        err = lines[0][len("error: "):]
    _assert_error(err, target)
    assert not out.exists()
    assert not list(tmp_path.glob(f"init-{kind}.json*"))


def test_init_refuses_before_writing_opencode_providers(tmp_path, capsys):
    target = _file(tmp_path)
    out = tmp_path / "opencode.json"
    assert cli.main([
        "init", str(target), "--kind", "skill_dir", "--data", str(_cases(tmp_path)),
        "--agent", "opencode", "--model", "m",
        "--base-url", "https://example.test/v1", "--out", str(out),
    ]) == 2
    _assert_error(capsys.readouterr().err, target)
    assert not out.exists()
    assert not (tmp_path / "opencode.opencode-providers.json").exists()
    assert not list(tmp_path.glob("opencode.json*"))


def test_refusal_leaves_existing_out_and_providers_untouched(tmp_path, capsys):
    target = _file(tmp_path)
    out = tmp_path / "existing.json"
    out.write_text('{"hand": "edited"}\n', encoding="utf-8")
    providers = tmp_path / "existing.opencode-providers.json"
    providers.write_text('{"hand": "providers"}\n', encoding="utf-8")
    assert cli.main([
        "init", str(target), "--kind", "agent_code", "--data", str(_cases(tmp_path)),
        "--agent", "opencode", "--model", "m",
        "--base-url", "https://example.test/v1", "--out", str(out),
    ]) == 2
    _assert_error(capsys.readouterr().err, target)
    assert out.read_text(encoding="utf-8") == '{"hand": "edited"}\n'
    assert providers.read_text(encoding="utf-8") == '{"hand": "providers"}\n'
    assert not list(tmp_path.glob("*.bak-*"))


@pytest.mark.parametrize("kind", DIR_KINDS)
@pytest.mark.parametrize("as_json", MODES)
def test_algorithms_run_refuses_file_target_for_every_directory_kind(
        tmp_path, capsys, kind, as_json):
    target = _file(tmp_path)
    out = tmp_path / f"algo-{kind}.json"
    argv = (["--json"] if as_json else []) + [
        "algorithms", "run", "archive_selection", str(target),
        str(_cases(tmp_path)), "--kind", kind, *_FLAGS_ARGS, "--out", str(out),
    ]
    assert cli.main(argv) == 2
    cap = capsys.readouterr()
    assert "Traceback" not in cap.err and "Traceback" not in cap.out
    if as_json:
        assert cap.err == ""
        payload = json.loads(cap.out)
        assert set(payload) == {"ok", "error"}
        assert payload["ok"] is False
        err = payload["error"]
    else:
        assert cap.out == ""
        lines = [line for line in cap.err.splitlines() if line]
        assert len(lines) == 1, cap.err
        assert lines[0].startswith("error: ")
        err = lines[0][len("error: "):]
    _assert_error(err, target)
    assert not out.exists()
    assert not list(tmp_path.glob(f"algo-{kind}.json*"))


@pytest.mark.parametrize("as_json", MODES)
def test_algorithms_run_evoskill_refuses_skill_md_file(tmp_path, capsys, as_json):
    skill = tmp_path / "my-skill"
    skill.mkdir()
    target = skill / "SKILL.md"
    target.write_text("---\nname: my-skill\ndescription: d\n---\n# My Skill\n",
                      encoding="utf-8")
    out = tmp_path / "evoskill.json"
    argv = (["--json"] if as_json else []) + [
        "algorithms", "run", "evoskill", str(target), str(_cases(tmp_path)),
        "--kind", "skill_dir", *_FLAGS_ARGS, "--out", str(out),
    ]
    assert cli.main(argv) == 2
    cap = capsys.readouterr()
    if as_json:
        payload = json.loads(cap.out)
        assert payload["ok"] is False
        err = payload["error"]
    else:
        err = cap.err.strip()
        assert err.startswith("error: ")
        err = err[len("error: "):]
    _assert_error(err, target)
    assert not out.exists()


@pytest.mark.parametrize("kind", DIR_KINDS)
def test_mcp_algorithm_spec_refuses_file_target_for_every_directory_kind(
        tmp_path, kind):
    target = _file(tmp_path)
    out = tmp_path / f"mcp-{kind}.json"
    result = Tools(None, surface_write_dirs=(str(tmp_path),)).algorithm_spec(
        "archive_selection", str(target), cases=str(_cases(tmp_path)),
        kind=kind, out=str(out), **_FLAGS)
    assert result["ok"] is False, result
    assert "spec_path" not in result, result
    err = result["error"]
    assert str(target.parent) in err, err
    assert "kind` as text" in err or "kind=text" in err, err
    assert "--kind" not in err, err
    assert not out.exists()


def test_mcp_algorithm_spec_evoskill_refuses_skill_md_file(tmp_path):
    skill = tmp_path / "my-skill"
    skill.mkdir()
    target = skill / "SKILL.md"
    target.write_text("---\nname: my-skill\ndescription: d\n---\n# My Skill\n",
                      encoding="utf-8")
    out = tmp_path / "mcp-evoskill.json"
    result = Tools(None, surface_write_dirs=(str(tmp_path),)).algorithm_spec(
        "evoskill", str(target), cases=str(_cases(tmp_path)),
        kind="skill_dir", out=str(out), **_FLAGS)
    assert result["ok"] is False, result
    assert "spec_path" not in result, result
    assert str(target.parent) in result["error"]
    assert not out.exists()


_FLAGS_ARGS = ["--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"]]
