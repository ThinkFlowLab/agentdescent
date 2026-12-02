Fixed
When MCP `status` (one run or the `runs` list), `show`, or `diagnose`
return stored run `notes` / `error` / `stop_detail` / `summary`, those
fields now name Path A tools (`demo` with `algorithm`, `doctor`) instead
of CLI `agentdescent demo --algorithm` / `--dir` or `agentdescent
doctor`. The CLI `status` / `show` / `diagnose` wording, and
`status.json` on disk, are unchanged (#1335).
