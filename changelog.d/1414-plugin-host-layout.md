Fixed
`init <dir> --kind plugin`, `algorithms run ... --kind plugin` and MCP
`algorithm_spec(..., kind="plugin")` now read the plugin host from the
directory layout: a Codex bundle (`skills/` + `config.toml`) gets
`"host": "codex"` and an OpenCode bundle (`skill/` + `opencode.jsonc`) gets
`"host": "opencode"`, instead of `"host": "dsh"`, which made `plan` ask to
install `dsh`. Claude Code and dsh plugins keep `claude_code` / `dsh`. When no
host marker is found, or markers of more than one host are, a warning names
the `host` field (#1414).
