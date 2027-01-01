"""OpenCode plugin rollout setup loads the singular skill/ that install opencode writes (#1431)."""

from __future__ import annotations

import os
import shutil
import subprocess

import pytest

from agentdescent import cli
from agentdescent.runners import PLUGIN_HOSTS

SKILL = "---\nname: agentdescent\ndescription: d\n---\n# AgentDescent\n"


def _setup(ws, plugin_rel):
    host = PLUGIN_HOSTS["opencode"].render(plugin_rel, os.path.basename(plugin_rel))
    for cmd in [host.setup] if host.setup and isinstance(host.setup[0], str) else host.setup:
        subprocess.run(cmd, cwd=ws, check=True, capture_output=True)


def _write(path, text=SKILL):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)


def _installed_opencode_bundle(tmp_path, monkeypatch):
    home = tmp_path / "H"
    home.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "ad-home"))
    bindir = tmp_path / "bin"
    bindir.mkdir()
    stub = bindir / "opencode"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(bindir) + os.pathsep + os.environ.get("PATH", ""))
    assert cli.main(["install", "opencode", "--home", str(home)]) == 0
    return home / ".config" / "opencode"


def test_installed_opencode_bundle_skill_lands_in_workspace_skills(tmp_path, monkeypatch, capsys):
    bundle = _installed_opencode_bundle(tmp_path, monkeypatch)
    assert (bundle / "skill" / "agentdescent" / "SKILL.md").is_file()
    assert not (bundle / "skills").exists()
    ws = tmp_path / "ws"
    shutil.copytree(bundle, ws / "plugin" / "opencode")
    _setup(str(ws), "plugin/opencode")
    assert (ws / ".opencode" / "skills" / "agentdescent" / "SKILL.md").is_file()
    assert (ws / ".opencode" / "skills" / "agentdescent" / "SKILL.md").read_text() == \
        (bundle / "skill" / "agentdescent" / "SKILL.md").read_text()


def test_plural_skills_bundle_is_unchanged(tmp_path):
    ws = tmp_path / "ws"
    _write(str(ws / "plugin" / "oc" / "skills" / "mine" / "SKILL.md"))
    _setup(str(ws), "plugin/oc")
    assert (ws / ".opencode" / "skills" / "mine" / "SKILL.md").is_file()
    assert sorted(os.listdir(ws / ".opencode" / "skills")) == ["mine"]


def test_both_layouts_are_merged(tmp_path):
    ws = tmp_path / "ws"
    _write(str(ws / "plugin" / "oc" / "skills" / "plural" / "SKILL.md"))
    _write(str(ws / "plugin" / "oc" / "skill" / "singular" / "SKILL.md"))
    _setup(str(ws), "plugin/oc")
    assert sorted(os.listdir(ws / ".opencode" / "skills")) == ["plural", "singular"]


def test_bundle_without_skills_creates_no_skills_dir(tmp_path):
    ws = tmp_path / "ws"
    _write(str(ws / "plugin" / "oc" / "opencode.jsonc"), "{}\n")
    _setup(str(ws), "plugin/oc")
    assert not (ws / ".opencode" / "skills").exists()
    assert (ws / ".config" / "opencode" / "opencode.jsonc").is_file()


@pytest.mark.parametrize("host", ["codex", "claude_code"])
def test_other_hosts_setup_does_not_mention_singular_skill(host):
    setup = PLUGIN_HOSTS[host].setup or []
    assert "skill/." not in " ".join(setup)
