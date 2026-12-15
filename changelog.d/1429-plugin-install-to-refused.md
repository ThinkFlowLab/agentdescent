Fixed
`apply <run_id> --install-to <host-or-skills-root>` (also MCP
`apply(install_to=...)`, and `--install-to grok-bot`) on a `kind: plugin` run
is now refused before anything is written. The run's tree is a whole host
bundle, and it used to be written as it is into the skills root with exit 0
(`~/.codex/skills/config.toml`, `prompts/`, `skills/agentdescent/`), while
the Grok Bot hint listed those bundle files as files to save as a user
skill. The error points at plain `apply <run_id>` (back to the plugin
target) or `--to <plugin dir>`. `skill_dir` / `skill_library` installs and
`--to` are unchanged (#1429).
