Fixed
When MCP `plan`, `start`, `resume`, or `algorithm_spec` returns a
refusal in `error`, the wording now names Path A tools and fields
(`doctor`, `algorithm_spec` with `model` and `base_url`, `force=true`,
`kind`), instead of CLI verbs or flags (`see \`agentdescent doctor\``,
`pass --force`, `init` / `algorithms run` with `--model` /
`--base-url`, `pass --kind`). The CLI `plan` / `evolve` / `resume` /
`algorithms run` wording is unchanged (#1317).
