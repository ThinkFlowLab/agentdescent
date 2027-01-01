"""MCP demo/diagnose must not recommend a bare apply the allowlist will refuse (#1339)."""

from __future__ import annotations

import os

from agentdescent import cli
from agentdescent.mcp import (
    TOOL_DESCRIPTIONS,
    Tools,
    _mcp_demo_next,
    _mcp_diagnose_recommendations,
)


def test_mcp_demo_next_names_to_when_fixture_is_outside_allowlist():
    payload = {"algorithm": "gepa", "dir": "/tmp/agentdescent-demo-abc"}
    steps = _mcp_demo_next(
        payload, write_dirs=("/workspace", "/home/user/.agentdescent"))
    assert any("call show with this run_id" in step for step in steps)
    assert any(
        "to=<a path under an allowed write root>" in step
        and "dry_run=true" in step
        for step in steps)
    assert all(
        "call apply with this run_id and dry_run=true to preview the write"
        not in step
        for step in steps)
    assert any("algorithm_spec" in step for step in steps)
    assert all("agentdescent " not in step for step in steps)


def test_mcp_demo_next_keeps_bare_apply_when_fixture_is_allowed():
    payload = {"algorithm": "gepa", "dir": "/tmp/agentdescent-demo-abc"}
    steps = _mcp_demo_next(payload, write_dirs=("/tmp",))
    assert (
        "call apply with this run_id and dry_run=true to preview the write"
        in steps)
    assert all("allowed write root" not in step for step in steps)


def test_mcp_demo_next_names_to_when_allowlist_is_empty():
    payload = {"algorithm": None, "dir": "/tmp/agentdescent-demo-abc"}
    steps = _mcp_demo_next(payload, write_dirs=())
    assert any("to=<a path under an allowed write root>" in step for step in steps)
    assert any("list_algorithms" in step for step in steps)


def test_mcp_diagnose_recommendations_name_to_when_target_is_outside():
    recs = [
        "review the diff: `agentdescent show 20260101-000000-abc123`",
        "preview the write: `agentdescent apply 20260101-000000-abc123 "
        "--dry-run`, then rerun it without --dry-run",
    ]
    out = _mcp_diagnose_recommendations(
        recs, "20260101-000000-abc123",
        target="/tmp/agentdescent-demo-abc/csv-total",
        write_dirs=("/workspace",))
    text = " ".join(out)
    assert "call show with this run_id" in text
    assert "to=<a path under an allowed write root>" in text
    assert "then call apply without dry_run with the same to" in text
    assert "call apply with this run_id and dry_run=true, then call apply" not in text
    assert "agentdescent" not in text
    assert "--dry-run" not in text


def test_mcp_diagnose_recommendations_keep_bare_apply_without_a_target():
    recs = [
        "preview the write: `agentdescent apply 20260101-000000-abc123 "
        "--dry-run`, then rerun it without --dry-run",
    ]
    out = _mcp_diagnose_recommendations(recs, "20260101-000000-abc123")
    text = " ".join(out)
    assert "call apply with this run_id and dry_run=true, then call apply without dry_run" in text
    assert "allowed write root" not in text


def test_mcp_demo_then_diagnose_and_apply_on_default_allowlist(tmp_path, monkeypatch, capsys):
    """Live Path A: next/diagnose name `to`; bare apply is refused; `to` works."""
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setenv("AGENTDESCENT_HOME", str(home))
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    store = str(tmp_path / "runs")
    tools = Tools(store)
    out = tools.demo()
    assert out.get("ok") is True, out
    assert out.get("dir")
    assert not out["dir"].startswith(str(tmp_path))
    assert any("to=<a path under an allowed write root>" in step
               for step in out["next"])
    assert all(
        "call apply with this run_id and dry_run=true to preview the write"
        not in step
        for step in out["next"])

    diagnosed = tools.diagnose(out["run_id"])
    recs = " ".join(diagnosed.get("recommendations") or [])
    assert "to=<a path under an allowed write root>" in recs
    assert "agentdescent" not in recs

    shown = tools.show(out["run_id"])
    target = shown["target"]
    refused = tools.apply(out["run_id"], dry_run=True)
    assert "error" in refused
    assert "write allowlist" in refused["error"]
    assert "AGENTDESCENT_SURFACE_WRITE_DIRS" in refused["error"]
    assert target in refused["error"] or os.path.abspath(target) in refused["error"]

    dest = home / "demo-preview"
    previewed = tools.apply(out["run_id"], to=str(dest), dry_run=True)
    assert "error" not in previewed, previewed
    assert previewed.get("dest") == str(dest)
    assert previewed.get("written")

    # CLI bare demo footer is unchanged: it still says the dir is removed
    # and points at `--dir`, not at a Path A allowlist `to`.
    code = cli.main(["--store", store, "demo"])
    printed = capsys.readouterr()
    assert code == 0
    assert "removed at exit" in printed.out
    assert "agentdescent demo --dir ./demo" in printed.out
    assert "allowed write root" not in printed.out
    assert "dry_run=true" not in printed.out


def test_cli_demo_dir_footer_still_names_cli_apply(tmp_path, capsys):
    store = str(tmp_path / "runs")
    kept = tmp_path / "demo"
    code = cli.main(["--store", store, "demo", "--dir", str(kept)])
    printed = capsys.readouterr()
    assert code == 0
    assert "agentdescent apply " in printed.out
    assert "--dry-run" in printed.out
    assert "allowed write root" not in printed.out
    assert "dry_run=true" not in printed.out


def test_demo_and_diagnose_descriptions_mention_to_when_outside_allowlist():
    demo = TOOL_DESCRIPTIONS["demo"]
    assert "dry_run=true" in demo
    assert "allowed write root" in demo or "write allowlist" in demo
    assert "algorithm_spec" in demo
    diagnose = TOOL_DESCRIPTIONS["diagnose"]
    assert "dry_run=true" in diagnose
    assert "allowed write root" in diagnose or "write allowlist" in diagnose
