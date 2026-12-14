"""apply --install-to grok-bot lists every file of the skill(s), not only SKILL.md (#1425).

The user-skill hint listed only ``SKILL.md`` files. A default ``skill_dir``
demo learns in ``references/rules.md`` while ``SKILL.md`` is unchanged, so a
user who saved the listed file saved the seed skill. evoskill's
``references/<slug>.md`` was dropped the same way.
"""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR",
                "AGENTDESCENT_GROK_BOT_SKILLS"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _run(capsys, *args):
    rc = cli.main([*args])
    cap = capsys.readouterr()
    return rc, cap.out, cap.err


def _demo(tmp_path, capsys, name, *extra):
    rc, out, _ = _run(capsys, "demo", "--dir", str(tmp_path / name), *extra, "--json")
    assert rc == 0, out
    return tmp_path / name, json.loads(out)["run_id"]


def _listed(err):
    return [line.strip()[2:] for line in err.splitlines() if line.strip().startswith("- ")]


def _tree(root):
    out = []
    for dirpath, _, files in os.walk(root):
        for f in files:
            out.append(os.path.relpath(os.path.join(dirpath, f), root))
    return sorted(out)


def test_skill_dir_run_lists_references_rules(tmp_path, capsys):
    _, rid = _demo(tmp_path, capsys, "sd", "--kind", "skill_dir")
    rc, out, err = _run(capsys, "apply", rid, "--install-to", "grok-bot",
                       "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    stage = os.path.join("/tmp", f"agentdescent-apply-{rid}")
    assert _listed(json.loads(out)["error"]) == [
        os.path.join(stage, "SKILL.md"), os.path.join(stage, "references", "rules.md")]
    # Every listed path is one the suggested `--to` writes.
    rc, _, _ = _run(capsys, "apply", rid, "--to", stage)
    assert rc == 0
    for p in _listed(json.loads(out)["error"]):
        assert os.path.isfile(p), p


def test_skill_dir_evoskill_run_lists_induced_reference(tmp_path, capsys):
    _, rid = _demo(tmp_path, capsys, "ev", "--kind", "skill_dir", "--algorithm", "evoskill")
    rc, _, err = _run(capsys, "apply", rid, "--install-to", "grok-bot",
                      "--home", str(tmp_path / "h"))
    assert rc == 2
    stage = os.path.join("/tmp", f"agentdescent-apply-{rid}")
    assert os.path.join(stage, "references", "column-amount.md") in _listed(err)


def test_skill_library_run_lists_references_but_not_spec(tmp_path, capsys):
    _, rid = _demo(tmp_path, capsys, "sl", "--kind", "skill_library", "--algorithm", "evoskill")
    rc, _, err = _run(capsys, "apply", rid, "--install-to", "grok-bot",
                      "--home", str(tmp_path / "h"))
    assert rc == 2
    stage = os.path.join("/tmp", f"agentdescent-apply-{rid}")
    listed = _listed(err)
    assert os.path.join(stage, "csv-total", "references", "rules.md") in listed
    assert os.path.join(stage, "spec.json") not in listed
    assert os.path.join(stage, "cases.jsonl") not in listed


def test_from_skill_dir_and_library_list_references(tmp_path, capsys):
    d, _ = _demo(tmp_path, capsys, "sd", "--kind", "skill_dir")
    rc, _, err = _run(capsys, "apply", "--from", str(d / "csv-total"), "--install-to",
                      "grok-bot", "--home", str(tmp_path / "h"))
    assert rc == 2
    assert _listed(err) == [str(d / "csv-total" / "SKILL.md"),
                            str(d / "csv-total" / "references" / "rules.md")]
    lib, _ = _demo(tmp_path, capsys, "sl", "--kind", "skill_library")
    rc, _, err = _run(capsys, "apply", "--from", str(lib), "--install-to",
                      "grok-bot", "--home", str(tmp_path / "h"))
    assert rc == 2
    listed = _listed(err)
    assert str(lib / "csv-total" / "references" / "rules.md") in listed
    assert str(lib / "spec.json") not in listed
    assert str(lib / "cases.jsonl") not in listed
    for p in listed:
        assert os.path.isfile(p), p


def test_mcp_skill_dir_run_lists_references(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, rid = _demo(tmp_path, capsys, "sd", "--kind", "skill_dir")
    out = Tools().apply(rid, install_to="grok-bot", home=str(tmp_path / "h"), dry_run=True)
    stage = os.path.join("/tmp", f"agentdescent-apply-{rid}")
    assert os.path.join(stage, "references", "rules.md") in _listed(out["error"])
    assert "agentdescent apply" not in out["error"]
