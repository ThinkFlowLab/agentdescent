"""``install dsh`` points the hooks row at the ``hooks.json`` it wrote, as an
absolute path.

The ``@deepseek-ai/dsh-hooks-claude-code`` bridge opens ``configPath`` with a
plain ``readFileSync``, which does not expand ``~``, so a literal
``~/.dsh/...`` registered no hooks -- and with ``--home`` / ``DSH_HOME`` it
named a different dsh root than the one the file went to (#1388)."""

from __future__ import annotations

import json
import os

import yaml

from agentdescent.integrations import (DSH_BLOCK_END, DSH_BLOCK_START,
                                       dsh_patch_block, install, uninstall)


def _config_path(patch_text: str) -> str:
    lines = [l for l in patch_text.splitlines() if l.strip().startswith("configPath:")]
    assert len(lines) == 1, patch_text
    return json.loads(lines[0].split("configPath:", 1)[1].strip())


def _parsed_config_path(patch_text: str) -> str:
    start = patch_text.index(DSH_BLOCK_START) + len(DSH_BLOCK_START)
    end = patch_text.index(DSH_BLOCK_END)
    doc = yaml.safe_load(patch_text[start:end].replace("!!js ", ""))
    rows = doc[0]["insert"]
    return next(r for r in rows if r["id"] == "hooks-agentdescent")["config"]["configPath"]


def test_install_dsh_with_home_writes_the_absolute_hooks_path(tmp_path, monkeypatch):
    monkeypatch.setenv("DSH_HOME", str(tmp_path / "elsewhere"))
    home = tmp_path / "iso"
    home.mkdir()
    install("dsh", home=str(home))
    root = home / ".dsh"
    hooks = root / "skills" / "agentdescent" / "hooks.json"
    assert hooks.is_file()
    text = (root / "cordis.patch.yml").read_text(encoding="utf-8")
    assert "~" not in text.split("configPath:", 1)[1].splitlines()[0]
    assert _config_path(text) == str(hooks)
    assert _parsed_config_path(text) == str(hooks)
    assert os.path.isabs(_config_path(text))


def test_install_dsh_follows_dsh_home_for_the_hooks_path(tmp_path, monkeypatch):
    dsh_home = tmp_path / "dshhome"
    monkeypatch.setenv("DSH_HOME", str(dsh_home))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    install("dsh")
    hooks = dsh_home / "skills" / "agentdescent" / "hooks.json"
    assert hooks.is_file()
    text = (dsh_home / "cordis.patch.yml").read_text(encoding="utf-8")
    assert _config_path(text) == str(hooks)


def test_a_relative_dsh_home_is_written_absolute(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DSH_HOME", "rel-dsh")
    install("dsh")
    text = (tmp_path / "rel-dsh" / "cordis.patch.yml").read_text(encoding="utf-8")
    assert _config_path(text) == str(tmp_path / "rel-dsh" / "skills" / "agentdescent" / "hooks.json")


def test_reinstall_repairs_a_block_with_the_old_tilde_configpath(tmp_path):
    home = str(tmp_path)
    install("dsh", home=home)
    patch = tmp_path / ".dsh" / "cordis.patch.yml"
    good = patch.read_text(encoding="utf-8")
    old_line = [l for l in good.splitlines() if l.strip().startswith("configPath:")][0]
    patch.write_text(good.replace(old_line, "        configPath: ~/.dsh/skills/agentdescent/hooks.json"),
                     encoding="utf-8")
    lines = install("dsh", home=home)
    assert any("rewrote" in l and "out of date" in l for l in lines), lines
    assert patch.read_text(encoding="utf-8") == good


def test_uninstall_removes_a_legacy_block_whose_configpath_is_absolute(tmp_path):
    home = str(tmp_path)
    patch = tmp_path / ".dsh" / "cordis.patch.yml"
    patch.parent.mkdir(parents=True)
    mine = "- insert:\n    - id: mine\n"
    later = "- insert:\n    - id: later\n      name: '@acme/later'\n"
    hooks = str(tmp_path / ".dsh" / "skills" / "agentdescent" / "hooks.json")
    # A block from before the end marker existed, written by this version's
    # generator with an absolute configPath, followed by the user's own rows.
    patch.write_text(mine + DSH_BLOCK_START + "\n" + dsh_patch_block(hooks_path=hooks) + later,
                     encoding="utf-8")
    uninstall("dsh", home=home)
    assert patch.read_text(encoding="utf-8") == mine + later


def test_uninstall_still_removes_a_legacy_block_with_the_old_tilde_configpath(tmp_path):
    home = str(tmp_path)
    patch = tmp_path / ".dsh" / "cordis.patch.yml"
    patch.parent.mkdir(parents=True)
    mine = "- insert:\n    - id: mine\n"
    legacy = dsh_patch_block().replace(
        [l for l in dsh_patch_block().splitlines() if l.strip().startswith("configPath:")][0],
        "        configPath: ~/.dsh/skills/agentdescent/hooks.json")
    patch.write_text(mine + DSH_BLOCK_START + "\n" + legacy, encoding="utf-8")
    uninstall("dsh", home=home)
    assert patch.read_text(encoding="utf-8") == mine
