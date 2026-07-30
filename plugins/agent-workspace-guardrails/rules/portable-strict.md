# Portable Strict Workspace Rules

- Treat `AGENTS.md` as the canonical project instruction entrypoint. Keep
  `CLAUDE.md`, `GEMINI.md`, and vendor files as thin adapters.
- At session start, read `.agents/memory/INDEX.md` and
  `.agents/handoffs/LATEST.md`, then load only task-relevant records.
- Read `.agents/memory/constraints.md` before planning or committing.
- Use a durable plan under `.agents/plans/` for large, multi-layer, multi-repo,
  or explicitly requested plan-mode work. Record approval before implementation
  and keep `.agents/plans/INDEX.md` current.
- Before editing shared areas, create an active note under
  `.agents/sessions/active/`. Promote durable results to memory, decisions, or a
  handoff, then delete the note.
- Preserve user changes, keep edits scoped, and never store credentials,
  private keys, tokens, or production secrets in tracked files.
- Update `.agents/memory/INDEX.md` with every memory or decision file change,
  and update `.agents/handoffs/LATEST.md` with every new handoff.
- Let mechanical hooks enforce staged-secret scanning, structural lint, and the
  exact final commit trailer:
  `Co-Authored-By: ${LLM_NAME} ${Model}(${Effort})`.
- Use the actual active model and reasoning effort. Never hardcode or guess
  them.
