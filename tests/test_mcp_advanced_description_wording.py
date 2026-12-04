"""MCP advanced tool descriptions name tools, not CLI --json verbs (#1348)."""

from __future__ import annotations

import asyncio

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, build_server


def test_safety_description_does_not_name_cli_json():
    text = TOOL_DESCRIPTIONS["safety"]
    assert "verdict" in text and "archive" in text
    assert "Same data as" not in text
    assert "agentdescent safety" not in text
    assert "safety --json" not in text


def test_portfolio_description_does_not_name_cli_json():
    text = TOOL_DESCRIPTIONS["portfolio"]
    assert "reallocated" in text and "archive" in text
    assert "Same data as" not in text
    assert "agentdescent portfolio" not in text
    assert "portfolio --json" not in text


def test_audit_trace_description_does_not_name_cli_json_identity():
    text = TOOL_DESCRIPTIONS["audit_trace"]
    assert "run_id" in text and "verified" in text
    assert "Same data as" not in text
    assert "agentdescent audit" not in text
    # Contrast: the harness ring stays CLI-only.
    assert "audit --harness" in text
    assert "not available on this tool" in text


def test_release_verify_description_names_the_release_tool():
    text = TOOL_DESCRIPTIONS["release_verify"]
    assert "written by the `release` tool" in text
    assert "agentdescent release" not in text
    assert "release --json" not in text


def test_list_tools_serves_the_rewritten_advanced_descriptions():
    pytest.importorskip("mcp")
    server = build_server(None, advanced=True)

    async def go():
        tools = {t.name: t.description for t in await server.list_tools()}
        return tools

    listed = asyncio.run(go())
    for name in ("safety", "portfolio", "audit_trace", "release_verify"):
        assert listed[name] == TOOL_DESCRIPTIONS[name]
    assert "Same data as" not in listed["safety"]
    assert "Same data as" not in listed["portfolio"]
    assert "Same data as" not in listed["audit_trace"]
    assert "agentdescent release" not in listed["release_verify"]


def test_cli_help_still_names_json(capsys):
    for args, needle in (
        (["safety", "--help"], "--json"),
        (["portfolio", "--help"], "--json"),
        (["audit", "--help"], "--json"),
        (["release", "--help"], "--json"),
    ):
        try:
            cli.main(args)
        except SystemExit as exc:
            assert exc.code == 0
        text = capsys.readouterr().out
        assert needle in text, args
        if args[0] == "audit":
            assert "--harness" in text
