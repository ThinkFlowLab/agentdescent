Fixed
A spec for a directory target (`kind: plugin`, `skill_dir`, `skill_library`,
`agent_dir`) now loads files up to its `agg_config.trust_region_chars`
(32,000 by default) instead of the library's `TreeSpec` default of 28,000
bytes, so the AgentDescent plugin and skill that `install` writes
(`SKILL.md`, 28,334 bytes) and the dsh plugin (`lib/index.js`, 30,288 bytes)
can be planned again. When a file is over the cap, `plan` and MCP
`algorithm_spec` name `agg_config.trust_region_chars`, which the spec can
raise, instead of only the Python `TreeSpec` API (#1413).
