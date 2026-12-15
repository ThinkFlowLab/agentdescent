Fixed
`diagnose` (CLI and MCP) now reports a finished run that stopped on its
`max_calls` / `max_usd` cap before reaching the target as `budget-stop`, naming
the cap from `stop_detail`. The next step is
`agentdescent resume <run_id> --max-calls <N>` with a higher total cap (MCP:
`resume` with `max_calls=<N>`); for a `max_usd` cap it points at raising
`evolve.max_usd` and starting a new run. Before, such a run was reported as
`agent-failures` ("fix the skill/prompt or add cases"), or as
`partial-improvement` ("raise rounds") when a candidate had committed, so a
capped smoke run of an algorithm looked like a problem with the skill or the
agent (#1421).
