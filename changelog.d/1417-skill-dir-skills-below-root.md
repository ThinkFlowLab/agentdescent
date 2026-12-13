Fixed
`init`, `algorithms run` and MCP `algorithm_spec` now warn when a
`skill_dir` target has no `SKILL.md` at its root but holds skills below it,
such as a host skills root that holds only the installed `agentdescent`
skill, a host root (`.codex`, the OpenCode config dir, `.claude`) or the
Grok Bot scaffold. `plan` replaces its "fix the frontmatter" note for such a
target with one that names the skill directory to point `target` at, or the
`skills/` directory with `kind: skill_library` when there are several (#1417).
