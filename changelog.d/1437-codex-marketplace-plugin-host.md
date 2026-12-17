Fixed
`init`, `algorithms run` and MCP `algorithm_spec` now write `"host": "codex"`
for a `.claude-plugin/` package inside Codex's plugin directory
(`$CODEX_HOME/plugins/` or `~/.codex/plugins/`), where `codex plugin add`
installs the shared Claude Code package. Before, that copy got
`"host": "claude_code"` and `plan` refused it and asked a Codex-only machine to
install `claude`. When a `claude_code` plugin host is missing `claude` and
`codex` is on PATH, the `init` warning and the `plan` refusal now also say that
Codex reads the same plugin format and suggest setting `"host": "codex"`
(#1437).
