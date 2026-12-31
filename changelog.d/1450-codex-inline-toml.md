Fixed
`agentdescent install codex` now validates `config.toml` before mutating any
files, refusing cleanly (exit 1) when `config.toml` is invalid TOML or defines
`mcp_servers` as an inline table that cannot be extended with
`[mcp_servers.agentdescent]`, and `agentdescent doctor` now parses
`config.toml` and flags invalid TOML as broken (exit 1) instead of reporting
`mcp ok` (#1450).
