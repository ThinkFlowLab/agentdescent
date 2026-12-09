Fixed
The reply of `resume` (CLI line, `resume --json`, MCP `resume`) no longer shows
the previous launch's `calls_cap` as the denominator. `runstore.launch` returned
the status before the detached child had written the cap it enforces, so
`resume --max-calls 12` on a run stopped at 6/6 answered `running calls=6/6`
(`--json`: `calls_cap: 6`, `user_max_calls: 12`). The relaunch now writes the
denominator this launch enforces, with the same rule the child applies: the
caller's total, lowered to the calls earlier launches made plus this launch's
per-launch allowance (run option, operator ceiling, Ticket number, or the spec's
`evolve.max_calls`). A resume with no caller total writes no `calls_cap` (#1384).
