"""MCP demo/doctor tool descriptions name tools, not CLI (#1337)."""

from __future__ import annotations

import asyncio

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, build_server


def test_demo_tool_description_names_payload_fields_not_cli():
    text = TOOL_DESCRIPTIONS["demo"]
    assert "`ok`" in text and "`run_id`" in text
    assert "`initial_reward`" in text and "`final_reward`" in text
    assert "`learned`" in text and "`next`" in text
    assert "agentdescent demo" not in text
    assert "demo --json" not in text


def test_doctor_tool_description_names_home_not_cli():
    text = TOOL_DESCRIPTIONS["doctor"]
    assert "FIRST" in text
    assert "home" in text
    assert "agentdescent doctor" not in text
    assert "doctor --home" not in text
    assert "install --home" not in text


def test_list_tools_serves_the_rewritten_descriptions():
    # The mcp extra is 3.10+ only; on 3.9 the package is not installed
    # and other MCP tests already skip with importorskip("mcp").
    pytest.importorskip("mcp")
    server = build_server(None, advanced=False)

    async def go():
        tools = {t.name: t.description for t in await server.list_tools()}
        return tools["demo"], tools["doctor"]

    demo, doctor = asyncio.run(go())
    assert demo == TOOL_DESCRIPTIONS["demo"]
    assert doctor == TOOL_DESCRIPTIONS["doctor"]
    assert "agentdescent demo" not in demo
    assert "agentdescent doctor" not in doctor
    assert "demo --json" not in demo
    assert "doctor --home" not in doctor
    assert "install --home" not in doctor


def test_cli_demo_and_doctor_help_still_name_json_and_home(capsys):
    try:
        cli.main(["demo", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    demo_help = capsys.readouterr().out
    assert "--json" in demo_help
    assert "agentdescent demo" in demo_help

    try:
        cli.main(["doctor", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    doctor_help = capsys.readouterr().out
    assert "--home" in doctor_help
    assert "agentdescent doctor" in doctor_help
