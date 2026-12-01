Fixed
When MCP `algorithm_spec` auto-picks a worker CLI or finds none on PATH,
`notes` and `warnings` now name Path A fields (`agent`, `doctor`, and
re-calling `algorithm_spec` with `agent`) instead of CLI `--agent` /
`agentdescent doctor`. The CLI `init` / `algorithms run` wording is
unchanged (#1325).
