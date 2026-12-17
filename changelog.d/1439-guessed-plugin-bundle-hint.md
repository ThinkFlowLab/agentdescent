Fixed
`init`, `algorithms run`, MCP `algorithm_spec` and `plan` now say that
`--kind plugin` (MCP `algorithm_spec`: `kind="plugin"`) evolves a Codex or
OpenCode plugin bundle, when a `skill_dir` kind was guessed for a directory
laid out as one (`skills/` + `config.toml` or `.codex/`, `skill/` +
`opencode.json(c)` or `.opencode/`). Before, such a bundle was guessed
`skill_dir` and the note only pointed at the skill inside it, while a Claude
Code or dsh plugin was guessed `plugin`. The guessed kind is unchanged (#1439).
