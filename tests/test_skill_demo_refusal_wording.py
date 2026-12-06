"""Installed SKILL.md Path A demo-refusal names algorithm_spec, not CLI (#1366)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _zero_key(text: str) -> str:
    return text.split("## Zero-key try first", 1)[1].split("## The procedure", 1)[0]


def test_demo_refusal_names_algorithm_spec_not_cli_algorithms_run():
    text = skill_text()
    zero = _zero_key(text)
    # The With MCP demo bullet has its own Without MCP line; the leftover is
    # the refused-demo sentence after that cheatsheet bullet.
    look = zero.split("Then continue with The procedure", 1)[1]
    mcp, cli_alt = look.split("Without MCP:", 1)
    assert "`algorithm_spec`" in mcp
    assert "`model`" in mcp and "`base_url`" in mcp
    assert "agentdescent algorithms run" not in mcp
    assert "agentdescent algorithms run" in cli_alt
    assert "--model" in cli_alt and "--base-url" in cli_alt
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent demo [--algorithm NAME] --json" in cheat


def test_cli_algorithms_help_still_names_run(capsys):
    try:
        cli.main(["algorithms", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "run" in text
