Fixed
`agentdescent algorithms run` no longer says `next: fix <spec>` when plan
refused the cases file: too few cases names `add cases to <cases> until it has
at least 4`, and a missing cases path names `create <cases> …`, each followed
by the same `plan <spec> --probe` preflight. When the model / URL are still
placeholders, both repairs are named. MCP `algorithm_spec` returns the same
cases-file repair in host wording (#1382).
