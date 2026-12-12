"""apply --from --install-to follows the host-install rules of apply <run_id> (#1409)."""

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


def _run(capsys, *args):
    rc = cli.main([*args])
    out = capsys.readouterr().out
    return rc, json.loads(out) if out.strip().startswith("{") else out


def _campaign_artifact(tmp_path, capsys, name, *demo_args):
    d = tmp_path / name
    rc, _ = _run(capsys, "demo", "--dir", str(d), "--json", *demo_args)
    assert rc == 0
    work = tmp_path / f"{name}-campaign"
    rc, _ = _run(capsys, "campaign", str(d / "spec.json"), "--workdir", str(work), "--json")
    assert rc == 0, rc
    return d, work


def _files(root):
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


_HOSTS = {
    "opencode": (".config", "opencode", "skill"),
    "claude-code": (".claude", "skills"),
    "codex": (".codex", "skills"),
    "dsh": (".dsh", "skills"),
}

_LIB_FILES = [
    "csv-total/SKILL.md",
    "csv-total/references/rules.md",
    "date-parse/SKILL.md",
    "date-parse/references/rules.md",
]


def _skill_dir_artifact(tmp_path, capsys, name="sd"):
    _, work = _campaign_artifact(tmp_path, capsys, name, "--kind", "skill_dir",
                                   "--algorithm", "evoskill")
    art = work / "csv-total"
    assert (art / "SKILL.md").is_file()
    return art


def _library_artifact(tmp_path, capsys, name="lib"):
    _, work = _campaign_artifact(tmp_path, capsys, name, "--kind", "skill_library")
    art = work / name
    assert (art / "spec.json").is_file() and (art / "cases.jsonl").is_file()
    return art


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_skill_dir_from_install_to_host_lands_under_skill_name(tmp_path, capsys, host):
    art = _skill_dir_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])

    rc, plan = _run(capsys, "apply", "--from", str(art), "--install-to", host,
                    "--home", str(home), "--dry-run")
    assert rc == 0
    assert plan["dest"].endswith(str(root / "csv-total"))
    assert not root.exists()

    rc, _ = _run(capsys, "apply", "--from", str(art), "--install-to", host, "--home", str(home))
    assert rc == 0
    assert (root / "csv-total" / "SKILL.md").is_file()
    assert (root / "csv-total" / "references" / "column-amount.md").is_file()
    assert not (root / "SKILL.md").exists()


def test_skill_dir_from_install_to_path_lands_under_skill_name(tmp_path, capsys):
    art = _skill_dir_artifact(tmp_path, capsys)
    dest = tmp_path / "manual-skills"
    rc, _ = _run(capsys, "apply", "--from", str(art), "--install-to", str(dest))
    assert rc == 0
    assert _files(dest) == [
        "csv-total/SKILL.md",
        "csv-total/references/column-amount.md",
        "csv-total/references/rules.md",
    ]


def test_two_skill_dir_from_installs_do_not_share_skill_md(tmp_path, capsys):
    art = _skill_dir_artifact(tmp_path, capsys)
    other = tmp_path / "csv-other"
    shutil.copytree(art, other)
    (other / "SKILL.md").write_text((other / "SKILL.md").read_text() + "\nother\n")
    home = tmp_path / "h"
    root = home / ".claude" / "skills"
    for src in (art, other):
        rc, _ = _run(capsys, "apply", "--from", str(src), "--install-to", "claude-code",
                     "--home", str(home))
        assert rc == 0
    assert (root / "csv-total" / "SKILL.md").is_file()
    assert (root / "csv-other" / "SKILL.md").is_file()
    assert "other" not in (root / "csv-total" / "SKILL.md").read_text()


def test_skill_dir_from_to_is_unchanged(tmp_path, capsys):
    art = _skill_dir_artifact(tmp_path, capsys)
    dest = tmp_path / "to-dir"
    rc, plan = _run(capsys, "apply", "--from", str(art), "--to", str(dest))
    assert rc == 0
    assert plan["dest"] == str(dest)
    assert (dest / "SKILL.md").is_file()


@pytest.mark.parametrize("host", sorted(_HOSTS))
def test_library_from_install_to_host_has_no_spec_or_cases(tmp_path, capsys, host):
    art = _library_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    root = home.joinpath(*_HOSTS[host])

    rc, plan = _run(capsys, "apply", "--from", str(art), "--install-to", host,
                    "--home", str(home), "--dry-run")
    assert rc == 0
    assert plan["written"] == _LIB_FILES

    rc, plan = _run(capsys, "apply", "--from", str(art), "--install-to", host, "--home", str(home))
    assert rc == 0
    assert _files(root) == _LIB_FILES


def test_library_from_install_to_path_has_no_spec_or_cases(tmp_path, capsys):
    art = _library_artifact(tmp_path, capsys)
    dest = tmp_path / "manual-skills"
    rc, _ = _run(capsys, "apply", "--from", str(art), "--install-to", str(dest))
    assert rc == 0
    assert _files(dest) == _LIB_FILES


def test_library_from_to_still_copies_the_whole_directory(tmp_path, capsys):
    art = _library_artifact(tmp_path, capsys)
    dest = tmp_path / "to-dir"
    rc, plan = _run(capsys, "apply", "--from", str(art), "--to", str(dest))
    assert rc == 0
    assert "spec.json" in plan["written"] and "cases.jsonl" in plan["written"]


def test_library_without_spec_still_drops_cases(tmp_path, capsys):
    art = _library_artifact(tmp_path, capsys)
    (art / "spec.json").unlink()
    dest = tmp_path / "manual-skills"
    rc, _ = _run(capsys, "apply", "--from", str(art), "--install-to", str(dest))
    assert rc == 0
    assert _files(dest) == _LIB_FILES


def test_unrelated_top_level_spec_json_in_library_is_still_installed(tmp_path, capsys):
    art = _library_artifact(tmp_path, capsys)
    (art / "spec.json").write_text('{"hello": "world"}\n')
    dest = tmp_path / "manual-skills"
    rc, _ = _run(capsys, "apply", "--from", str(art), "--install-to", str(dest))
    assert rc == 0
    assert "spec.json" in _files(dest)
    assert "cases.jsonl" not in _files(dest)


def test_text_from_install_to_path_is_unchanged(tmp_path, capsys):
    _, work = _campaign_artifact(tmp_path, capsys, "tx", "--kind", "text")
    src = work / "prompt.txt"
    assert src.is_file()
    dest = tmp_path / "out" / "prompt.txt"
    rc, _ = _run(capsys, "apply", "--from", str(src), "--to", str(dest))
    assert rc == 0
    assert dest.read_text() == src.read_text()


def test_mcp_from_install_to_matches_cli(tmp_path, capsys):
    pytest.importorskip("mcp")
    from agentdescent.mcp import Tools

    sd = _skill_dir_artifact(tmp_path, capsys)
    lib = _library_artifact(tmp_path, capsys)
    home = tmp_path / "h"
    out = Tools().apply(None, source=str(sd), install_to="codex", home=str(home), dry_run=True)
    assert "error" not in out, out
    assert out["dest"].endswith(".codex/skills/csv-total")
    out = Tools().apply(None, source=str(lib), install_to="opencode", home=str(home))
    assert "error" not in out, out
    assert _files(home / ".config" / "opencode" / "skill") == _LIB_FILES
