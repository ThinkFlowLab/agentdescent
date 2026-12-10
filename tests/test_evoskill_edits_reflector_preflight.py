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
