Fixed
When MCP `plan(..., probe=true)` is refused for a provider-config or
generic error, `next` (and the failed row's `next`) now names `doctor`
and `plan` with `probe=true` instead of the CLI repair (`re-run plan
--probe`, `run \`agentdescent doctor\``). Subscription and quota
refusals stay on the shared tool-neutral sentences. The CLI
`plan --probe` next is unchanged (#1309).
