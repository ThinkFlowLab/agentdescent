Fixed
When `plan` refuses a malformed, empty or unreadable cases file,
`algorithms run` (human and `--json`) and MCP `algorithm_spec` now name the
cases file and what to fix in it in `next`, instead of telling the user to fix
the written spec (#1447).
