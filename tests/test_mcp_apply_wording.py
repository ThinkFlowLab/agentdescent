"""MCP apply/show refusals name tool fields, not CLI flags (#1315)."""

from __future__ import annotations

import json

from agentdescent import cli, runstore
from agentdescent.cli import _grok_bot_apply_message, _refuse_text_dest
from agentdescent.evolution import EvolutionResult
from agentdescent.mcp import TOOL_DESCRIPTIONS, Tools, _mcp_apply_wording

from tests.test_skill_library_apply_install import _make_library_run


def _make_text_run(tmp_path):
    """Persist one completed offline text run in an isolated store."""
    store = str(tmp_path / "runs")
    target = tmp_path / "prompt.txt"
    target.write_text("original\n", encoding="utf-8")
    rd = runstore.create({
        "kind": "text",
        "target": str(target),
        "data": {"inline": [{"prompt": "p", "gold": "g"}],
                 "prompt": "prompt", "gold": "gold"},
        "score": "exact",
        "agent": {"ref": "echo"},
        "reflect": {"ref": "echo"},
    }, store=store)
    EvolutionResult(
        state={}, rendered="evolved text\n", final_reward=1.0,
        history=[], ledger_log=[],
    ).save(rd.result_path)
    rd.update_status(state="done")
    return store, rd.run_id, target


def _make_policy_slot_run(tmp_path):
    """Persist one completed offline policy_slot run in an isolated store."""
    store = str(tmp_path / "runs")
    rd = runstore.create({
        "kind": "policy_slot",
        "target": "selection",
        "data": {"inline": [{"prompt": "p", "gold": "g"}],
                 "prompt": "prompt", "gold": "gold"},
        "score": "exact",
        "agent": {"ref": "echo"},
        "reflect": {"ref": "echo"},
    }, store=store)
    EvolutionResult(
        state={}, rendered="pick the better candidate\n", final_reward=1.0,
        history=[], ledger_log=[],
    ).save(rd.result_path)
    rd.update_status(state="done")
    return store, rd.run_id


def test_shared_helpers_still_speak_cli():
    try:
        _refuse_text_dest("RID", "/tmp")
    except runstore.RunStoreError as e:
        text = str(e)
    else:
        raise AssertionError("expected a directory refusal")
    assert "pass --to FILE" in text
    fallback = _grok_bot_apply_message(home="/tmp")
    assert "agentdescent apply <run_id> --to <dir>" in fallback


def test_mcp_apply_wording_rewrites_known_phrases():
    assert _mcp_apply_wording("--to PATH") == "to"
    assert "--to" not in _mcp_apply_wording(
        "RID evolved a single text artifact and '/tmp' is a directory; "
        "pass --to FILE to write it to a file, or read it with `show`")
    assert "agentdescent" not in _mcp_apply_wording(
        "materialize with `agentdescent apply <run_id> --to <dir>` and ask")
    run_id = "20260101-000000-abc123"
    dest = "/tmp/agentdescent-apply-" + run_id
    out = _mcp_apply_wording(
        f"First materialize without touching Grok Bot's store: "
        f"`agentdescent apply {run_id} --to {dest}`; then ask Grok Bot "
        "to save each file below as a user skill:")
    assert "agentdescent apply" not in out and "--to" not in out
    assert f"call apply with this run_id and to={dest}" in out
    assert "install_to=grok-bot" in out


def test_mcp_apply_text_dir_names_to_not_flag(tmp_path, monkeypatch, capsys):
    store, rid, _ = _make_text_run(tmp_path)
    dest = tmp_path / "csv-total"
    dest.mkdir()
    (dest / "SKILL.md").write_text("skill\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)

    mcp = Tools(store, surface_write_dirs=(str(tmp_path),)).apply(
        run_id=rid, to=str(dest), dry_run=True)
    assert "error" in mcp
    assert "is a directory" in mcp["error"]
    assert "to" in mcp["error"]
    assert "--to" not in mcp["error"]
    assert "agentdescent" not in mcp["error"]

    code = cli.main(["--store", store, "--json", "apply", rid,
                     "--to", str(dest), "--dry-run"])
    payload = json.loads(capsys.readouterr().out)
    assert code == 2 and payload["ok"] is False
    assert "is a directory" in payload["error"] and "--to FILE" in payload["error"]


def test_mcp_show_text_dir_apply_plan_names_to(tmp_path, monkeypatch):
    store, rid, target = _make_text_run(tmp_path)
    # Point the run's target at a directory by replacing the file with a dir
    # after the result is saved -- show previews apply against spec.target.
    target.unlink()
    target.mkdir()
    monkeypatch.chdir(tmp_path)
    shown = Tools(store).show(rid)
    plan = shown["apply_plan"]
    assert "error" in plan
    assert "is a directory" in plan["error"]
    assert "--to" not in plan["error"]
    assert "agentdescent" not in plan["error"]


def test_mcp_apply_grok_bot_run_names_tool_not_cli(tmp_path, monkeypatch, capsys):
    store, rid = _make_library_run(tmp_path)
    fake_home = tmp_path / "fake-home"
    work = tmp_path / "work"
    work.mkdir()
    monkeypatch.chdir(work)

    mcp = Tools(store, surface_write_dirs=(str(tmp_path),)).apply(
        run_id=rid, install_to="grok-bot", home=str(fake_home), dry_run=True)
    assert "error" in mcp
    assert "ask Grok Bot to save" in mcp["error"]
    assert "user skill" in mcp["error"]
    assert "call apply with this run_id and to=" in mcp["error"]
    assert "agentdescent apply" not in mcp["error"]
    assert "--to" not in mcp["error"]
    assert "SKILL.md" in mcp["error"]
    assert not (work / "grok-bot").exists()

    code = cli.main(["--store", store, "apply", rid, "--install-to", "grok-bot",
                     "--home", str(fake_home), "--dry-run"])
    assert code == 2
    err = capsys.readouterr().err
    assert "agentdescent apply" in err and "--to" in err
    assert "ask Grok Bot to save" in err


def test_mcp_show_policy_slot_needs_to_not_flag(tmp_path):
    store, rid = _make_policy_slot_run(tmp_path)
    shown = Tools(store).show(rid)
    assert shown["apply_plan"]["needs"] == "to"
    assert "--to" not in json.dumps(shown["apply_plan"])


def test_tool_descriptions_name_field_refusals():
    apply_desc = TOOL_DESCRIPTIONS["apply"]
    assert "to" in apply_desc and "install_to" in apply_desc
    assert "agentdescent apply --to" in apply_desc  # named as what is *not* used
    show_desc = TOOL_DESCRIPTIONS["show"]
    assert "apply_plan" in show_desc
    assert "--to FILE" in show_desc  # named as what is *not* returned
