"""MCP status/show/diagnose name tools, not CLI, in stored run text (#1335)."""

from __future__ import annotations

import json

import pytest

from agentdescent import cli, runstore
from agentdescent.mcp import Tools, _mcp_gate_wording

from tests.test_mcp_plan_dropped_fixture_wording import _NOTE

_REFLECTOR_ERROR = (
    "check the reflector's model and credentials (`agentdescent doctor`)"
)


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    return str(tmp_path / "runs")


def _pinned_run(store, *, notes=None, error=None):
    rd = runstore.create({"name": "x"}, store=store)
    kwargs = {}
    if notes is not None:
        kwargs["notes"] = notes
    if error is not None:
        kwargs["error"] = error
    if kwargs:
        rd.update_status(**kwargs)
    return rd


def test_mcp_gate_wording_rewrites_parenthetical_doctor():
    rewritten = _mcp_gate_wording(_REFLECTOR_ERROR)
    assert "(`doctor`)" in rewritten
    assert "agentdescent doctor" not in rewritten
    # More specific "lists them" phrases must stay the #1329 wording.
    listed = _mcp_gate_wording("(`agentdescent doctor` lists them)")
    assert listed == "(call `doctor` for the list)"
    assert "(`doctor`)" not in listed


def test_mcp_status_notes_name_demo_not_cli(store):
    rd = _pinned_run(store, notes=[_NOTE])
    payload = Tools(store).status(rd.run_id)
    notes = " ".join(
        n for n in (payload.get("notes") or []) if isinstance(n, str))
    assert "data.csv" in notes and "inline" in notes
    assert "a `demo` call with algorithm=ace writes" in notes
    assert "agentdescent demo" not in notes
    assert "--algorithm" not in notes
    assert "--dir" not in notes
    listed = Tools(store).status()
    listed_notes = " ".join(
        n for n in (listed["runs"][0].get("notes") or []) if isinstance(n, str))
    assert "a `demo` call with algorithm=ace writes" in listed_notes
    assert "agentdescent demo" not in listed_notes


def test_cli_status_json_and_status_file_still_name_demo_algorithm(store, capsys):
    rd = _pinned_run(store, notes=[_NOTE])
    assert cli.main(["--store", store, "--json", "status", rd.run_id]) == 0
    payload = json.loads(capsys.readouterr().out)
    notes = " ".join(payload["notes"])
    assert "agentdescent demo --algorithm ace --dir <dir>" in notes
    assert "a `demo` call with algorithm=" not in notes
    on_disk = " ".join(rd.status().notes)
    assert "agentdescent demo --algorithm ace --dir <dir>" in on_disk
    assert "a `demo` call with algorithm=" not in on_disk


def test_mcp_show_and_diagnose_name_doctor_not_cli(store):
    rd = _pinned_run(store, error=_REFLECTOR_ERROR)
    shown = Tools(store).show(rd.run_id)
    assert "(`doctor`)" in shown["error"]
    assert "agentdescent doctor" not in shown["error"]
    diagnosed = Tools(store).diagnose(rd.run_id)
    blob = json.dumps(diagnosed)
    assert "(`doctor`)" in diagnosed["summary"]
    assert "(`doctor`)" in diagnosed["evidence"]["error"]
    assert "agentdescent doctor" not in blob
    recs = " ".join(diagnosed.get("recommendations") or [])
    assert "doctor" in recs


def test_cli_show_and_diagnose_still_name_agentdescent_doctor(store, capsys):
    rd = _pinned_run(store, error=_REFLECTOR_ERROR)
    assert cli.main(["--store", store, "--json", "show", rd.run_id]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert "agentdescent doctor" in shown["error"]
    assert "(`doctor`)" not in shown["error"]
    assert cli.main(["--store", store, "--json", "diagnose", rd.run_id]) == 0
    diagnosed = json.loads(capsys.readouterr().out)
    assert "agentdescent doctor" in diagnosed["summary"]
    assert "agentdescent doctor" in diagnosed["evidence"]["error"]
    assert "(`doctor`)" not in json.dumps(diagnosed)
