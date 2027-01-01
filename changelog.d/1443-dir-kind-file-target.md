Fixed
`init`, `algorithms run`, and MCP `algorithm_spec` now refuse a regular-file
target for directory kinds (`skill_dir`, `skill_library`, `agent_dir`,
`agent_code`, `plugin`) with exit 2 / `ValueError` before writing a spec,
OpenCode providers config, or `skill_library` starters. The error names the
parent directory to point the target at and mentions `--kind text` for
single-file prompt evolution, and `--kind plugin` no longer emits bogus
`host: dsh` warnings for a file target (#1443).
