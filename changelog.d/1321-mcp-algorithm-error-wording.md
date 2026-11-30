Fixed
When MCP `describe_algorithm` or `algorithm_spec` refuses an unknown
algorithm name or a kind mismatch, `error` now names Path A tools
(`list_algorithms`, and `algorithm_spec` with `kind=text` when a
one-file retry applies) instead of CLI `agentdescent algorithms list` /
`algorithms run` / `init` / `demo --kind`. `list_algorithms` `note`
filters with the `kind` field, not `--kind`. The CLI `algorithms show` /
`run` / `init` wording is unchanged (#1321).
