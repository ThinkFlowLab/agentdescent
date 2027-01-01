Fixed
CLI `plan`, `evolve` and `resume`, and MCP `plan`, `start` and `resume`,
now reject negative or non-finite budgets and per-call prices before probing
or starting a run. `plan` also requires `--usd-per-call` when `--budget` is
given, with the same error as `evolve` (#1457).
