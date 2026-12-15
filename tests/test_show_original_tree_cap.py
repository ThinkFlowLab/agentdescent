"""`show` reads a spec run's original tree with the cap the run used (#1427)."""

from __future__ import annotations

import json
import os
import shutil

import pytest

from agentdescent import cli

from tests.test_runstore_cli import _cli, store  # noqa: F401  (fixture)


@pytest.fixture
def stub_codex(tmp_path, monkeypatch):
    """A `codex` on PATH: the plugin host check needs the binary, and CI has none."""
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "codex"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED_SKILL = os.path.join(REPO, "integrations", "claude-code", "skills", "agentdescent")
OFFLINE = {"agent": {"ref": "agentdescent.demo:offline_agent"},
           "reflect": {"ref": "agentdescent.demo:offline_reflector", "call": False}}


def _cases(tmp_path):
    path = tmp_path / "cases.jsonl"
    rows = [{"prompt": "What is the total?", "gold": "3",
             "fixtures": {"data.csv": "id,amount\n1,1\n2,2\n"}}] * 6
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(path)


def _run(tmp_path, store, target, kind, **extra):
    spec = dict(kind=kind, target=str(target),
                data={"path": _cases(tmp_path), "prompt": "prompt", "gold": "gold"},
                score="contains", evolve={"rounds": 1, "n_workers": 1, "seed": 0},
                **OFFLINE, **extra)
    path = tmp_path / f"{kind}.json"
    path.write_text(json.dumps(spec))
    code, out = _cli("--store", store, "evolve", str(path), "--max-calls", "4")
    assert code == 0, out
    runs = sorted(os.listdir(store))
    return runs[-1]


def _skill(tmp_path):
    dst = tmp_path / "skill" / "agentdescent"
    shutil.copytree(SHIPPED_SKILL, dst)
    assert os.path.getsize(dst / "SKILL.md") > 28_000
    return dst


def _unchanged_added(out, payload):
    """Files `apply would` calls unchanged that the diff shows as newly added."""
    unchanged = set(payload["apply_plan"].get("unchanged", []))
    return [p for p in unchanged if f"--- /dev/null\n+++ b/{p}\n" in out]


@pytest.mark.parametrize("kind", ["skill_dir", "plugin"])
def test_show_on_the_shipped_skill_or_plugin_shows_the_real_diff(tmp_path, store, kind,
                                                                 stub_codex):
    if kind == "skill_dir":
        target, extra = _skill(tmp_path), {}
    else:
        # The Codex bundle `install codex` writes.
        home = tmp_path / "H"
        code, out = _cli("install", "codex", "--home", str(home))
        assert code == 0, out
        target, extra = home / ".codex", {"host": "codex"}
        assert os.path.getsize(target / "skills" / "agentdescent" / "SKILL.md") > 28_000
    rid = _run(tmp_path, store, target, kind, **extra)
    payload = cli.show_payload(rid, store=store)
    assert "diff_note" not in payload
    code, out = _cli("--store", store, "show", rid)
    assert code == 0
    skill = "SKILL.md" if kind == "skill_dir" else "skills/agentdescent/SKILL.md"
    assert skill in payload["apply_plan"]["unchanged"]
    assert _unchanged_added(payload["diff"], payload) == []
    assert f"--- /dev/null\n+++ b/{skill}" not in out
    assert "note: could not read original" not in out


def test_unreadable_original_is_reported_in_human_show(tmp_path, store):
    target = _skill(tmp_path)
    rid = _run(tmp_path, store, target, "skill_dir")
    # The original grows past the spec's cap after the run.
    with open(target / "SKILL.md", "a") as f:
        f.write("x" * 10_000)
    payload = cli.show_payload(rid, store=store)
    assert "diff_note" in payload
    assert "could not read original" in payload["diff_note"]
    assert "`agg_config.trust_region_chars`" in payload["diff_note"]
    code, out = _cli("--store", store, "show", rid)
    assert "note: could not read original" in out
    assert out.index("note: could not read original") < out.index("--- /dev/null")
