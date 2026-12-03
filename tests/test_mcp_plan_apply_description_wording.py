"""MCP plan / apply descriptions name Path A tools, not CLI (#1343)."""

from __future__ import annotations

import asyncio

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, build_server


def test_plan_description_names_probe_tool_not_cli_flag():
    text = TOOL_DESCRIPTIONS["plan"]
    assert "plan(spec, probe=true)" in text
    assert "start" in text and "max_calls" in text
    assert "the same preflight as `plan --probe`" not in text
    assert "the CLI `plan --probe`" not in text
    # Contrast of what not to emit may stay; it is the only leftover.
    assert text.count("plan --probe") == 1
    assert "not a CLI `plan --probe`" in text


def test_apply_description_names_from_field_not_cli_flag():
    text = TOOL_DESCRIPTIONS["apply"]
    assert "from" in text and "to" in text and "install_to" in text
    assert "same rules as apply with `from`" in text
    assert "apply --from" not in text
    assert "CLI `apply --from`" not in text
    # Contrast of what not to emit may stay.
    assert "not `agentdescent apply --to`" in text


def test_list_tools_serves_the_rewritten_descriptions():
    # The mcp extra is 3.10+ only; on 3.9 the package is not installed
    # and other MCP tests already skip with importorskip("mcp").
    pytest.importorskip("mcp")
    server = build_server(None, advanced=False)

    async def go():
        tools = {t.name: t.description for t in await server.list_tools()}
        return tools["plan"], tools["apply"]

    planned, apply = asyncio.run(go())
    assert planned == TOOL_DESCRIPTIONS["plan"]
    assert apply == TOOL_DESCRIPTIONS["apply"]
    assert "the same preflight as `plan --probe`" not in planned
    assert "the CLI `plan --probe`" not in planned
    assert "apply --from" not in apply


def test_cli_plan_and_apply_help_still_name_the_flags(capsys):
    try:
        cli.main(["plan", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    plan = capsys.readouterr().out
    assert "--probe" in plan

    try:
        cli.main(["apply", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    apply = capsys.readouterr().out
    assert "--from" in apply
