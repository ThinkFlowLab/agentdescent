"""Installed SKILL.md Path A plan step names CLI-only campaign, not a tool (#1372)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _campaign_block(text: str) -> str:
    proc = text.split("## The procedure", 1)[1].split("## Without MCP", 1)[0]
    return proc.split("To keep improving across sessions", 1)[1].split(
        "4. **`start`**", 1
    )[0]


def test_plan_step_campaign_is_cli_only_not_a_tool():
    text = skill_text()
    block = _campaign_block(text)
    mcp, cli_alt = block.split("Without MCP:", 1)
    assert "CLI-only" in mcp
    assert "suggest the command to the user" in mcp
    assert "rather than looking for a tool" in mcp
    assert "agentdescent campaign" not in mcp
    assert "--sessions" not in mcp
    # Installing the result stays an MCP apply with dry_run=true.
    assert "MCP `apply` tool" in mcp
    assert "dry_run=true" in mcp
    assert "agentdescent campaign <spec> --sessions N" in cli_alt
    assert "--dry-run" in cli_alt
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent campaign <spec> --sessions N --dry-run" in cheat


def test_cli_campaign_help_still_names_sessions_and_dry_run(capsys):
    try:
        cli.main(["campaign", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--sessions" in text
    assert "--dry-run" in text
