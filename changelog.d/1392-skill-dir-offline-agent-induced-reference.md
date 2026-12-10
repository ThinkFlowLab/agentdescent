Fixed
The `skill_dir` offline agent (`agentdescent.demo:offline_agent`) now reads an
evoskill-induced `references/<slug>.md` before the seeded `references/rules.md`,
so `demo --kind skill_dir --algorithm evoskill` (CLI and MCP `demo`) reaches
`0.000 -> 1.000` instead of ending `0.000 -> 0.000` with exit 1. A learned
reference with no `COLUMN:` line falls back to `rules.md` (#1392).
