"""MCP describe_algorithm / algorithm_spec descriptions name tools, not CLI (#1341)."""

from __future__ import annotations

import asyncio

import pytest

from agentdescent import cli
from agentdescent.mcp import TOOL_DESCRIPTIONS, build_server


def test_describe_algorithm_description_names_tools_not_cli_show():
    text = TOOL_DESCRIPTIONS["describe_algorithm"]
    assert "algorithm_spec" in text
    assert "list_algorithms" in text
    assert "agentdescent algorithms show" not in text
    assert "algorithms show" not in text
    # Contrast of what not to emit may stay.
    assert "not `agentdescent algorithms list`" in text


def test_algorithm_spec_description_names_plan_tool_not_cli_run():
    text = TOOL_DESCRIPTIONS["algorithm_spec"]
    assert "plan(spec, probe=true)" in text
    assert "start" in text and "max_calls" in text
    assert "never guess" in text
    assert "agentdescent algorithms run" not in text
    assert "plan --probe" not in text
    # Contrast of what not to emit may stay.
    assert "not CLI" in text and "algorithms run" in text


def test_list_tools_serves_the_rewritten_descriptions():
    # The mcp extra is 3.10+ only; on 3.9 the package is not installed
    # and other MCP tests already skip with importorskip("mcp").
    pytest.importorskip("mcp")
    server = build_server(None, advanced=False)

    async def go():
        tools = {t.name: t.description for t in await server.list_tools()}
        return tools["describe_algorithm"], tools["algorithm_spec"]

    described, spec = asyncio.run(go())
    assert described == TOOL_DESCRIPTIONS["describe_algorithm"]
    assert spec == TOOL_DESCRIPTIONS["algorithm_spec"]
    assert "agentdescent algorithms show" not in described
    assert "algorithms show" not in described
    assert "agentdescent algorithms run" not in spec
    assert "plan --probe" not in spec


def test_cli_algorithms_and_plan_help_still_name_the_recipes(capsys):
    try:
        cli.main(["algorithms", "show", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    show = capsys.readouterr().out
    assert "agentdescent algorithms show" in show

    try:
        cli.main(["algorithms", "run", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    run = capsys.readouterr().out
    assert "agentdescent algorithms run" in run
    assert "--model" in run

    try:
        cli.main(["plan", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    plan = capsys.readouterr().out
    assert "--probe" in plan
