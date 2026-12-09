Fixed
`docs/testing-guide.md` now lists the offline agent / reflector pair that
`agentdescent demo --dir` writes for each kind (`skill_dir`, `text`,
`skill_library`, and the `evoskill` reflector), instead of naming only the
`skill_dir` pair. The `kind='text'` refusal for a workspace agent names
`agentdescent.demo:offline_text_agent`, and a failed CLI-agent call whose
stderr is longer than 400 characters keeps both its start and its final
exception line (#1380).
