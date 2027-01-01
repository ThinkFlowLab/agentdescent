"""#1389: plan / evolve preflight warns when evoskill meets a demo <EDITS> offline reflector."""

from __future__ import annotations

import json
from pathlib import Path

from agentdescent import cli, demo
from agentdescent.evolvespec import load_spec
from agentdescent.mcp import Tools

ROOT = Path(__file__).resolve().parents[1]
LIBRARY = "agentdescent.demo:offline_library_reflector"
SKILL_DIR = "agentdescent.demo:offline_reflector"
EVOSKILL = "agentdescent.demo:offline_evoskill_reflector"


def _library_spec(tmp_path, name="lib") -> str:
    root = tmp_path / name
    demo.build(str(root), kind="skill_library")
    return str(root / "spec.json")


def _skill_dir_spec(tmp_path) -> str:
    root = tmp_path / "sd"
    demo.build(str(root))
    return str(root / "spec.json")


def _warnings(capsys):
    out, err = capsys.readouterr()
    return out, [line for line in err.splitlines() if line.startswith("warning:")]


def test_plan_algorithm_evoskill_on_library_demo_warns(tmp_path, capsys):
    path = _library_spec(tmp_path)
    assert cli.main(["plan", path, "--algorithm", "evoskill"]) == 0
    _, warnings = _warnings(capsys)
    [line] = [w for w in warnings if "<EDITS>" in w]
    assert LIBRARY in line
    assert EVOSKILL in line
    assert '"batch_size": 1' in line


def test_plan_json_carries_the_same_warning(tmp_path, capsys):
    path = _library_spec(tmp_path)
    assert cli.main(["plan", path, "--algorithm", "evoskill", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert [w for w in payload["warnings"] if "<EDITS>" in w and EVOSKILL in w]


def test_mcp_plan_returns_the_same_warning(tmp_path):
    path = _library_spec(tmp_path)
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    spec["algorithm"] = "evoskill"
    mcp_warnings = Tools().plan(spec).get("warnings") or []
    [line] = [w for w in mcp_warnings if "<EDITS>" in w]
    assert LIBRARY in line and EVOSKILL in line and '"batch_size": 1' in line


def test_skill_dir_edits_reflector_with_evoskill_warns(tmp_path, capsys):
    path = _skill_dir_spec(tmp_path)
    assert cli.main(["plan", path, "--algorithm", "evoskill"]) == 0
    _, warnings = _warnings(capsys)
    assert [w for w in warnings if SKILL_DIR in w and EVOSKILL in w]


def test_correct_evoskill_offline_reflector_has_no_warning(tmp_path, capsys):
    root = tmp_path / "evo"
    demo.build(str(root), algorithm="evoskill")
    path = str(root / "spec.json")
    assert cli.main(["plan", path]) == 0
    out, err = capsys.readouterr()
    assert "<EDITS>" not in out + err
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    assert not [w for w in Tools().plan(spec).get("warnings") or [] if "<EDITS>" in w]


def test_library_reflector_without_evoskill_has_no_warning(tmp_path):
    path = _library_spec(tmp_path)
    payload = cli.plan_payload(load_spec(path))
    assert not [w for w in payload["warnings"] if "<EDITS>" in w]


def test_real_model_reflector_with_evoskill_has_no_warning(tmp_path):
    path = _library_spec(tmp_path)
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    spec["reflect"] = {"ref": "openai_compatible", "model": "some-model"}
    spec["algorithm"] = "evoskill"
    file = tmp_path / "model-spec.json"
    file.write_text(json.dumps(spec), encoding="utf-8")
    payload = cli.plan_payload(load_spec(str(file)))
    assert not [w for w in payload["warnings"] if "<EDITS>" in w]


def test_evolve_preflight_warns(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    path = _library_spec(tmp_path)
    cli.main(["evolve", path, "--algorithm", "evoskill"])
    _, warnings = _warnings(capsys)
    assert [w for w in warnings if LIBRARY in w and EVOSKILL in w]


def test_testing_guide_says_evolve_algorithm_evoskill_does_not_swap_reflector():
    text = (ROOT / "docs" / "testing-guide.md").read_text(encoding="utf-8")
    table_end = text.index("| `skill_library` (`demo --algorithm evoskill`)")
    after = text[table_end:text.index("### What `doctor` reports")]
    assert "`evolve spec.json --algorithm evoskill`" in after
    assert "does not swap the reflector" in after


# --- reverse of #1389: the demo evoskill offline reflector under a non-evoskill engine


def _evoskill_demo_spec(tmp_path, kind=None, name="evo") -> str:
    root = tmp_path / name
    kwargs = {"algorithm": "evoskill"}
    if kind:
        kwargs["kind"] = kind
    demo.build(str(root), **kwargs)
    return str(root / "spec.json")


def _without_algorithm(path: str) -> str:
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    spec.pop("algorithm", None)
    out = Path(path).with_name("noalgo.json")
    out.write_text(json.dumps(spec), encoding="utf-8")
    return str(out)


REVERSE = "Proposer/Generator protocol, but"


def test_evoskill_demo_spec_under_archive_selection_warns(tmp_path, capsys):
    path = _evoskill_demo_spec(tmp_path)
    assert cli.main(["plan", path, "--algorithm", "archive_selection"]) == 0
    _, warnings = _warnings(capsys)
    [line] = [w for w in warnings if REVERSE in w]
    assert EVOSKILL in line
    assert "algorithm archive_selection" in line
    assert LIBRARY in line


def test_evoskill_demo_spec_under_default_engine_warns(tmp_path, capsys):
    path = _without_algorithm(_evoskill_demo_spec(tmp_path))
    assert cli.main(["plan", path]) == 0
    _, warnings = _warnings(capsys)
    [line] = [w for w in warnings if REVERSE in w]
    assert "the default engine" in line
    assert LIBRARY in line


def test_skill_dir_evoskill_demo_spec_names_skill_dir_edits_reflector(tmp_path, capsys):
    path = _evoskill_demo_spec(tmp_path, kind="skill_dir", name="sdevo")
    assert cli.main(["plan", path, "--algorithm", "archive_selection"]) == 0
    _, warnings = _warnings(capsys)
    [line] = [w for w in warnings if REVERSE in w]
    assert SKILL_DIR in line
    assert LIBRARY not in line


def test_reverse_warning_in_plan_json_and_mcp(tmp_path, capsys):
    path = _evoskill_demo_spec(tmp_path)
    assert cli.main(["plan", path, "--algorithm", "archive_selection", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert [w for w in payload["warnings"] if REVERSE in w]
    spec = json.loads(Path(path).read_text(encoding="utf-8"))
    spec["algorithm"] = {"name": "archive_selection"}
    assert [w for w in Tools().plan(spec).get("warnings") or [] if REVERSE in w]


def test_reverse_warning_on_evolve_preflight(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_HOME", str(tmp_path / "home"))
    path = _evoskill_demo_spec(tmp_path)
    cli.main(["evolve", path, "--algorithm", "archive_selection"])
    _, warnings = _warnings(capsys)
    assert [w for w in warnings if REVERSE in w and EVOSKILL in w]


def test_evoskill_demo_spec_run_as_evoskill_has_no_reverse_warning(tmp_path, capsys):
    path = _evoskill_demo_spec(tmp_path)
    assert cli.main(["plan", path]) == 0
    out, err = capsys.readouterr()
    assert REVERSE not in out + err


def test_text_kind_with_evoskill_reflector_has_no_reverse_warning(tmp_path):
    root = tmp_path / "tx"
    root.mkdir()
    demo.build(str(root), kind="text")
    spec = json.loads((root / "spec.json").read_text(encoding="utf-8"))
    spec["reflect"] = {"ref": EVOSKILL, "call": False}
    file = tmp_path / "tx-evoref.json"
    file.write_text(json.dumps(spec), encoding="utf-8")
    payload = cli.plan_payload(load_spec(str(file)))
    assert not [w for w in payload["warnings"] if REVERSE in w]


def test_testing_guide_mentions_reverse_pairing():
    text = (ROOT / "docs" / "testing-guide.md").read_text(encoding="utf-8")
    table_end = text.index("| `skill_library` (`demo --algorithm evoskill`)")
    after = text[table_end:text.index("### What `doctor` reports")]
    assert "The reverse also holds" in after
    assert "`evolve spec.json --algorithm archive_selection`" in after
