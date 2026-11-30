"""MCP describe/algorithm_spec name/kind refusals name tools, not CLI (#1321)."""

from __future__ import annotations

import json

from agentdescent import cli
from agentdescent.algorithms import CARDS_VS_PORTS_NOTE, kind_mismatch_message, get
from agentdescent.mcp import (
    TOOL_DESCRIPTIONS,
    Tools,
    _mcp_algorithm_error_wording,
    _mcp_cards_note,
    _mcp_gate_wording,
)


def _assert_no_cli_list_or_run(text: str) -> None:
    assert "agentdescent algorithms list" not in text, text
    assert "agentdescent algorithms run" not in text, text
    assert "agentdescent init " not in text, text
    assert "agentdescent demo" not in text, text
    assert "--model" not in text, text
    assert "--base-url" not in text, text
    assert "--algorithm" not in text, text


def test_mcp_algorithm_error_wording_rewrites_list_and_run_phrases():
    unknown = (
        "describe_algorithm: unknown algorithm 'nope'; available: ['ace'] "
        "(see `agentdescent algorithms list`)"
    )
    rewritten = _mcp_algorithm_error_wording(unknown)
    assert rewritten.endswith("(call list_algorithms)")
    assert "agentdescent algorithms list" not in rewritten

    listed = (
        "for kind 'skill_dir': ['archive_selection', 'evoskill'] "
        "(agentdescent algorithms list --kind skill_dir)"
    )
    rewritten_list = _mcp_algorithm_error_wording(listed)
    assert rewritten_list.endswith("(call list_algorithms with kind=skill_dir)")
    assert "agentdescent algorithms list" not in rewritten_list

    omit = _mcp_algorithm_error_wording("omit --algorithm for the default loop")
    assert omit == "omit the algorithm for the default recipe"

    run = (
        "to run gepa on one file, target it as text: "
        "agentdescent algorithms run gepa /tmp/skill/SKILL.md --kind text "
        "--model <model> [--base-url <url>]; reuse the prompt-inlined cases "
        "`agentdescent demo --kind text --dir <dir>` writes"
    )
    rewritten_run = _mcp_algorithm_error_wording(run)
    assert (
        "call algorithm_spec with name=gepa, path=/tmp/skill/SKILL.md, "
        "kind=text, cases, and model and base_url (never guess those)"
    ) in rewritten_run
    assert "a `demo` call with kind=text" in rewritten_run
    _assert_no_cli_list_or_run(rewritten_run)

    init = (
        "to run gepa on one file, target it as text: "
        "agentdescent init /tmp/skill/SKILL.md --kind text ... "
        "--algorithm gepa --model <model> [--base-url <url>]"
    )
    rewritten_init = _mcp_algorithm_error_wording(init)
    assert (
        "call algorithm_spec with name=gepa, path=/tmp/skill/SKILL.md, "
        "kind=text, cases, and model and base_url (never guess those)"
    ) in rewritten_init
    assert rewritten_init.startswith("to run gepa on one file, target it as text: ")
    _assert_no_cli_list_or_run(rewritten_init)


def test_mcp_gate_wording_also_rewrites_algorithm_list_hints():
    text = (
        "algorithm: unknown algorithm 'nope'; available: ['gepa'] "
        "(see `agentdescent algorithms list`)"
    )
    assert _mcp_gate_wording(text).endswith("(call list_algorithms)")


def test_describe_algorithm_unknown_names_list_algorithms():
    err = Tools(None).describe_algorithm("nope")["error"]
    assert "unknown algorithm 'nope'" in err
    assert "call list_algorithms" in err
    assert "available:" in err and "gepa" in err
    _assert_no_cli_list_or_run(err)

    typo = Tools(None).describe_algorithm("gepaa")["error"]
    assert "did you mean 'gepa'?" in typo
    assert "call list_algorithms" in typo
    _assert_no_cli_list_or_run(typo)

    port = Tools(None).describe_algorithm("voyager")["error"]
    assert "examples/ research port" in port
    assert "docs/algo-voyager.md" in port
    assert "call list_algorithms" in port
    _assert_no_cli_list_or_run(port)


def test_algorithm_spec_unknown_names_list_algorithms(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("hello\n")
    t = Tools(None)
    early = t.algorithm_spec("nope", str(prompt))
    assert early.get("ok") is False
    assert "unknown algorithm 'nope'" in early["error"]
    assert "call list_algorithms" in early["error"]
    _assert_no_cli_list_or_run(early["error"])

    via_run = t.algorithm_spec(
        "nope", str(prompt), out=str(tmp_path / "n.json"))
    assert via_run.get("ok") is False
    assert "unknown algorithm 'nope'" in via_run["error"]
    assert "call list_algorithms" in via_run["error"]
    _assert_no_cli_list_or_run(via_run["error"])


def test_algorithm_spec_kind_mismatch_names_tools_not_cli(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTDESCENT_SURFACE_WRITE_DIRS", str(tmp_path))
    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# skill\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"id": "1", "prompt": "x"}\n')
    r = Tools(None).algorithm_spec(
        "gepa", str(skill), str(cases),
        rounds=1, workers=1,
        out=str(tmp_path / "gepa.spec.json"),
    )
    assert r.get("ok") is False, r
    err = r["error"]
    assert "applies to kind" in err and "skill_dir" in err
    assert "call list_algorithms with kind=skill_dir" in err
    assert "call algorithm_spec with name=gepa" in err
    assert "kind=text" in err
    assert "never guess those" in err
    assert "a `demo` call with kind=text" in err
    _assert_no_cli_list_or_run(err)
    # The shared CLI message is unchanged.
    cli_msg = kind_mismatch_message(
        get("gepa"), "skill_dir", target=str(skill), prefix="algorithm",
        via="run")
    assert "agentdescent algorithms list --kind skill_dir" in cli_msg
    assert "agentdescent algorithms run gepa" in cli_msg
    assert "`agentdescent demo --kind text --dir <dir>`" in cli_msg


def test_cli_algorithms_show_and_run_wording_unchanged(tmp_path, capsys):
    assert cli.main(["--json", "algorithms", "show", "nope"]) == 2
    payload = json.loads(capsys.readouterr().out)
    assert "(see `agentdescent algorithms list`)" in payload["error"]
    assert "call list_algorithms" not in payload["error"]

    skill = tmp_path / "skill"
    skill.mkdir()
    (skill / "SKILL.md").write_text("# skill\n")
    cases = tmp_path / "cases.jsonl"
    cases.write_text('{"id": "1", "prompt": "x"}\n')
    assert cli.main([
        "--json", "algorithms", "run", "gepa", str(skill), str(cases),
        "--out", str(tmp_path / "cli.spec.json"),
    ]) == 2
    run = json.loads(capsys.readouterr().out)
    assert "agentdescent algorithms list --kind skill_dir" in run["error"]
    assert "agentdescent algorithms run gepa" in run["error"]
    assert "call list_algorithms" not in run["error"]
    assert "call algorithm_spec" not in run["error"]


def test_list_algorithms_note_names_kind_field_not_cli_flag():
    note = Tools(None).list_algorithms()["note"]
    assert note == _mcp_cards_note(CARDS_VS_PORTS_NOTE)
    assert "Filter with `kind`" in note
    assert "--kind" not in note
    assert "Filter with --kind / kind=" in CARDS_VS_PORTS_NOTE


def test_tool_descriptions_name_list_algorithms_on_unknown():
    described = TOOL_DESCRIPTIONS["describe_algorithm"]
    assert "list_algorithms" in described
    assert "not `agentdescent algorithms list`" in described
    spec = TOOL_DESCRIPTIONS["algorithm_spec"]
    assert "list_algorithms" in spec
    assert "kind=text" in spec
    assert "not CLI" in spec
