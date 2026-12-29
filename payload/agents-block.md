## Agent Workspace Guardrails

This repository uses the tracked Agent Workspace Guardrails bundle. Project
rules outside this section remain authoritative and project-owned.

### Session startup

1. Read this file.
2. A startup hook injects `.agents/memory/INDEX.md` and
   `.agents/handoffs/LATEST.md` as a `<workspace-guardrails-context>` block.
   If you did not receive that block, read both files now.
3. Load the memory or decision records whose index entries match the task.
   Decisions are accepted; do not relitigate them.
4. Read `.agents/memory/constraints.md` before plan work or any commit; it
   holds the project-specific limits that hooks cannot enforce.
5. Before editing an area another session may also be editing, create a short
   active note under `.agents/sessions/active/` listing the intended files, so
   concurrent sessions do not collide. Delete it once durable context is
   promoted.

### Durable workflow

- `AGENTS.md` is canonical so that every agent reads one rule set. `CLAUDE.md`
  and `GEMINI.md` only import or point to it; never add rules to an adapter.
- Store indexed durable facts in `.agents/memory/`, accepted decisions in
  `.agents/decisions/`, approved work plans in `.agents/plans/`, and
  cross-session outcomes in `.agents/handoffs/`. Update the matching index in
  the same change (`memory/INDEX.md`, `plans/INDEX.md` with each plan's
  `## Status`, `handoffs/LATEST.md`): the indexes are what the next session
  receives.
- Write a durable plan, and wait for the user's approval before implementing
  it, when the user asks for a plan, when the work touches more than one
  repository or layer, or when it includes a step that is hard to reverse
  (infrastructure apply, data migration, deploy). Ordinary single-scope
  changes need no plan.
- Size plans and handoffs to what the next session needs in order to resume:
  cover the substance, without filler sections or repeated summaries.
- When a plan's `## Status` already carries the outcome of a session, write no
  handoff; point `handoffs/LATEST.md` at that plan with `Plan: <name>.md` and
  `Updated: YYYY-MM-DD` lines in place of `File:`.

### Safety and collaboration

- Preserve user changes and keep edits scoped to the active request.
- Never store secrets, credentials, private keys, tokens, or production-only
  access in tracked files.
- Mechanical hooks validate structure, scan staged content for secret
  patterns, and enforce agent commit attribution. Do not bypass them.

### Commit messages

Use this exact final trailer:

```text
Co-Authored-By: ${LLM_NAME} ${Model}(${Effort})
```

`${Model}` and `${Effort}` must describe the actual active session. Codex must
run `.agents/guardrails/hooks/codex-commit-trailer.sh` immediately before
committing and use its exact output.
