Fixed
When MCP `algorithm_spec` finds an `openai_compatible` block whose provider
key is unset, `warnings` now name Path A tools and fields (`doctor`, and
re-calling `algorithm_spec` with `key_env`) instead of CLI `--key-env` /
`agentdescent doctor`. The CLI `init` / `algorithms run` wording is
unchanged (#1329).
