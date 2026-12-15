"""apply --install-to puts a skill_dir run under its own name in the host skills root (#1406)."""

from __future__ import annotations

import json
import shutil

import pytest

from agentdescent import cli


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    for var in ("CODEX_HOME", "DSH_HOME", "XDG_CONFIG_HOME", "CLAUDE_CONFIG_DIR"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.chdir(tmp_path)


def _demo_run(tmp_path, capsys, name, *extra):
    d = tmp_path / name
    assert cli.main(["demo", "--dir", str(d), "--json", *extra]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["kind"] == "skill_dir"
    return d, out["run_id"]


def _apply(capsys, *args):
    rc = cli.main(["apply", *args])
    captured = capsys.readouterr()
    return rc, json.loads(captured.out) if captured.out.strip() else None


_HOSTS = {
    "opencode": (".config", "opencode", "skill"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "dsh": (".dsh", "skills"),
}


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_skill_dir_install_to_host_lands_under_skill_name(tmp_path, capsys, host):
    _, rid = _demo_run(tmp_path, capsys, "ev-sd")
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])

    rc, plan = _apply(capsys, rid, "--install-to", host, "--home", str(home), "--dry-run")
    assert rc == 0
    assert plan["dest"].endswith(str(root / "csv-total"))
    assert not root.exists()

    rc, plan = _apply(capsys, rid, "--install-to", host, "--home", str(home))
    assert rc == 0
    assert (root / "csv-total" / "SKILL.md").is_file()
    assert (root / "csv-total" / "references" / "rules.md").is_file()
    assert not (root / "SKILL.md").exists()


def test_skill_dir_install_to_path_and_to_unchanged(tmp_path, capsys):
    _, rid = _demo_run(tmp_path, capsys, "ev-sd")
    rc, _ = _apply(capsys, rid, "--install-to", str(tmp_path / "manual-skills"))
    assert rc == 0
    assert (tmp_path / "manual-skills" / "csv-total" / "SKILL.md").is_file()
    assert not (tmp_path / "manual-skills" / "SKILL.md").exists()

    # `--to` still names the skill directory itself.
    rc, _ = _apply(capsys, rid, "--to", str(tmp_path / "to-dir"))
    assert rc == 0
    assert (tmp_path / "to-dir" / "SKILL.md").is_file()
    assert not (tmp_path / "to-dir" / "csv-total").exists()


def test_two_skill_dir_runs_do_not_share_skill_md(tmp_path, capsys):
    d1, rid1 = _demo_run(tmp_path, capsys, "ev-a")
    d2, rid2 = _demo_run(tmp_path, capsys, "ev-b")
    shutil.copytree(d2 / "csv-total", d2 / "csv-other")
    spec = json.loads((d2 / "spec.json").read_text())
    spec["target"] = str(d2 / "csv-other")
    (d2 / "spec2.json").write_text(json.dumps(spec))
    assert cli.main(["evolve", str(d2 / "spec2.json"), "--json"]) == 0
    rid2 = json.loads(capsys.readouterr().out)["run_id"]

    home = tmp_path / "h"
    root = home / ".claude" / "skills"
    assert _apply(capsys, rid1, "--install-to", "claude-code", "--home", str(home))[0] == 0
    first = (root / "csv-total" / "SKILL.md").read_text()
    assert _apply(capsys, rid2, "--install-to", "claude-code", "--home", str(home))[0] == 0
    assert (root / "csv-total" / "SKILL.md").read_text() == first
    assert (root / "csv-other" / "SKILL.md").is_file()
    assert not (root / "SKILL.md").exists()


def test_skill_library_install_to_unchanged(tmp_path, capsys):
    d = tmp_path / "ev-lib"
    assert cli.main(["demo", "--dir", str(d), "--kind", "skill_library", "--json"]) == 0
    rid = json.loads(capsys.readouterr().out)["run_id"]
    home = tmp_path / "h"
    rc, _ = _apply(capsys, rid, "--install-to", "claude-code", "--home", str(home))
    assert rc == 0
    root = home / ".claude" / "skills"
    assert (root / "csv-total" / "SKILL.md").is_file()
    assert not (root / d.name).exists()
    assert not (root / "csv-total" / "csv-total").exists()


def test_mcp_apply_install_to_matches_cli(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, rid = _demo_run(tmp_path, capsys, "ev-sd")
    home = tmp_path / "h"
    out = Tools().apply(rid, install_to="dsh", home=str(home), dry_run=True)
    assert "error" not in out, out
    assert out["dest"].endswith(str(home / ".dsh" / "skills" / "csv-total"))
    out = Tools().apply(rid, install_to="dsh", home=str(home))
    assert "error" not in out, out
    assert (home / ".dsh" / "skills" / "csv-total" / "SKILL.md").is_file()
    assert not (home / ".dsh" / "skills" / "SKILL.md").exists()
