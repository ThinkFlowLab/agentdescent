"""MCP plan/start/algorithm_spec/demo kind refusals name fields, not CLI (#1323)."""

from __future__ import annotations

from pathlib import Path

from agentdescent import cli
from agentdescent.evolvespec import SpecError, resolve_kind, text_target_dir_message
from agentdescent.mcp import Tools, _mcp_demo_error, _mcp_gate_wording


def _text_dir(tmp_path: Path) -> Path:
    target = tmp_path / "skill"
    target.mkdir()
    (target / "SKILL.md").write_text("---\nname: demo\n---\n# Demo\n", encoding="utf-8")
    return target


def _text_spec(target: Path) -> dict:
    return {
        "target": str(target),
        "kind": "text",
        "agent": "openai_compatible",
        "data": {"inline": [{"prompt": "p", "gold": "g"}]},
    }


def test_shared_helpers_still_speak_cli(tmp_path):
    target = _text_dir(tmp_path)
    msg = text_target_dir_message(str(target))
    assert msg is not None
    assert "use --kind skill_dir / skill_library / agent_dir" in msg
    assert "pass `kind` as skill_dir" not in msg

    try:
        resolve_kind("nope", where="--kind")
    except SpecError as e:
        kind_msg = str(e)
    else:
        raise AssertionError("expected an invalid-kind refusal")
    assert kind_msg.startswith("--kind must be one of")
    assert not kind_msg.startswith("kind must be one of")


def test_mcp_gate_wording_rewrites_kind_flag_phrases():
    directory = (
        "target '/tmp/skill' is a directory; kind=text evolves the text of "
        "one file, not a directory. Point the target at a file inside it "
        "(for example '/tmp/skill/SKILL.md') or use --kind skill_dir / "
        "skill_library / agent_dir for the directory"
    )
    rewritten = _mcp_gate_wording(directory)
    assert "pass `kind` as skill_dir, skill_library, or agent_dir" in rewritten
    assert "--kind" not in rewritten

    invalid = _mcp_gate_wording(
        "--kind must be one of ['text', 'skill_dir'], got 'nope'"
    )
    assert invalid.startswith("kind must be one of")
    assert "--kind" not in invalid


def test_mcp_demo_error_rewrites_kind_and_name_phrases():
    unknown = _mcp_demo_error(
        "demo --algorithm: unknown algorithm 'nope'; available: ['gepa'] "
        "(see `agentdescent algorithms list`)"
    )
    assert unknown.startswith("demo: unknown algorithm 'nope'")
    assert "call list_algorithms" in unknown
    assert "agentdescent algorithms list" not in unknown
    assert "--algorithm" not in unknown

    mismatch = _mcp_demo_error(
        "demo --kind skill_dir does not run the text-only card 'gepa'; "
        "omit --kind (the demo picks the text fixture) or pass --kind text "
        "(offline kinds: ['skill_dir', 'text', 'skill_library'])"
    )
    assert "demo with kind=skill_dir does not run" in mismatch
    assert "omit `kind` (the demo picks the text fixture) or pass kind=text" in mismatch
    assert "--kind" not in mismatch


def test_mcp_plan_start_algorithm_spec_text_dir_names_kind_field(tmp_path):
    target = _text_dir(tmp_path)
    tools = Tools(str(tmp_path / "runs"))
    planned = tools.plan(_text_spec(target))
    started = tools.start(_text_spec(target))
    aspec = tools.algorithm_spec(
        "gepa", str(target), kind="text", model="m", base_url="http://x",
    )
    for out, label in ((planned, "plan"), (started, "start"), (aspec, "algorithm_spec")):
        err = out.get("error") or ""
        assert out.get("ok") is False, (label, out)
        assert "pass `kind` as skill_dir, skill_library, or agent_dir" in err, (
            label, err)
        assert "--kind" not in err, (label, err)
        assert "agentdescent" not in err, (label, err)


def test_mcp_algorithm_spec_invalid_kind_names_field_not_flag(tmp_path):
    path = tmp_path / "prompt.txt"
    path.write_text("hello", encoding="utf-8")
    err = Tools(str(tmp_path / "runs")).algorithm_spec(
        "gepa", str(path), kind="nope", model="m", base_url="http://x",
    ).get("error") or ""
    assert "kind must be one of" in err
    assert "--kind" not in err


def test_mcp_demo_kind_and_name_refusals_name_tools(tmp_path):
    tools = Tools(str(tmp_path / "runs"))
    invalid = tools.demo(kind="nope")
    mismatch = tools.demo(algorithm="gepa", kind="skill_dir")
    unknown = tools.demo(algorithm="nope")
    for out, label in (
        (invalid, "invalid-kind"),
        (mismatch, "kind-mismatch"),
        (unknown, "unknown-name"),
    ):
        err = out.get("error") or ""
        assert out.get("ok") is False, (label, out)
        assert "--kind" not in err, (label, err)
        assert "--algorithm" not in err, (label, err)
        assert "agentdescent" not in err, (label, err)
    assert "kind must be one of" in (invalid.get("error") or "")
    assert "demo with kind=skill_dir" in (mismatch.get("error") or "")
    assert "pass kind=text" in (mismatch.get("error") or "")
    assert "call list_algorithms" in (unknown.get("error") or "")


def test_cli_kind_refusals_still_speak_flags(tmp_path, capsys):
    target = _text_dir(tmp_path)
    msg = text_target_dir_message(str(target))
    assert msg is not None
    assert "use --kind skill_dir / skill_library / agent_dir" in msg

    assert cli.main(["demo", "--algorithm", "nope"]) == 2
    err = capsys.readouterr().err
    assert "demo --algorithm: unknown algorithm 'nope'" in err
    assert "see `agentdescent algorithms list`" in err
    assert "call list_algorithms" not in err

    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"id": "1", "prompt": "x"}\n', encoding="utf-8")
    # argparse rejects unknown --kind choices before this helper; the
    # shared payload (also used by MCP) is what still says `--kind must be`.
    payload = cli.algorithms_run_payload(
        "gepa", str(target), kind="nope", cases=str(cases),
        model="m", base_url="http://x",
        out=str(tmp_path / "cli.spec.json"),
    )
    assert payload.get("ok") is False
    assert "--kind must be" in payload["error"]
    assert "kind must be one of" not in payload["error"].replace("--kind must be", "")
