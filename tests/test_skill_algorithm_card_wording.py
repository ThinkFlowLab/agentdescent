"""Installed SKILL.md Path A algorithm-card procedure names tools, not CLI (#1356)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _procedure(text: str) -> str:
    return text.split("## The procedure", 1)[1].split("## Without MCP", 1)[0]


def test_algorithm_card_procedure_names_tools_not_cli_list_show_run():
    text = skill_text()
    proc = _procedure(text)
    assert "The same data is in `agentdescent algorithms list` / `show`" not in proc
    assert "the MCP form of `agentdescent algorithms run`" not in proc
    look_mcp, look_cli = proc.split("For a quick first look at a named method", 1)[1].split(
        "Without MCP:", 1
    )
    assert "`algorithm_spec`" in look_mcp
    assert "`model`" in look_mcp and "`base_url`" in look_mcp
    assert "agentdescent algorithms run" not in look_mcp
    assert "agentdescent algorithms run" in look_cli
    assert "--model" in look_cli and "--base-url" in look_cli
    # Zero-key refusal still offers the explicit CLI fallback.
    assert (
        "or `agentdescent algorithms run NAME <path> <cases.jsonl> "
        "--model <model> [--base-url <url>]`"
    ) in text
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent demo [--algorithm NAME] --json" in cheat


def test_cli_algorithms_help_still_names_list_show_run(capsys):
    try:
        cli.main(["algorithms", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "list" in text and "show" in text and "run" in text
