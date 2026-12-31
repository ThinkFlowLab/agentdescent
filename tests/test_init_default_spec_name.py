"""Default starter spec names follow the normalized target path (#1451)."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from agentdescent import cli


@pytest.fixture
def skill(tmp_path, monkeypatch):
    target = tmp_path / "demo" / "csv-total"
    target.mkdir(parents=True)
    (target / "SKILL.md").write_text(
        "---\nname: csv-total\ndescription: Sum CSV values\n---\nSum the values.\n",
        encoding="utf-8")
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    monkeypatch.chdir(target)
    return target


def _init(path, *extra):
    return cli.main(["init", path, "--agent", "codex", "--model", "m",
                     "--base-url", "http://127.0.0.1:1/v1", "--json", *extra])


def _specs(cwd: Path):
    base = cwd / ".agentdescent"
    return sorted(p.name for p in base.iterdir()) if base.exists() else []


@pytest.mark.parametrize("path,name", [
    (".", "csv-total"),
    ("./", "csv-total"),
    ("..", "demo"),
    ("../", "demo"),
    ("{skill}", "csv-total"),
    ("{skill}/", "csv-total"),
    ("{skill}{sep}", "csv-total"),
    (".{sep}", "csv-total"),
    ("{sep}", "spec"),
    ("{sep}.", "spec"),
    ("{skill}{sep}..{sep}csv-total{sep}.", "csv-total"),
])
def test_init_default_name(skill, path, name):
    path = path.format(skill=str(skill), sep=os.sep)
    assert _init(path) == 0
    assert _specs(skill) == [f"{name}.evolve.json"]
    spec = json.loads((skill / ".agentdescent" / f"{name}.evolve.json").read_text(encoding="utf-8"))
    assert spec["target"] == os.path.abspath(path)


@pytest.mark.parametrize("out", ["custom.json", "./custom/../custom-spec.json"])
def test_init_explicit_out_is_unchanged(skill, capsys, out):
    (skill / "custom").mkdir()
    assert _init(".", "--out", out) == 0
    assert json.loads(capsys.readouterr().out)["spec"] == out
    assert (skill / out).is_file()
    assert not _specs(skill)


@pytest.mark.skipif(os.name != "posix", reason="POSIX symlinks")
def test_init_symlink_keeps_the_link_name(skill):
    (skill.parent / "alias").symlink_to(skill, target_is_directory=True)
    for path in ("../alias", "../alias/", "../alias/."):
        out, spec, _, _ = cli.write_starter_spec(path, agent="codex")
        assert out == os.path.join(".agentdescent", "alias.evolve.json")
        assert spec["target"] == os.path.abspath("../alias")


def test_init_file_target_keeps_its_filename(skill):
    (skill / "foo.md").write_text("Summarize this.", encoding="utf-8")
    assert cli.main(["init", "./foo.md", "--kind", "text"]) == 0
    assert _specs(skill) == ["foo.md.evolve.json"]
    for path in ("missing.md", "missing/../foo.md"):
        out, _, _, _ = cli.write_starter_spec(path, kind="text")
        assert out == os.path.join(".agentdescent", os.path.basename(path) + ".evolve.json")


def test_init_home_target_uses_expanded_directory_name(skill, monkeypatch):
    monkeypatch.setenv("HOME", str(skill))
    monkeypatch.setenv("USERPROFILE", str(skill))
    assert _init("~") == 0
    assert _specs(skill) == ["csv-total.evolve.json"]


@pytest.mark.parametrize("kind", ["text", "policy_slot"])
def test_empty_and_inline_targets(skill, kind):
    out, _, _, _ = cli.write_starter_spec("", kind=kind)
    assert out == os.path.join(".agentdescent", "spec.evolve.json")
    out, _, _, _ = cli.write_starter_spec("selection", kind=kind)
    assert out == os.path.join(".agentdescent", "selection.evolve.json")
