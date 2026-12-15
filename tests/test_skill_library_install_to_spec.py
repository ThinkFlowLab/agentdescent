"""apply --install-to on a skill_library demo run leaves the run's spec.json out of the host skills root (#1405)."""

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
    assert cli.main(["demo", "--dir", str(d), "--kind", "skill_library", "--json",
                     *extra]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["kind"] == "skill_library"
    return d, out["run_id"]


def _apply(capsys, *args):
    rc = cli.main(["apply", *args])
    captured = capsys.readouterr()
    return rc, json.loads(captured.out) if captured.out.strip() else None


def _files(root):
    return sorted(str(p.relative_to(root)).replace("\\", "/")
                  for p in root.rglob("*") if p.is_file())


_HOSTS = {
    "opencode": (".config", "opencode", "skill"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "dsh": (".dsh", "skills"),
}

_SKILL_FILES = [
    "csv-total/SKILL.md",
    "csv-total/references/rules.md",
    "date-parse/SKILL.md",
    "date-parse/references/rules.md",
]


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_library_demo_install_to_host_writes_only_skill_files(tmp_path, capsys, host):
    d, rid = _demo_run(tmp_path, capsys, "ev-lib")
    assert (d / "spec.json").is_file()
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])

    rc, plan = _apply(capsys, rid, "--install-to", host, "--home", str(home), "--dry-run")
    assert rc == 0
    assert plan["written"] == _SKILL_FILES
    assert not root.exists()

    rc, plan = _apply(capsys, rid, "--install-to", host, "--home", str(home))
    assert rc == 0
    assert "spec.json" not in plan["written"]
    assert _files(root) == _SKILL_FILES


def test_library_evoskill_demo_install_to_host_has_no_spec(tmp_path, capsys):
    _, rid = _demo_run(tmp_path, capsys, "ev-evo", "--algorithm", "evoskill")
    home = tmp_path / "h"
    rc, _ = _apply(capsys, rid, "--install-to", "opencode", "--home", str(home))
    assert rc == 0
    files = _files(home / ".config" / "opencode" / "skill")
    assert "csv-total/SKILL.md" in files
    assert all("/" in f for f in files), files


def test_library_install_to_path_has_no_spec(tmp_path, capsys):
    _, rid = _demo_run(tmp_path, capsys, "ev-lib")
    dest = tmp_path / "manual-skills"
    rc, plan = _apply(capsys, rid, "--install-to", str(dest))
    assert rc == 0
    assert plan["written"] == _SKILL_FILES
    assert _files(dest) == _SKILL_FILES


def test_plain_apply_back_to_demo_target_unchanged(tmp_path, capsys):
    d, rid = _demo_run(tmp_path, capsys, "ev-lib")
    rc, plan = _apply(capsys, rid, "--dry-run")
    assert rc == 0
    assert plan["unchanged"] == ["spec.json"]
    assert plan["extra"] == ["cases.jsonl"]
    rc, _ = _apply(capsys, rid)
    assert rc == 0
    assert (d / "spec.json").is_file()


def test_to_dir_still_writes_the_whole_library_tree(tmp_path, capsys):
    _, rid = _demo_run(tmp_path, capsys, "ev-lib")
    dest = tmp_path / "to-dir"
    rc, plan = _apply(capsys, rid, "--to", str(dest))
    assert rc == 0
    assert "spec.json" in plan["written"]


def test_unrelated_top_level_spec_json_is_still_installed(tmp_path, capsys):
    d, _ = _demo_run(tmp_path, capsys, "seed")
    lib = tmp_path / "lib"
    lib.mkdir()
    for name in ("csv-total", "date-parse"):
        shutil.copytree(d / name, lib / name)
    (lib / "cases.jsonl").write_text((d / "cases.jsonl").read_text())
    (lib / "spec.json").write_text('{"hello": "world", "target": "/elsewhere"}\n')
    spec = json.loads((d / "spec.json").read_text())
    spec["target"] = str(lib)
    spec["data"]["path"] = str(lib / "cases.jsonl")
    (tmp_path / "lib-spec.json").write_text(json.dumps(spec))
    assert cli.main(["evolve", str(tmp_path / "lib-spec.json"), "--json"]) == 0
    rid = json.loads(capsys.readouterr().out)["run_id"]

    home = tmp_path / "h"
    rc, plan = _apply(capsys, rid, "--install-to", "codex", "--home", str(home))
    assert rc == 0
    assert "spec.json" in plan["written"]
    assert (home / ".codex" / "skills" / "spec.json").is_file()


def test_demo_spec_still_plans_and_evolves(tmp_path, capsys):
    d, _ = _demo_run(tmp_path, capsys, "ev-lib")
    assert cli.main(["plan", str(d / "spec.json")]) == 0
    capsys.readouterr()
    assert cli.main(["evolve", str(d / "spec.json"), "--json"]) == 0


def test_mcp_apply_install_to_has_no_spec(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    _, rid = _demo_run(tmp_path, capsys, "ev-lib")
    home = tmp_path / "h"
    out = Tools().apply(rid, install_to="opencode", home=str(home), dry_run=True)
    assert "error" not in out, out
    assert out["written"] == _SKILL_FILES
    out = Tools().apply(rid, install_to="opencode", home=str(home))
    assert "error" not in out, out
    assert _files(home / ".config" / "opencode" / "skill") == _SKILL_FILES
