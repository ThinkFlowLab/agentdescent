Fixed
`plan` / `evolve` (CLI and MCP `plan`) now warn when `reflect` is the demo's
evoskill offline reflector (`agentdescent.demo:offline_evoskill_reflector`)
and the effective algorithm on a tree kind (`skill_dir`, `skill_library`,
`agent_dir`) is not evoskill, such as `archive_selection` or the default
engine. That reflector answers evoskill's Proposer/Generator protocol, which
the tree `<EDITS>` parser drops as no proposal, so the run ended at the seed
reward with exit 0 and every round `considered: 0`. The warning names the
kind's `<EDITS>` demo reflector, or running it with evoskill. This is the
reverse of #1389; `docs/testing-guide.md` mentions it (#1394).
