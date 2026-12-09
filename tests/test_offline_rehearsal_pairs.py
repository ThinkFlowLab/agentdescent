"""#1380: the offline rehearsal guide and its failure messages name the pair for each kind."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

from agentdescent import demo
from agentdescent.agents import AgentError, _head_and_tail, cli_agent
from agentdescent.evolvespec import EvolveSpec, SpecError, compose

ROOT = Path(__file__).resolve().parents[1]


def _ref(entry):
    return entry["ref"] if isinstance(entry, dict) else entry


def _guide_table_rows():
    text = (ROOT / "docs" / "testing-guide.md").read_text(encoding="utf-8")
    rows = []
    for line in text.splitlines():
        if line.startswith("| `skill_dir`") or line.startswith("| `text`") \
                or line.startswith("| `skill_library`"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            rows.append(cells)
    return rows


def test_testing_guide_lists_the_offline_pair_each_demo_kind_writes(tmp_path):
    rows = _guide_table_rows()
    documented = {}
    for kind_cell, agent_cell, reflect_cell in rows:
        kind = re.match(r"`(\w+)`", kind_cell).group(1)
        documented.setdefault(kind, set()).add(
            (agent_cell.strip("`"), reflect_cell.strip("`")))

    expected = {}
    for kind, spec in (
        ("skill_dir", demo.demo_spec(str(tmp_path))),
        ("text", demo.demo_text_spec(str(tmp_path))),
        ("skill_library", demo.demo_library_spec(str(tmp_path))),
    ):
        agent = spec["agent"]
        reflect = spec["reflect"]
        expected.setdefault(kind, set()).add((
            json.dumps(agent) if isinstance(agent, dict) and len(agent) > 1 else _ref(agent),
            json.dumps(reflect) if isinstance(reflect, dict) and len(reflect) > 1 else _ref(reflect),
        ))
    for kind, pairs in expected.items():
        assert pairs <= documented.get(kind, set()), (kind, pairs, documented.get(kind))
    assert "offline_evoskill_reflector" in " ".join(
        r for _, r in documented.get("skill_library", set()))


def test_text_refusal_for_a_workspace_agent_names_the_offline_text_agent():
    spec = EvolveSpec(
        kind="text", target="COLUMN: id",
        data={"inline": [{"prompt": "q", "gold": "a"}] * 6},
        agent={"ref": "agentdescent.demo:offline_agent"},
        reflect={"ref": "agentdescent.demo:offline_reflector", "call": False})
    with pytest.raises(SpecError) as exc:
        compose(spec)
    msg = str(exc.value)
    assert "kind='text' needs a plain Completion" in msg
    assert "agentdescent.demo:offline_text_agent" in msg


def test_head_and_tail_keeps_short_text_unchanged():
    assert _head_and_tail("boom", 400) == "boom"
    assert _head_and_tail("x" * 400, 400) == "x" * 400


def test_head_and_tail_keeps_both_ends_within_the_limit():
    text = "HEAD" + "m" * 1000 + "TAIL"
    out = _head_and_tail(text, 400)
    assert len(out) == 400
    assert out.startswith("HEAD")
    assert out.endswith("TAIL")


def test_cli_agent_failure_keeps_the_final_exception_line(tmp_path, monkeypatch):
    """The skill_dir offline agent on a skill_library layout: `data.csv` is missing,
    and the echoed one-line source pushes the exception past 400 chars (#1380)."""
    monkeypatch.chdir(tmp_path)  # no data.csv here, whatever the caller's cwd holds
    agent = cli_agent([sys.executable, "-c", demo._AGENT_SRC])
    with pytest.raises(AgentError) as exc:
        agent("sum the column")
    msg = str(exc.value)
    assert "Traceback (most recent call last)" in msg
    assert "FileNotFoundError: [Errno 2] No such file or directory: 'data.csv'" in msg
