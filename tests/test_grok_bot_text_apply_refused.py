"""apply --install-to grok-bot refuses a single text artifact like the other hosts (#1419).

Before, the grok-bot hint listed `<stage>/<internal state key>` and suggested
`apply <run_id> --to <stage>`, which writes `<stage>` itself as a file, so the
listed path never existed. A text `--from` file was listed as "a user skill".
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
    out = cap.out
    return rc, json.loads(out) if out.strip().startswith("{") else out


def _demo(tmp_path, capsys, name, *extra):
    rc, out = _run(capsys, "demo", "--dir", str(tmp_path / name), *extra, "--json")
    assert rc == 0, out
    return tmp_path / name, out["run_id"]


def _assert_text_refusal(rc, err, subject):
    assert rc == 2
    assert "grok-bot does not allow direct writes" not in err
    assert "agentdescent-apply-" not in err
    assert "as a user skill" not in err
    assert subject in err and "a single text artifact" in err
    assert "--to FILE" in err


@pytest.mark.parametrize("algorithm", [None, "gepa", "rrsi"])
def test_text_run_install_to_grok_bot_is_refused_with_to_file(tmp_path, capsys, algorithm):
    extra = ["--kind", "text"] + (["--algorithm", algorithm] if algorithm else [])
    _, rid = _demo(tmp_path, capsys, "tx", *extra)
    home = tmp_path / "h"
    for flags in ([], ["--dry-run"]):
        rc, out = _run(capsys, "apply", rid, "--install-to", "grok-bot", "--home",
                       str(home), "--json", *flags)
        _assert_text_refusal(rc, out["error"], f"{rid} evolved")
        assert "--install-to 'grok-bot'" in out["error"]
    rc, err = _run(capsys, "apply", rid, "--install-to", "grok-bot", "--home", str(home))
    assert rc == 2
    assert not home.exists()
    assert not os.path.lexists(os.path.join("/tmp", f"agentdescent-apply-{rid}"))


def test_text_run_grok_bot_refusal_matches_other_hosts(tmp_path, capsys):
    _, rid = _demo(tmp_path, capsys, "tx", "--kind", "text")
    home = str(tmp_path / "h")
    _, grok = _run(capsys, "apply", rid, "--install-to", "grok-bot", "--home", home, "--json")
    _, codex = _run(capsys, "apply", rid, "--install-to", "codex", "--home", home, "--json")
    assert grok["error"] == codex["error"].replace("'codex'", "'grok-bot'")


def test_text_from_file_install_to_grok_bot_is_refused(tmp_path, capsys):
    d, _ = _demo(tmp_path, capsys, "tx", "--kind", "text")
    src = d / "prompt.txt"
    rc, out = _run(capsys, "apply", "--from", str(src), "--install-to", "grok-bot",
                   "--home", str(tmp_path / "h"), "--json")
    _assert_text_refusal(rc, out["error"], f"--from {src} is")


def test_text_from_symlink_keeps_symlink_refusal_on_grok_bot(tmp_path, capsys):
    d, _ = _demo(tmp_path, capsys, "tx", "--kind", "text")
    link = tmp_path / "link.txt"
    os.symlink(d / "prompt.txt", link)
    rc, out = _run(capsys, "apply", "--from", str(link), "--install-to", "grok-bot",
                   "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    assert "symlink" in out["error"]


@pytest.mark.parametrize("kind,expected", [
    # #1425: every file of the skill(s), not only SKILL.md.
    ("skill_dir", ["/SKILL.md", "/references/rules.md"]),
    ("skill_library", ["/csv-total/SKILL.md", "/csv-total/references/rules.md",
                       "/date-parse/SKILL.md", "/date-parse/references/rules.md"]),
])
def test_skill_runs_keep_grok_bot_hint(tmp_path, capsys, kind, expected):
    _, rid = _demo(tmp_path, capsys, kind, "--kind", kind)
    rc, out = _run(capsys, "apply", rid, "--install-to", "grok-bot", "--home",
                   str(tmp_path / "h"), "--json")
    assert rc == 2
    err = out["error"]
    assert "grok-bot does not allow direct writes" in err
    assert "as a user skill" in err
    stage = os.path.join("/tmp", f"agentdescent-apply-{rid}")
    listed = [line.strip()[2:] for line in err.splitlines() if line.strip().startswith("- ")]
    assert listed == [stage + rel for rel in expected]


def test_skill_dir_from_keeps_grok_bot_hint(tmp_path, capsys):
    d, _ = _demo(tmp_path, capsys, "sd", "--kind", "skill_dir", "--algorithm", "evoskill")
    work = tmp_path / "sd-campaign"
    rc, _ = _run(capsys, "campaign", str(d / "spec.json"), "--workdir", str(work), "--json")
    assert rc == 0
    rc, out = _run(capsys, "apply", "--from", str(work / "csv-total"), "--install-to",
                   "grok-bot", "--home", str(tmp_path / "h"), "--json")
    assert rc == 2
    assert "grok-bot does not allow direct writes" in out["error"]
    assert "SKILL.md" in out["error"]


def test_mcp_text_install_to_grok_bot_is_refused_with_to_file(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    d, rid = _demo(tmp_path, capsys, "tx", "--kind", "text")
    _, ge_rid = _demo(tmp_path, capsys, "ge", "--algorithm", "gepa")
    home = str(tmp_path / "h")
    for r in (rid, ge_rid):
        out = Tools().apply(r, install_to="grok-bot", home=home, dry_run=True)
        assert "error" in out, out
        err = out["error"]
        assert f"run {r} evolved a single text artifact" in err
        assert "install_to 'grok-bot'" in err and "to=FILE" in err
        assert "agentdescent-apply-" not in err and "--to" not in err
    out = Tools().apply(None, source=str(d / "prompt.txt"), install_to="grok-bot",
                        home=home, dry_run=True)
    assert "error" in out, out
    assert "is a single text artifact" in out["error"] and "to=FILE" in out["error"]
    assert "as a user skill" not in out["error"]


def test_mcp_skill_runs_keep_grok_bot_hint(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, sd = _demo(tmp_path, capsys, "sd", "--kind", "skill_dir")
    _, sl = _demo(tmp_path, capsys, "sl", "--kind", "skill_library")
    out = Tools().apply(sd, install_to="grok-bot", home=str(tmp_path / "h"), dry_run=True)
    assert f"/tmp/agentdescent-apply-{sd}/SKILL.md" in out["error"]
    out = Tools().apply(sl, install_to="grok-bot", home=str(tmp_path / "h"), dry_run=True)
    assert f"/tmp/agentdescent-apply-{sl}/csv-total/SKILL.md" in out["error"]
    assert f"/tmp/agentdescent-apply-{sl}/date-parse/SKILL.md" in out["error"]
