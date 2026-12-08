Fixed
`agentdescent resume --json` and `agentdescent cancel --json` now print the
run's status object on stdout instead of the human status line, matching what
MCP `resume` / `cancel` return. The error path under `--json` was already JSON
(#658); plain output is unchanged (#1378).
