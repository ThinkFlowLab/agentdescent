Fixed
`show` (CLI, `show --json` and MCP `show`) now reads the original tree of a
spec run with the same `TreeSpec` the run loaded it with, whose per-file cap
follows `agg_config.trust_region_chars` (#1413). A run on the shipped
AgentDescent skill (`skill_dir`) or an installed Codex / OpenCode bundle
(`plugin`), whose `SKILL.md` is 28,334 bytes, no longer shows every unchanged
file as newly added (`--- /dev/null`). When the original still cannot be read,
human `show` output prints the `diff_note` before the diff, and a note caused
by the per-file cap names `agg_config.trust_region_chars` instead of only the
Python `TreeSpec` API (#1427).
