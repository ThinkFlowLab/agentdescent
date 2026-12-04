Fixed
`status` and `show` now surface `usage.failures` when a run made failed
model calls, and `diagnose` classifies a `max_calls` stop whose every
call failed as `run-failed` with a `doctor` next step, not `unknown`
plus samples. A genuine budget stop after successful calls is unchanged
(#1345).
