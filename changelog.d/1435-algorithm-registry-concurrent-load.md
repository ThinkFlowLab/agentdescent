Fixed
Concurrent first reads of the algorithm registry no longer see an empty or
half-filled registry. The lazy builtin load set its "loaded" flag before the
shipped cards were registered, so a thread that arrived during that import
(MCP servers run tool calls in parallel) got `list_algorithms` → `[]` or
`unknown algorithm '<name>'; available: []`. Other threads now wait for the
load to finish; the third-party entry-point load is guarded the same way
(#1435).
