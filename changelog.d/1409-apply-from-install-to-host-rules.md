Fixed
`apply --from <dir> --install-to <host-or-skills-root>` (and MCP
`apply(from=..., install_to=...)`), the way a `campaign` result is installed,
now follows the host-install rules of `apply <run_id> --install-to`: a
`skill_dir` artifact lands in `<skills root>/<skill>/` instead of flat in the
skills root, and a `skill_library` artifact leaves out the library's own
top-level `spec.json` and its `cases.jsonl`. `--from <dir> --to <dir>` is
unchanged (#1409).
