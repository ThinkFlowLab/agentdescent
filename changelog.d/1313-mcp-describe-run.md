Fixed
When MCP `describe_algorithm` or `list_algorithms` returns a card, `run`
now names `algorithm_spec` with the card's name, path placeholder, cases,
and model and base_url (never guessed), instead of the shared CLI recipe
(`agentdescent algorithms run … --model / --base-url`). The CLI
`algorithms show` recipe is unchanged (#1313).
