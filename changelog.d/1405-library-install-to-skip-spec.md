Fixed
`apply <run_id> --install-to <host-or-path>` (and MCP `apply(install_to=...)`)
on a `skill_library` run no longer copies the run's own top-level `spec.json`
into the host skills root. `demo --kind skill_library --dir D` keeps its spec
at `D/spec.json` inside the library target, so the host root received
`spec.json` next to the evolved skills. Plain `apply <run_id>` back to the
target and `--to <dir>` are unchanged (#1405).
