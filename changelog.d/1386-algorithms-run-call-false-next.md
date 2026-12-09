Fixed
`agentdescent algorithms run` and MCP `algorithm_spec` no longer point `next`
at a bare `plan --probe` (human: `fix <spec>, then plan --probe`) when plan
refused a `module:attribute` ref that is the callable itself, such as
`--agent agentdescent.demo:offline_text_agent`. `next` now names the edit of
the written spec, `set "call": false on "agent" in <spec> ({"agent": {"ref":
"...", "call": false}})`, then the same preflight; MCP says it in tool
wording (#1386).
