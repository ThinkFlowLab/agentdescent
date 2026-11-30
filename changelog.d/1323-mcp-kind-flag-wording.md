Fixed
When MCP `plan`, `start`, or `algorithm_spec` refuses a `kind=text`
directory target, or `algorithm_spec` / `demo` refuses a bad `kind` or
unknown demo card, `error` now names Path A fields (`kind`, `algorithm`)
and `list_algorithms` instead of CLI `--kind` / `--algorithm` /
`agentdescent algorithms list`. The CLI `plan` / `algorithms run` /
`demo` wording is unchanged (#1323).
