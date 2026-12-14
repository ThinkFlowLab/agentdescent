Fixed
`apply <run_id> --install-to grok-bot` on a run that evolved a single text
artifact, and `apply --from <file> --install-to grok-bot` on a text file (also
MCP `apply(install_to="grok-bot")`), are now refused like the other hosts: the
message says the artifact is a single text artifact and points to `--to FILE`
(MCP `to=FILE`). Before, the grok-bot hint listed
`/tmp/agentdescent-apply-<run_id>/<internal state key>` and suggested
`--to /tmp/agentdescent-apply-<run_id>`, which writes that path as a file, so
the listed file never existed. The grok-bot hints for `skill_dir` and
`skill_library` runs are unchanged (#1419).
