Fixed
`resume` (CLI and MCP) no longer relaunches a run that stopped at the caller's
`--max-calls` with no call cap. The caller's cap is stored with the run and a
resume re-applies it as a total over every launch of the run: a cap that is
already spent stops the resumed run before its first call, and its status says
`max_calls: N call(s) made, cap N`. `resume --max-calls M` and MCP
`resume(run_id, max_calls=M)` continue the run with a new total cap of `M`. A
relaunch also clears the previous launch's `stop_detail`, so the live status
shows only the cap this launch enforces. The operator ceiling
`AGENTDESCENT_MAX_CALLS` and the MCP Ticket keep their behaviour (#1375).
