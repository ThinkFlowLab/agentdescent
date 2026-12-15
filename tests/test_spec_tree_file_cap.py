"""A spec loads a tree file up to its trust region, so the shipped plugin/skill plan (#1413)."""

from __future__ import annotations

import os
import sys

import pytest

from agentdescent.evolvespec import EvolveSpec, SpecError, compose
from agentdescent.filetree import DEFAULT_MAX_FILE_BYTES, TreeSpec, load_tree
from agentdescent.filetree import TreeError

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SHIPPED_SKILL = os.path.join(REPO, "integrations", "claude-code", "skills", "agentdescent")


def _rows(tmp_path):
    path = tmp_path / "cases.jsonl"
    path.write_text("".join('{"prompt": "%s", "gold": "%s"}\n' % (c, c) for c in "abcdef"))
    return str(path)


def _spec(tmp_path, target, kind, **extra):
    d = dict(kind=kind, target=str(target),
             data={"path": _rows(tmp_path), "prompt": "prompt", "gold": "gold"},
             score="exact",
             agent={"ref": "cli_agent", "command": [sys.executable, "-c", "print()"]},
             evolve={"rounds": 1, "n_workers": 1, "seed": 0})
    if kind == "plugin":
        d["host"] = extra.pop("host")
    d.update(extra)
    return EvolveSpec.from_dict(d)


def _skill(tmp_path, name, size):
    root = tmp_path / name
    root.mkdir()
    head = "---\nname: %s\ndescription: d\n---\n" % name
    (root / "SKILL.md").write_text(head + "x" * (size - len(head.encode())))
    return root


@pytest.mark.parametrize("rel", [
    "integrations/claude-code/skills/agentdescent/SKILL.md",
    "integrations/dsh-agentdescent/lib/index.js",
])
def test_shipped_plugin_files_fit_the_default_trust_region(rel):
    # Fails when a shipped plugin file outgrows the spec's effective per-file
    # cap (the default trust region, 32,000), before a user hits the refusal.
    from agentdescent.aggregator import AggregatorConfig
    assert os.path.getsize(os.path.join(REPO, rel)) <= AggregatorConfig().trust_region_chars


def test_shipped_claude_code_plugin_composes(tmp_path):
    comp = compose(_spec(tmp_path, os.path.join(REPO, "integrations", "claude-code"),
                         "plugin", host="claude_code"))
    assert "skills/agentdescent/SKILL.md" in comp.tree


def test_shipped_dsh_plugin_composes(tmp_path):
    comp = compose(_spec(tmp_path, os.path.join(REPO, "integrations", "dsh-agentdescent"),
                         "plugin", host="dsh"))
    assert "lib/index.js" in comp.tree


def test_shipped_skill_dir_composes(tmp_path):
    comp = compose(_spec(tmp_path, SHIPPED_SKILL, "skill_dir"))
    assert "SKILL.md" in comp.tree
    assert comp.kwargs["strategy"].max_file_bytes >= os.path.getsize(
        os.path.join(SHIPPED_SKILL, "SKILL.md"))


def test_file_between_default_and_trust_region_composes(tmp_path):
    root = _skill(tmp_path, "mid", 30_000)
    comp = compose(_spec(tmp_path, root, "skill_dir"))
    assert len(comp.tree["SKILL.md"].encode()) == 30_000


def test_file_over_trust_region_refusal_names_the_spec_field(tmp_path):
    root = _skill(tmp_path, "big", 33_000)
    with pytest.raises(SpecError) as ei:
        compose(_spec(tmp_path, root, "skill_dir"))
    msg = str(ei.value)
    assert "33,000 bytes > max_file_bytes=32,000" in msg
    assert "`agg_config.trust_region_chars`" in msg


def test_raising_trust_region_in_spec_admits_the_file(tmp_path):
    root = _skill(tmp_path, "big", 33_000)
    comp = compose(_spec(tmp_path, root, "skill_dir",
                         agg_config={"trust_region_chars": 40_000}))
    assert "SKILL.md" in comp.tree


def test_library_loader_default_is_unchanged(tmp_path):
    root = _skill(tmp_path, "mid", 30_000)
    with pytest.raises(TreeError, match="max_file_bytes=28,000"):
        load_tree(str(root))
    assert TreeSpec().max_file_bytes == DEFAULT_MAX_FILE_BYTES == 28_000
