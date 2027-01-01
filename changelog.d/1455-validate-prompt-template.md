Fixed
CLI and MCP planning and starting now reject invalid `prompt_template` values
for `skill_dir`, `skill_library` and `agent_dir` before probing models or
creating a run, naming the allowed fields `{prompt}`, `{tree_dir}` and `{name}`
(#1455).
