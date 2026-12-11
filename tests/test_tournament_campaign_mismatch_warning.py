"""#1403: tournament / campaign warn when an arm's algorithm mismatches the demo reflector."""

from __future__ import annotations

import json

from agentdescent import cli, demo

EVOSKILL = "agentdescent.demo:offline_evoskill_reflector"
LIBRARY = "agentdescent.demo:offline_library_reflector"
SKILL_DIR = "agentdescent.demo:offline_reflector"


def _evoskill_library_spec(tmp_path) -> str:
    root = tmp_path / "lib-evoskill"
    demo.build(str(root), kind="skill_library", algorithm="evoskill")
    return str(root / "spec.json")


def _plain_skill_dir_spec(tmp_path) -> str:
    root = tmp_path / "sd"
    demo.build(str(root))
    return str(root / "spec.json")


def _warnings(capsys):
    out, err = capsys.readouterr()
    return out, [line for line in err.splitlines() if line.startswith("warning:")]


def test_tournament_warns_for_the_mismatched_arm_only(tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    assert cli.main(["lab", "tournament", path, "--algorithm", "archive_selection",
                     "--algorithm", "evoskill"]) == 0
    out, warnings = _warnings(capsys)
    [line] = warnings
    assert line.startswith("warning: arm archive_selection: ")
    assert EVOSKILL in line and LIBRARY in line
    assert "winner: evoskill" in out


def test_tournament_dry_run_and_json_warn_on_stderr(tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    cli.main(["lab", "tournament", path, "--algorithm", "archive_selection",
              "--algorithm", "default", "--dry-run", "--json"])
    out, warnings = _warnings(capsys)
    json.loads(out)
    # `default` is the spec's own recipe (evoskill here), so only the
    # archive_selection arm mismatches.
    assert len(warnings) == 1
    assert warnings[0].startswith("warning: arm archive_selection: ")
    cli.main(["lab", "tournament", path, "--algorithm", "archive_selection",
              "--algorithm", "evoskill", "--json"])
    out, warnings = _warnings(capsys)
    payload = json.loads(out)
    assert "warnings" not in payload
    assert len(warnings) == 1 and "arm archive_selection" in warnings[0]


def test_tournament_default_arm_on_evoskill_spec_is_silent_for_matching_arms(
        tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    cli.main(["lab", "tournament", path, "--algorithm", "evoskill",
              "--algorithm", "default"])
    _, warnings = _warnings(capsys)
    assert warnings == []


def test_tournament_warns_for_the_1389_direction(tmp_path, capsys):
    path = _plain_skill_dir_spec(tmp_path)
    cli.main(["lab", "tournament", path, "--algorithm", "evoskill",
              "--algorithm", "archive_selection"])
    _, warnings = _warnings(capsys)
    [line] = warnings
    assert line.startswith("warning: arm evoskill: ")
    assert SKILL_DIR in line and "<EDITS>" in line


def test_campaign_warns_when_algorithm_mismatches(tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    assert cli.main(["lab", "campaign", path, "--algorithm",
                     "archive_selection"]) == 0
    _, warnings = _warnings(capsys)
    [line] = warnings
    assert line.startswith(f"warning: reflect {EVOSKILL} ")
    assert "algorithm archive_selection" in line


def test_campaign_dry_run_json_warns_and_matching_campaign_is_silent(
        tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    assert cli.main(["lab", "campaign", path, "--algorithm", "archive_selection",
                     "--dry-run", "--json"]) == 0
    out, warnings = _warnings(capsys)
    json.loads(out)
    assert len(warnings) == 1
    assert cli.main(["lab", "campaign", path]) == 0
    _, warnings = _warnings(capsys)
    assert warnings == []


def test_unknown_algorithm_prints_no_warning(tmp_path, capsys):
    path = _evoskill_library_spec(tmp_path)
    assert cli.main(["lab", "tournament", path, "--algorithm", "nope"]) != 0
    _, warnings = _warnings(capsys)
    assert warnings == []
