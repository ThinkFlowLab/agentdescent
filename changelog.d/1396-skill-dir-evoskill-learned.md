Fixed
`demo --kind skill_dir --algorithm evoskill` now reports the induced
`references/column-amount.md` in "what it learned" (CLI text, `--json`, and MCP
`demo` `learned`) instead of the unchanged seed `rules.md -> 'COLUMN: id'`,
which a run that reached `1.000` never learned (#1396).
