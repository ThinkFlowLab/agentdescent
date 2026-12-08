Fixed
`agentdescent algorithms run` and `agentdescent init` now write `target` and a
user-given `data.path` (and a `score.cmd` grader file, if present) into the
starter spec as absolute paths, resolved against the directory that wrote it,
the same way MCP `algorithm_spec` already does. The written spec now plans and
evolves from any directory. Relative paths written into a spec by hand are
still resolved against the reader's directory as before (#1374).
