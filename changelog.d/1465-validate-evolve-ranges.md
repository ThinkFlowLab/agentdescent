Fixed
CLI and MCP `plan`, `evolve`, and `start` now reject `evolve.held_out_frac`,
`evolve.max_concurrency`, and `evolve.blast_radius` values outside their allowed
ranges before probing, scoring or creating a run; omitted and null values use
the default (#1465).
