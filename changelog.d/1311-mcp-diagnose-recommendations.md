Fixed
When MCP `diagnose` returns `recommendations`, they now name Path A
tools (`show`, `apply` with `dry_run=true`, `resume`, `status`,
`doctor`, `plan`, `diagnose`) instead of the shared CLI verbs
(`agentdescent show`, `apply --dry-run`, `watch`, `doctor`). A
still-running run is followed with `status`, then `diagnose` when it
ends. The CLI `diagnose` recommendations are unchanged (#1311).
