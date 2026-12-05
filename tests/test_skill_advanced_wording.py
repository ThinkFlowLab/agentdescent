"""Installed SKILL.md names the env var, not CLI --advanced (#1354)."""

from agentdescent import cli
from agentdescent.integrations import skill_text
from agentdescent.mcp import ADVANCED_ENV


def test_skill_text_names_the_env_var_not_the_cli_flag():
    text = skill_text()
    assert ADVANCED_ENV in text
    assert "AGENTDESCENT_MCP_ADVANCED=1" in text
    assert "--advanced" not in text
    # The Without MCP recipes stay CLI-shaped, including demo --json.
    assert "agentdescent demo [--algorithm NAME] --json" in text


def test_cli_mcp_help_still_names_advanced_flag(capsys):
    try:
        cli.main(["mcp", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--advanced" in text
    assert "AGENTDESCENT_MCP_ADVANCED=1" in text
