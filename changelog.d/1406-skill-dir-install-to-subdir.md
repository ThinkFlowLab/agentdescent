Fixed
`apply <run_id> --install-to <host-or-path>` (and MCP `apply(install_to=...)`)
on a `kind: skill_dir` run now installs the skill as
`<skills root>/<skill>/SKILL.md`, named after the target directory, instead of
writing `SKILL.md` flat into the host skills root where no host finds it and a
second skill_dir install would overwrite it. `--to <dir>` is unchanged (#1406).
