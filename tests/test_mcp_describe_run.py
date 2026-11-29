"""MCP describe_algorithm / list_algorithms run names tools, not CLI verbs (#1313)."""

from __future__ import annotations

from agentdescent.algorithms import get, run_recipe
from agentdescent.mcp import TOOL_DESCRIPTIONS, Tools, _mcp_run_recipe


CASES = {
    "gepa": "<your-prompt.txt>",
    "evoskill": "<your-skill-dir>",
    "archive_selection": "<path>",
}

FLAGS = "--model <model> [--base-url <url>]"


def _want(name: str, target: str) -> str:
    return (
        f"call algorithm_spec with name={name}, path={target}, "
        f"cases=<your-cases.jsonl>, and model and base_url "
        f"(never guess those)"
    )


def test_describe_algorithm_run_names_algorithm_spec():
    for name, target in CASES.items():
        cli_run = (f"agentdescent algorithms run {name} {target} "
                   f"<your-cases.jsonl> {FLAGS}")
        assert get(name).describe()["run"] == cli_run, name
        card = Tools(None).describe_algorithm(name)
        assert card["run"] == _want(name, target), name
        assert card["name"] == name
        assert "agentdescent" not in card["run"]
        assert "--model" not in card["run"]
        assert "--base-url" not in card["run"]
        # Other fields stay on the shared card.
        shared = get(name).describe()
        for key in shared:
            if key != "run":
                assert card[key] == shared[key], (name, key)


def test_list_algorithms_rows_match_describe():
    listed = {a["name"]: a for a in Tools(None).list_algorithms()["algorithms"]}
    for name, target in CASES.items():
        assert listed[name]["run"] == _want(name, target)
        assert listed[name]["run"] == Tools(None).describe_algorithm(name)["run"]


def test_skill_library_placeholder_is_rewritten():
    cli_run = run_recipe("demo_lib", ("skill_library",))
    assert "<your-skill-library>" in cli_run and FLAGS in cli_run
    assert _mcp_run_recipe(cli_run) == _want("demo_lib", "<your-skill-library>")


def test_tool_descriptions_name_algorithm_spec_run():
    listed = TOOL_DESCRIPTIONS["list_algorithms"]
    assert "algorithm_spec" in listed
    assert "algorithms run" in listed  # named as what is *not* returned
    described = TOOL_DESCRIPTIONS["describe_algorithm"]
    assert "algorithm_spec" in described
    assert "copyable `algorithms run` recipe" not in described
