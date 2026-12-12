Fixed
`tournament` and `campaign` now warn on stderr, like `plan` / `evolve`, when an
arm runs a demo offline reflector with an algorithm that does not read its
reply protocol (for example an `archive_selection` arm on the
`demo --algorithm evoskill` spec, which scores 0.000), in the human, `--json`
and `--dry-run` forms (#1403).
