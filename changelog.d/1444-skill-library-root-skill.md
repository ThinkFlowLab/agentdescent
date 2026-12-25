Fixed
`init`, `algorithms run`, and MCP `algorithm_spec` with `--kind skill_library`
now refuse a single-skill directory that already has a root `SKILL.md` with
exit 2 / `ValueError` before seeding `example-alpha` / `example-beta` or
writing the spec. The error suggests `--kind skill_dir` for the single skill or
a parent library directory containing `<skill-name>/SKILL.md` folders. Empty
and partial library directories without a root `SKILL.md` keep the existing
starter seeding behavior (#1444).
