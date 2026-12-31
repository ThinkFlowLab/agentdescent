Fixed
`init .` and `init ..` now name the default starter spec after the resolved
directory (for example `.agentdescent/csv-total.evolve.json`) instead of writing
a hidden dotfile. The filesystem root still falls back to `spec.evolve.json`,
and an explicit `--out` is unchanged (#1451).
