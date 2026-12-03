Fixed
MCP `demo` `next` and a successful-demo `diagnose` no longer tell the
host to call `apply` with only `dry_run=true` when the temp demo fixture
is outside the default write allowlist; they name `to` under an allowed
root instead. A target inside the allowlist, and the CLI `demo` footer,
are unchanged (#1339).
