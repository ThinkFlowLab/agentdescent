"""``cancel --json`` and ``resume --json`` answer with the status object.

``--json`` is accepted on every verb ("machine-readable output"), and the
error path of ``cancel`` / ``resume`` already answers ``{"ok": false, ...}``
(#658). The success path still printed the human status line, so a script
reading stdout under ``--json`` got no JSON. MCP ``cancel`` / ``resume``
return the status object (``RunStatus.to_dict()``); the CLI now prints the
same object under ``--json``. Plain output is unchanged.
"""

import io
import json
import os
from contextlib import redirect_stderr, redirect_stdout

import pytest

from agentdescent import cli

from test_plugin_host_cli import _clis
from test_resume_host_cli import _stopped_run


@pytest.fixture
def launches(monkeypatch):
    from agentdescent import runstore

    calls = []

    def spy(rd, **kw):
        calls.append(rd.run_id)
        return rd.update_status(state="running", pid=os.getpid())

    monkeypatch.setattr(runstore, "launch", spy)
    return calls


def _run(argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = cli.main(argv)
    return code, out.getvalue(), err.getvalue()


@pytest.mark.parametrize("before", [False, True])
def test_resume_json_prints_the_status_object(tmp_path, monkeypatch, launches, before):
    _clis(monkeypatch, "opencode", "claude")
    store, rd = _stopped_run(tmp_path)
    argv = ["--store", store] + (["--json", "resume", rd.run_id]
                                 if before else ["resume", rd.run_id, "--json"])
    code, out, err = _run(argv)
    assert code == 0
    payload = json.loads(out)
    assert payload["run_id"] == rd.run_id
    assert payload["state"] == "running"
    assert launches == [rd.run_id]


@pytest.mark.parametrize("before", [False, True])
def test_cancel_json_prints_the_status_object(tmp_path, before):
    store, rd = _stopped_run(tmp_path)
    argv = ["--store", store] + (["--json", "cancel", rd.run_id]
                                 if before else ["cancel", rd.run_id, "--json"])
    code, out, err = _run(argv)
    assert code == 0
    payload = json.loads(out)
    assert payload["run_id"] == rd.run_id
    assert payload["state"] == "cancelled"


@pytest.mark.parametrize("verb", ["resume", "cancel"])
def test_plain_output_is_still_the_status_line(tmp_path, monkeypatch, launches, verb):
    _clis(monkeypatch, "opencode", "claude")
    store, rd = _stopped_run(tmp_path)
    code, out, err = _run(["--store", store, verb, rd.run_id])
    assert code == 0
    assert out.startswith(rd.run_id)
    with pytest.raises(json.JSONDecodeError):
        json.loads(out)
