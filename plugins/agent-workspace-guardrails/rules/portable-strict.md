---
trigger: always_on
---

# Portable Strict Workspace Rules

- `AGENTS.md` is the canonical project instruction entrypoint, so every agent
  reads one rule set. `CLAUDE.md`, `GEMINI.md`, and vendor files only import or
  point to it; never add rules to an adapter.
- A startup hook injects `.agents/memory/INDEX.md` and
  `.agents/handoffs/LATEST.md`; if you did not receive that block, read both
  files first, then load only the task-relevant records. Accepted decisions are
  not relitigated.
- Read `.agents/memory/constraints.md` before planning or committing; it holds
  the project-specific limits that hooks cannot enforce.
- Write a durable plan under `.agents/plans/`, and wait for the user's approval
  before implementing, when the user asks for a plan, when the work touches more
  than one repository or layer, or when it includes a hard-to-reverse step.
  Keep `.agents/plans/INDEX.md` and each plan's `## Status` current.
- Before editing an area another session may also be editing, create an active
  note under `.agents/sessions/active/` so sessions do not collide; promote
  durable results to memory, decisions, or a handoff, then delete the note.
- Update `.agents/memory/INDEX.md` with every memory or decision file change
  and `.agents/handoffs/LATEST.md` with every new handoff: the indexes are what
  the next session receives. When a plan's `## Status` already carries the
  outcome, write no handoff; point `LATEST.md` at that plan with
  `Plan: <name>.md` and `Updated: YYYY-MM-DD` lines in place of `File:`. Size
  plans and handoffs to what the next session needs, without filler.
- Preserve user changes, keep edits scoped, and never store credentials,
  private keys, tokens, or production secrets in tracked files.
- Let mechanical hooks enforce staged-secret scanning, structural lint, and the
  exact final commit trailer:
  `Co-Authored-By: ${LLM_NAME} ${Model}(${Effort})`.
- Use the actual active model and reasoning effort. Never hardcode or guess
  them.
