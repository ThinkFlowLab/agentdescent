"""apply --install-to refuses a single text artifact instead of writing it as the skills root (#1411)."""

from __future__ import annotations

import json
import os

import pytest

from agentdescent import cli


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _run(capsys, *args):
    rc = cli.main([*args])
    cap = capsys.readouterr()
    out = cap.out
    return rc, json.loads(out) if out.strip().startswith("{") else out


_HOSTS = {
    "opencode": (".config", "opencode", "skill"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "dsh": (".dsh", "skills"),
}


def _text_run(tmp_path, capsys):
    d = tmp_path / "tx"
    rc, out = _run(capsys, "demo", "--dir", str(d), "--kind", "text", "--json")
    assert rc == 0
    return d, out["run_id"]


def _text_artifact(tmp_path, capsys):
    d, _ = _text_run(tmp_path, capsys)
    work = tmp_path / "tx-campaign"
    rc, _ = _run(capsys, "campaign", str(d / "spec.json"), "--workdir", str(work), "--json")
    assert rc == 0
    assert (work / "prompt.txt").is_file()
    return work / "prompt.txt"


def _skill_dir_artifact(tmp_path, capsys):
    d = tmp_path / "sd"
    rc, _ = _run(capsys, "demo", "--dir", str(d), "--kind", "skill_dir",
                 "--algorithm", "evoskill", "--json")
    assert rc == 0
    work = tmp_path / "sd-campaign"
    rc, _ = _run(capsys, "campaign", str(d / "spec.json"), "--workdir", str(work), "--json")
    assert rc == 0
    return work / "csv-total"


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_text_run_install_to_host_is_refused_and_writes_nothing(tmp_path, capsys, host):
    _, rid = _text_run(tmp_path, capsys)
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])
    for extra in ([], ["--dry-run"]):
        rc, out = _run(capsys, "apply", rid, "--install-to", host, "--home", str(home),
                       "--json", *extra)
        assert rc == 2
        assert "--install-to" in out["error"] and "--to FILE" in out["error"]
        assert not root.exists()
        assert not home.exists()


def test_text_run_install_to_path_is_refused(tmp_path, capsys):
    _, rid = _text_run(tmp_path, capsys)
    dest = tmp_path / "manual-skills"
    rc, out = _run(capsys, "apply", rid, "--install-to", str(dest), "--json")
    assert rc == 2
    assert not dest.exists()


def test_text_run_install_to_existing_skills_root_is_refused_with_same_message(tmp_path, capsys):
    _, rid = _text_run(tmp_path, capsys)
    home = tmp_path / "h"
    root = home / ".codex" / "skills"
    (root / "existing").mkdir(parents=True)
    (root / "existing" / "SKILL.md").write_text("---\nname: existing\n---\n")
    rc, out = _run(capsys, "apply", rid, "--install-to", "codex", "--home", str(home), "--json")
    assert rc == 2
    assert "--to FILE" in out["error"]
    assert root.is_dir()
    assert (root / "existing" / "SKILL.md").is_file()


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_text_from_install_to_host_is_refused_and_writes_nothing(tmp_path, capsys, host):
    src = _text_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])
    rc, out = _run(capsys, "apply", "--from", str(src), "--install-to", host,
                   "--home", str(home), "--json")
    assert rc == 2
    assert "--from" in out["error"] and "--to FILE" in out["error"]
    assert not home.exists()


def test_text_from_install_to_path_dry_run_is_refused(tmp_path, capsys):
    src = _text_artifact(tmp_path, capsys)
    dest = tmp_path / "manual"
    rc, _ = _run(capsys, "apply", "--from", str(src), "--install-to", str(dest),
                 "--dry-run", "--json")
    assert rc == 2
    assert not dest.exists()


def test_refused_text_install_leaves_later_skill_install_working(tmp_path, capsys):
    src = _text_artifact(tmp_path, capsys)
    skill = _skill_dir_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    rc, _ = _run(capsys, "apply", "--from", str(src), "--install-to", "codex",
                 "--home", str(home), "--json")
    assert rc == 2
    rc, _ = _run(capsys, "apply", "--from", str(skill), "--install-to", "codex",
                 "--home", str(home), "--json")
    assert rc == 0
    assert (home / ".codex" / "skills" / "csv-total" / "SKILL.md").is_file()


def test_text_to_file_is_unchanged(tmp_path, capsys):
    d, rid = _text_run(tmp_path, capsys)
    src = _text_artifact(tmp_path, capsys)
    dest = tmp_path / "out" / "prompt.txt"
    rc, _ = _run(capsys, "apply", "--from", str(src), "--to", str(dest), "--json")
    assert rc == 0
    assert dest.read_text() == src.read_text()
    dest2 = tmp_path / "out2" / "prompt.txt"
    rc, _ = _run(capsys, "apply", rid, "--to", str(dest2), "--json")
    assert rc == 0
    assert dest2.is_file()


def test_text_from_symlink_keeps_symlink_refusal(tmp_path, capsys):
    src = _text_artifact(tmp_path, capsys)
    link = tmp_path / "link.txt"
    os.symlink(src, link)
    rc, out = _run(capsys, "apply", "--from", str(link), "--install-to", "codex",
                   "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    assert "symlink" in out["error"]


def test_text_install_to_grok_bot_is_refused_like_other_hosts(tmp_path, capsys):
    # #1419: a text --from file is refused like the other hosts (#1411),
    # instead of the grok-bot "save each skill as a user skill" hint.
    src = _text_artifact(tmp_path, capsys)
    rc, out = _run(capsys, "apply", "--from", str(src), "--install-to", "grok-bot",
                   "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    assert "a single text artifact" in out["error"] and "--to FILE" in out["error"]
    assert "grok-bot does not allow direct writes" not in out["error"]


def test_mcp_text_install_to_is_refused(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, rid = _text_run(tmp_path, capsys)
    src = _text_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    out = Tools().apply(None, source=str(src), install_to="opencode", home=str(home),
                        dry_run=True)
    assert "error" in out, out
    assert "install_to" in out["error"] and "to=FILE" in out["error"]
    out = Tools().apply(rid, install_to="dsh", home=str(home), dry_run=True)
    assert "error" in out, out
    assert "install_to" in out["error"]
    assert not home.exists()
