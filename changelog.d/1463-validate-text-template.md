Fixed
CLI and MCP planning and starting now reject invalid `kind: text` `template`
values before probing models or creating a run, naming the allowed fields
`{skill}` and `{prompt}` and explaining how to escape literal braces (#1463).
