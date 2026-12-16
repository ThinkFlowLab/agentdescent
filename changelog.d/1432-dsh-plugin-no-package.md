Fixed
`plan`, `evolve` and MCP `plan` / `start` now refuse a `kind: plugin`,
`host: dsh` target that has no `package.json` (for example the harness home
`agentdescent install dsh` writes) with exit 2, before any run is created.
The message names `package.json`, the native package
`integrations/dsh-agentdescent`, and `kind: skill_dir` on
`<target>/skills/agentdescent`. Before, every rollout failed in setup with
`ERR_PNPM_NO_PKG_MANIFEST` and the run ended `0.000`. `init --kind plugin`,
`algorithms run --kind plugin` and MCP `algorithm_spec` warn with the same
pointer when they write the spec. A dsh plugin target with `package.json`,
and Codex, OpenCode and Claude Code plugin targets, are unchanged (#1432).
