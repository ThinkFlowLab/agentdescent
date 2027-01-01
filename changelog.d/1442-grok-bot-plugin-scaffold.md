Fixed
CLI and MCP spec creation, planning and starting now refuse a Grok Bot
scaffold targeted as `kind: plugin` with a message explaining that Grok Bot
has no headless plugin host and pointing to `--kind skill_dir` for the
scaffold's nested skill (#1442).
