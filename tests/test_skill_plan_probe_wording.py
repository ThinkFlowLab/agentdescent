"""Installed SKILL.md Path A plan procedure names tools, not CLI (#1362)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _procedure(text: str) -> str:
    return text.split("## The procedure", 1)[1].split("## Without MCP", 1)[0]


def test_plan_procedure_names_probe_true_not_cli_plan_probe():
    text = skill_text()
    proc = _procedure(text)
    look = proc.split("The first time a spec names a model or endpoint", 1)[1]
    mcp, cli_alt = look.split("Without MCP:", 1)
    assert "`plan(spec, probe=true)`" in mcp
    assert "agentdescent plan" not in mcp
    assert "--probe" not in mcp
    assert "`max_calls`" in mcp and "`max_usd`" in mcp
    assert "--max-calls" not in mcp
    assert "--max-usd" not in mcp
    assert "--budget" not in mcp
    assert "agentdescent plan" in cli_alt
    assert "--probe" in cli_alt
    assert "--max-calls" in cli_alt
    assert "--max-usd" in cli_alt
    assert "--budget" in cli_alt
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent plan   spec.json --probe" in cheat
    assert "--max-calls" in cheat


def test_cli_plan_and_evolve_help_still_name_probe_and_caps(capsys):
    try:
        cli.main(["plan", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    plan = capsys.readouterr().out
    assert "--probe" in plan
    try:
        cli.main(["evolve", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    evolve = capsys.readouterr().out
    assert "--max-calls" in evolve
    assert "--max-usd" in evolve
