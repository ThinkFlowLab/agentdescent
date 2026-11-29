Fixed
When MCP `apply` or `show` returns a refusal (`error`, `apply_plan`, or
notes), the wording now names Path A fields (`to`, `from`, `install_to`)
and tools, instead of CLI flags (`--to FILE`) or
`agentdescent apply … --to …`. The CLI `apply` / `show` wording is
unchanged (#1315).
