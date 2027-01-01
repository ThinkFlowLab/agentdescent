---
description: Evolve a skill, agent, prompt, codebase or plugin against examples with AgentDescent
argument-hint: <path> [cases.jsonl]
---

Use the agentdescent skill. The target is `$ARGUMENTS` (a path, optionally
followed by a cases file). Run `doctor`, build the spec, then `plan` it with
`probe=true`. If the probe refuses, give me its `next` and do not
`start`. Show me the spec and the estimate, and wait for my yes before
`start` with `max_calls` (and `max_usd` beside `usd_per_call` when
a price is known), starting at the plan's `agent_calls_upper_bound` (or
smaller for a trial).

If I named a method that `list_algorithms` lists (for example RRSI
or archive_selection), set `algorithm` in the spec with its parameters and
show me the resolved card and cost in the plan; if I did not, use the kind's
default recipe. Without MCP: `plan <spec> --probe`, then `evolve --max-calls N`
after yes, and pass `--algorithm` to `init` when I named a method.
