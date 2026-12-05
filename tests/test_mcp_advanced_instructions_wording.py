"""Path A MCP server instructions name the env var, not CLI --advanced (#1352)."""

from __future__ import annotations

import pytest

from agentdescent import cli
from agentdescent.mcp import ADVANCED_ENV, build_server


def test_path_a_instructions_name_env_var_not_cli_flag():
    pytest.importorskip("mcp")
    text = build_server(None, advanced=False).instructions
    assert ADVANCED_ENV in text
    assert "AGENTDESCENT_MCP_ADVANCED=1" in text
    assert "--advanced" not in text
    assert "are hidden" in text


def test_advanced_instructions_still_say_tools_are_registered():
    pytest.importorskip("mcp")
    text = build_server(None, advanced=True).instructions
    assert "are also" in text and "registered" in text
    assert "--advanced" not in text
    assert "are hidden" not in text


def test_cli_mcp_help_still_names_advanced_flag(capsys):
    try:
        cli.main(["mcp", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--advanced" in text
    assert "AGENTDESCENT_MCP_ADVANCED=1" in text
