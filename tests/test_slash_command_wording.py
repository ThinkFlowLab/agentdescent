"""Installed slash commands name Path A tools, not CLI algorithms list (#1358)."""

from agentdescent import cli
from agentdescent.integrations import ALGORITHMS_COMMAND, EVOLVE_COMMAND


def _mcp_path(text: str) -> str:
    return text.split("Without MCP:", 1)[0]


def _cli_path(text: str) -> str:
    return text.split("Without MCP:", 1)[1]


def test_algorithms_command_names_tools_not_cli_list_show():
    text = ALGORITHMS_COMMAND
    assert "same as algorithms list/show" not in text
    assert "the data is the same as `agentdescent algorithms list`" not in text
    mcp = _mcp_path(text)
    assert "`list_algorithms`" in mcp
    assert "`describe_algorithm`" in mcp
    assert "`algorithm_spec`" in mcp
    assert "probe=true" in mcp
    assert "agentdescent algorithms list" not in mcp
    assert "agentdescent algorithms show" not in mcp
    assert "--probe" not in mcp
    cli_alt = _cli_path(text)
    assert "agentdescent algorithms list" in cli_alt
    assert "agentdescent algorithms show" in cli_alt
    assert "agentdescent" in cli_alt and "algorithms run" in cli_alt
    assert "--probe" in cli_alt
    assert "--max-calls" in cli_alt
    # First-run fields stay on the MCP path and the CLI recipe.
    run_branch = text.split("**`run", 1)[1]
    assert "`model`" in run_branch and "`base_url`" in run_branch
    assert "--model" in run_branch and "--base-url" in run_branch
    assert "max_calls" in run_branch


def test_evolve_command_names_list_algorithms_not_cli_list():
    text = EVOLVE_COMMAND
    mcp = _mcp_path(text)
    assert "`list_algorithms`" in mcp
    assert "probe=true" in mcp
    assert "max_calls" in mcp
    assert "agentdescent algorithms list" not in mcp
    assert " `--algorithm`" not in mcp and "to `init`" not in mcp
    cli_alt = _cli_path(text)
    assert "--probe" in cli_alt
    assert "--max-calls" in cli_alt
    assert "--algorithm" in cli_alt and "`init`" in cli_alt


def test_cli_algorithms_help_still_names_list_show_run(capsys):
    try:
        cli.main(["algorithms", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "list" in text and "show" in text and "run" in text
