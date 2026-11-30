Fixed
When MCP `algorithm_spec` refuses because `model` / `base_url` are still
placeholders, `warnings`, `error`, and `next` now name Path A fields
(re-call `algorithm_spec` with `model` and `base_url`, never guess
those) instead of CLI flags (`re-run with \`--model\` / \`--base-url\``)
or attributing the placeholders to `init`. The CLI `algorithms run` /
`init` wording is unchanged (#1319).
