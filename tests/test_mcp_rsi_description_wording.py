"""MCP rsi tool description names the archive field, not CLI --archive (#1350)."""

from __future__ import annotations

import asyncio

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, build_server


def test_rsi_description_names_archive_field_not_cli_flag():
    text = TOOL_DESCRIPTIONS["rsi"]
    assert "archive" in text
    assert "not a run store" in text
    assert "--archive" not in text
    assert "agentdescent rsi" not in text


def test_list_tools_serves_the_rewritten_rsi_description():
    pytest.importorskip("mcp")
    server = build_server(None, advanced=True)

    async def go():
        tools = {t.name: t.description for t in await server.list_tools()}
        return tools

    listed = asyncio.run(go())
    assert listed["rsi"] == TOOL_DESCRIPTIONS["rsi"]
    assert "--archive" not in listed["rsi"]
    assert "not a run store" in listed["rsi"]


def test_cli_rsi_help_still_names_archive_flag(capsys):
    try:
        cli.main(["rsi", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--archive" in text
    assert "--json" in text
