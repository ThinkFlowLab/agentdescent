Fixed
`tournament` and `campaign` no longer drop the spec's algorithm params when a
named arm (or `--algorithm`) repeats the algorithm the spec already runs, so
the `evoskill` arm on the demo skill_library evoskill spec measures the same
recipe as `default` instead of scoring 0.500 against 1.000 (#1401).
