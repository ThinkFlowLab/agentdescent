"""Installed SKILL.md Path A algorithm-card procedure names CLI-only tournament, not a tool (#1370)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _tournament_block(text: str) -> str:
    proc = text.split("## The procedure", 1)[1].split("## Without MCP", 1)[0]
    return proc.split("To compare methods on the user's", 1)[1].split(
        "Offer one only when the user asks", 1
    )[0]


def test_algorithm_card_tournament_is_cli_only_not_a_tool():
    text = skill_text()
    block = _tournament_block(text)
    mcp, cli_alt = block.split("Without MCP:", 1)
    assert "CLI-only" in mcp
    assert "suggest the command to the user" in mcp
    assert "rather than looking for a tool" in mcp
    assert "agentdescent tournament" not in mcp
    assert "--algorithm" not in mcp
    assert "--dry-run" not in mcp
    assert "agentdescent tournament" in cli_alt
    assert "--algorithm" in cli_alt
    assert "--dry-run" in cli_alt
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent tournament <spec> --algorithm default --algorithm NAME --dry-run" in cheat


def test_cli_tournament_help_still_names_algorithm_and_dry_run(capsys):
    try:
        cli.main(["tournament", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--algorithm" in text
    assert "--dry-run" in text
