"""``--kind skill_library`` refuses a root-``SKILL.md`` target before seeding (#1444).

A directory with a root ``SKILL.md`` is already a single skill. Seeding it as a
library dropped ``example-alpha`` / ``example-beta`` inside the user's real
skill directory before writing the spec (and under MCP, even when plan failed).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentdescent import cli
from agentdescent.cli import ensure_skill_library_tree
from agentdescent.mcp import Tools

MODES = [pytest.param(False, id="text"), pytest.param(True, id="json")]

_FLAGS = dict(model="deepseek-v4-flash",
              base_url="https://ark.cn-beijing.volces.com/api/coding/v3")
_FLAGS_ARGS = ["--model", _FLAGS["model"], "--base-url", _FLAGS["base_url"]]


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))


def _cases(tmp_path: Path) -> Path:
    cases = tmp_path / "cases.jsonl"
    cases.write_text("".join(
        json.dumps({"prompt": f"q{i}", "gold": f"a{i}"}) + "\n"
        for i in range(8)), encoding="utf-8")
    return cases


def _skill_dir(tmp_path: Path) -> Path:
    root = tmp_path / "my-skill"
    root.mkdir()
    (root / "SKILL.md").write_text(
        "---\nname: my-skill\ndescription: A real user skill.\n---\n# My Skill\n",
        encoding="utf-8")
    return root


def _assert_error(err: str, root: Path) -> None:
    assert "root SKILL.md" in err, err
    assert "skill_dir" in err, err
    assert str(root.parent) in err, err
    assert "--kind" not in err or "--kind skill_dir" in err, err


def _assert_untouched(root: Path, out: Path) -> None:
    assert sorted(p.name for p in root.iterdir()) == ["SKILL.md"], list(root.iterdir())
    assert not out.exists()
    assert not list(root.parent.glob(out.name + "*"))


@pytest.mark.parametrize("as_json", MODES)
def test_init_refuses_skill_library_on_single_skill_dir(tmp_path, capsys, as_json):
    root = _skill_dir(tmp_path)
    out = tmp_path / "lib.json"
    argv = (["--json"] if as_json else []) + [
        "init", str(root), "--kind", "skill_library", "--data", str(_cases(tmp_path)),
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
    _assert_error(err, root)
    _assert_untouched(root, out)


@pytest.mark.parametrize("as_json", MODES)
def test_algorithms_run_refuses_skill_library_on_single_skill_dir(
        tmp_path, capsys, as_json):
    root = _skill_dir(tmp_path)
    out = tmp_path / "algo.json"
    argv = (["--json"] if as_json else []) + [
        "algorithms", "run", "evoskill", str(root), str(_cases(tmp_path)),
        "--kind", "skill_library", *_FLAGS_ARGS, "--out", str(out),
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
    _assert_error(err, root)
    _assert_untouched(root, out)


def test_mcp_algorithm_spec_refuses_skill_library_on_single_skill_dir(tmp_path):
    root = _skill_dir(tmp_path)
    out = tmp_path / "mcp.json"
    result = Tools(None, surface_write_dirs=(str(tmp_path),)).algorithm_spec(
        "evoskill", str(root), cases=str(_cases(tmp_path)),
        kind="skill_library", out=str(out), **_FLAGS)
    assert result["ok"] is False, result
    assert "spec_path" not in result, result
    err = result["error"]
    assert "root SKILL.md" in err, err
    assert "skill_library" in err, err
    assert "skill_dir" in err, err
    assert str(root.parent) in err, err
    assert "--kind" not in err, err
    assert not out.exists()
    assert sorted(p.name for p in root.iterdir()) == ["SKILL.md"]


def test_refusal_leaves_an_existing_out_file_untouched(tmp_path):
    root = _skill_dir(tmp_path)
    out = tmp_path / "existing.json"
    out.write_text('{"hand": "edited"}\n', encoding="utf-8")
    assert cli.main([
        "init", str(root), "--kind", "skill_library", "--agent", "cli_agent",
        "--out", str(out),
    ]) == 2
    assert out.read_text(encoding="utf-8") == '{"hand": "edited"}\n'
    assert not list(tmp_path.glob("existing.json.bak*"))
    assert sorted(p.name for p in root.iterdir()) == ["SKILL.md"]


def test_ensure_skill_library_tree_refuses_single_skill_dir(tmp_path):
    root = _skill_dir(tmp_path)
    with pytest.raises(ValueError, match="root SKILL.md"):
        ensure_skill_library_tree(str(root))
    assert sorted(p.name for p in root.iterdir()) == ["SKILL.md"]


def test_a_partial_library_without_root_skill_still_seeds(tmp_path):
    root = tmp_path / "partial-lib"
    only = root / "only"
    only.mkdir(parents=True)
    (only / "SKILL.md").write_text(
        "---\nname: only\ndescription: d\n---\n", encoding="utf-8")
    out = tmp_path / "partial.json"
    assert cli.main(["init", str(root), "--kind", "skill_library",
                     "--agent", "cli_agent", "--out", str(out)]) == 0
    assert sorted(p.name for p in root.iterdir()) == ["example-alpha", "only"]
    assert not (root / "SKILL.md").exists()
    assert out.exists()
