Fixed
`init`, `algorithms run`, MCP `algorithm_spec` and `plan` now say when a
`skill_dir` target has no root `SKILL.md` but holds skills below it -- a host
skills root with one skill, a host root such as `~/.codex`, or the Grok Bot
scaffold. The starter-spec writers warn, and `plan`'s note names the skill
directory to point `target` at (or the `skills/` directory with
`kind: skill_library` when there are several) instead of the
`missing-skill-md` "fix the frontmatter" note. The guessed kind is unchanged,
and a plain directory without `SKILL.md` keeps the old note (#1417).
