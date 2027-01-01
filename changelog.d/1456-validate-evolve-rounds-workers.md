Fixed
CLI and MCP `plan`, `evolve`, and `start` now reject `evolve.rounds` and
`evolve.n_workers` values that are not integers >= 1 before estimating costs
or creating a run; omitted and null values use the default (#1456).
