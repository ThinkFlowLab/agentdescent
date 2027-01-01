"""#1396: `demo --kind skill_dir --algorithm evoskill` must report what it learned.

evoskill on skill_dir leaves the seeded ``references/rules.md`` (``COLUMN: id``)
alone and adds ``references/column-amount.md``, so the "what it learned" line
must name the new reference, not present the unchanged seed as learned.
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout

import pytest

from agentdescent import cli, demo

EXPECTED = ("references/column-amount.md (new) -> "
            "'COLUMN: amount | `id` is a row number, not a quantity. (+1 more)'")


def _run_demo(tmp_path, *extra):
    buf = io.StringIO()
    argv = ["--store", str(tmp_path / "runs"), "demo",
            "--dir", str(tmp_path / "work"), *extra]
    with redirect_stdout(buf):
        code = cli.main(argv)
    return code, buf.getvalue()


def _learned_line(out):
    lines = [ln for ln in out.splitlines() if ln.startswith("what it learned:")]
    assert lines, out
    return lines[0].split(":", 1)[1].strip()


def test_skill_dir_evoskill_text_names_the_induced_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, out = _run_demo(tmp_path, "--kind", "skill_dir", "--algorithm", "evoskill")
    assert code == 0, out
    assert "held-out reward: 0.000 -> 1.000" in out, out
    learned = _learned_line(out)
    assert learned == EXPECTED, learned
    assert "COLUMN: id'" not in learned, learned


def test_skill_dir_evoskill_json_names_the_induced_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, out = _run_demo(tmp_path, "--kind", "skill_dir", "--algorithm", "evoskill",
                          "--json")
    assert code == 0, out
    payload = json.loads(out)
    assert payload["learned"] == EXPECTED, payload["learned"]


def test_skill_dir_evoskill_mcp_demo_learned_matches_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    from agentdescent.mcp import Tools
    payload = Tools().demo(algorithm="evoskill", kind="skill_dir")
    assert payload.get("ok", True), payload
    assert payload["learned"] == EXPECTED, payload["learned"]


@pytest.mark.parametrize("extra,expected", [
    ([], "rules.md -> 'COLUMN: amount'"),
    (["--kind", "skill_dir"], "rules.md -> 'COLUMN: amount'"),
    (["--kind", "skill_dir", "--algorithm", "archive_selection"],
     "rules.md -> 'COLUMN: amount'"),
    (["--algorithm", "evoskill"],
     "column-amount/SKILL.md (new) -> 'COLUMN: amount | `id` is a row number, not a quantity. (+1 more)'; "
     "date-year/SKILL.md (new) -> 'FIELD: year | Date tasks ask for year, not month. (+1 more)'"),
    (["--kind", "skill_library"],
     "csv-total/rules.md -> 'COLUMN: amount'; date-parse/rules.md -> 'FIELD: year'"),
    (["--kind", "text"], "rules -> 'COLUMN: amount'"),
])
def test_other_demos_learned_lines_are_unchanged(tmp_path, monkeypatch, extra, expected):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    code, out = _run_demo(tmp_path, *extra)
    assert code == 0, out
    assert _learned_line(out) == expected, out
    code, out = _run_demo(tmp_path, *extra, "--json")
    assert code == 0, out
    assert json.loads(out)["learned"] == expected, out


def test_learned_summary_skill_dir_lists_changed_seed_with_induced_file():
    state = {
        "SKILL.md": "# skill\n",
        "references/rules.md": "COLUMN: amount\n",
        "references/column-amount.md": "- COLUMN: amount\n",
    }
    assert demo.learned_summary(state, kind="skill_dir") == (
        "references/column-amount.md (new) -> 'COLUMN: amount'; "
        "rules.md -> 'COLUMN: amount'")


def test_learned_summary_skill_dir_without_induced_file_keeps_seed():
    assert demo.learned_summary({"references/rules.md": "COLUMN: id\n"},
                                kind="skill_dir") == "rules.md -> 'COLUMN: id'"
    assert demo.learned_summary({}, kind="skill_dir") == "rules.md -> ''"
