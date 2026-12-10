Fixed
`plan` / `evolve` (CLI and MCP `plan`) now warn when the effective algorithm
is `evoskill` and `reflect` is one of the demo's `<EDITS>` offline reflectors
(`agentdescent.demo:offline_library_reflector` or
`agentdescent.demo:offline_reflector`). The warning names the replacement,
`{"ref": "agentdescent.demo:offline_evoskill_reflector", "call": false}` with
`"batch_size": 1`, instead of letting the run store the raw `<EDITS>` blob as
an induced skill. `docs/testing-guide.md` says that `evolve --algorithm
evoskill` does not swap the reflector (#1389).
