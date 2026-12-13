Fixed
`apply <run_id> --install-to <host-or-skills-root>` on a run that evolved a
single text artifact, and `apply --from <file> --install-to ...` on a text
file (also MCP `apply(install_to=...)`), are now refused before anything is
written. When the host skills root did not exist yet, the text used to be
written as a regular file at the skills root path (`~/.codex/skills`), and
every later skill install into that host failed. `--to FILE` is unchanged
(#1411).
