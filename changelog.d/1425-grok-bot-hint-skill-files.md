Fixed
`apply --install-to grok-bot` (CLI and MCP `apply`, stored runs and
`--from`) now lists every file of the skill(s) in its "save ... as a user
skill" hint, including `references/rules.md` and evoskill-induced
`references/<slug>.md`. It used to list only `SKILL.md` files, so a default
`skill_dir` run, whose learned change is in `references/rules.md`, was saved
to Grok Bot without what it learned. A `skill_library`'s top-level
`spec.json` / `cases.jsonl` stay unlisted (#1425).
