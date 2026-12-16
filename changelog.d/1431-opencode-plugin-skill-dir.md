Fixed
`kind: plugin` with `host: opencode` rollout setup now also copies the
bundle's singular `skill/` (the layout `agentdescent install opencode`
writes, `skill/agentdescent/SKILL.md`) into the workspace's
`.opencode/skills/`, next to the existing `skills/` copy. Before, a rollout of
the installed OpenCode bundle had no `.opencode/` directory, so OpenCode ran
without the `agentdescent` skill and an edit to it could not change the
reward. A bundle with `skills/` is set up as before (#1431).
