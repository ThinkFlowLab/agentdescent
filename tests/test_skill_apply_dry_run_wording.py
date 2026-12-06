"""Installed SKILL.md Path A apply procedure names dry_run=true, not CLI (#1364)."""

from agentdescent import cli
from agentdescent.integrations import skill_text


def _apply_step(text: str) -> str:
    proc = text.split("## The procedure", 1)[1].split("## Without MCP", 1)[0]
    return proc.split("Ask before `apply`", 1)[1].split(
        "If the user wants to stop a run", 1
    )[0]


def test_apply_procedure_names_dry_run_true_not_cli_flag():
    text = skill_text()
    step = _apply_step(text)
    assert "dry_run=true" in step
    assert "--dry-run" not in step
    assert "agentdescent apply" not in step
    # The Without MCP cheatsheet stays CLI-shaped.
    cheat = text.split("## Without MCP", 1)[1]
    assert "agentdescent apply  <run_id> --dry-run" in cheat


def test_cli_apply_help_still_names_dry_run(capsys):
    try:
        cli.main(["apply", "--help"])
    except SystemExit as exc:
        assert exc.code == 0
    text = capsys.readouterr().out
    assert "--dry-run" in text
