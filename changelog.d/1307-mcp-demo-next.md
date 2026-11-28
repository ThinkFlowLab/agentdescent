Fixed
When MCP `demo` finishes a run, `next` now names Path A tools (`show`,
`apply` with `dry_run=true`, then `algorithm_spec`, or `list_algorithms`
then `algorithm_spec` when no card was named) instead of the CLI
`demo --json` list (`agentdescent show` / `algorithms run` / `init` /
`plan --probe` / `evolve`). A real-model-only card's refusal names
`algorithm_spec` and `describe_algorithm`, not `agentdescent algorithms
run`. The CLI `demo` next and live-model refusal are unchanged (#1307).
