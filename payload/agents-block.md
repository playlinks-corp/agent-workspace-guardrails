## Agent Workspace Guardrails

This repository uses the tracked Agent Workspace Guardrails bundle. Project
rules outside this section remain authoritative and project-owned.

### Session startup

1. Read this file.
2. Read `.agents/memory/INDEX.md` and `.agents/handoffs/LATEST.md`.
3. Load the memory or decision records whose index entries match the task.
4. Read `.agents/memory/constraints.md` before plan work or any commit.
5. Check `.agents/sessions/active/`; before shared edits, create a short active
   note listing intended files. Delete it after durable context is promoted.

### Durable workflow

- `AGENTS.md` is canonical. Keep `CLAUDE.md`, `GEMINI.md`, and vendor settings
  as thin adapters.
- Store indexed durable facts in `.agents/memory/`, accepted decisions in
  `.agents/decisions/`, approved work plans in `.agents/plans/`, and cross-
  session outcomes in `.agents/handoffs/`.
- Update `.agents/memory/INDEX.md` with every memory or decision file change.
- Update `.agents/plans/INDEX.md` with every plan and keep its `## Status`
  current.
- Update `.agents/handoffs/LATEST.md` with every new handoff.
- Use a durable plan for explicitly requested planning and work large enough to
  span repositories, layers, phases, or a session. Do not implement until the
  user approves it.

### Safety and collaboration

- Preserve user changes and keep edits scoped to the active request.
- Never store secrets, credentials, private keys, tokens, or production-only
  access in tracked files.
- Mechanical hooks validate structure, scan staged content for secret patterns,
  and enforce agent commit attribution. Do not bypass them.

### Commit messages

Use this exact final trailer:

```text
Co-Authored-By: ${LLM_NAME} ${Model}(${Effort})
```

`${Model}` and `${Effort}` must describe the actual active session. Codex must
run `.agents/guardrails/hooks/codex-commit-trailer.sh` immediately before
committing and use its exact output.
