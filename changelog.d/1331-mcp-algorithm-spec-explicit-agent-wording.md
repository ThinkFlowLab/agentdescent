Fixed
When MCP `algorithm_spec` refuses an unknown, host-name, or kind-mismatched
`agent`, `error` now names Path A fields and tools (`agent`, `doctor`, and a
retry with `agent` / `model` / `key_env`) instead of CLI `--agent`,
`agentdescent doctor`, `--model`, or `--key-env`. The CLI `init` /
`algorithms run` wording is unchanged (#1331).
