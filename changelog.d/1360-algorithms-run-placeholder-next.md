Fixed
`algorithms run` without `--model` / `--base-url` now names re-running
with those flags (or filling the placeholders) in both the human `next:`
and `--json` `next`, instead of only `plan --probe` on a spec that will
exit 2. `plan` on that placeholder spec prints the same repair. `init`
and MCP `algorithm_spec` wording are unchanged (#1360).
