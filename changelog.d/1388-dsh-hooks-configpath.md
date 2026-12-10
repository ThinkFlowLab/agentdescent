Fixed
`agentdescent install dsh` now writes the hooks row's `configPath` as the
absolute path of the `hooks.json` it wrote, including when `--home` or
`DSH_HOME` moved the dsh root. The literal `~/.dsh/...` it wrote before was
never expanded by the `@deepseek-ai/dsh-hooks-claude-code` bridge, so the
SessionStart hook was never registered (#1388).
