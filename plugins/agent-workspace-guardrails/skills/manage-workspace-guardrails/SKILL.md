---
name: manage-workspace-guardrails
description: Install, verify, update, troubleshoot, extend, or tidy the records of the project-scoped Agent Workspace Guardrails bundle for Claude Code, Codex, and Antigravity. Use when a repository needs strict shared agent rules, lifecycle context injection, durable plans and handoffs, Git commit attribution, staged-secret scanning, adapter validation, or a pinned guardrails version, or when its .agents records are over budget or need archiving.
---

# Manage Workspace Guardrails

Keep strict agent workflow policy reproducible and project-local. Preserve
project-owned content while using the deterministic CLI for managed artifacts.

## Inspect

1. Read `AGENTS.md` and `agent-guardrails.lock.json`.
2. Run:

```bash
python3 .agents/guardrails/bin/guardrails verify --project .
```

3. Treat failures as actionable drift. Do not edit managed files directly.
4. Read [policy.md](references/policy.md) when ownership or vendor scope is
   unclear.

## Install into a repository that has no guardrails yet

When `agent-guardrails.lock.json` is absent (or `verify` reports the bundle is
not installed) but this plugin is active, the distribution is already on disk:
adding the marketplace clones the whole repository, installer and payload
included. Find it and run it — no download needed.

```bash
for candidate in \
  "${CLAUDE_PLUGIN_ROOT:-}/../.." \
  "$HOME/.claude/plugins/marketplaces/playlinks-agent-guardrails" \
  "$HOME/.codex/plugins/marketplaces/playlinks-agent-guardrails"; do
  [ -f "$candidate/installer/guardrails.py" ] && echo "$candidate" && break
done
```

Then install from that path and verify:

```bash
python3 <found-path>/installer/guardrails.py install --project .
python3 .agents/guardrails/bin/guardrails verify --project .
```

If no candidate matches, fall back to a reviewed release checkout or
`install.sh` from the release assets.

Tell the user what this does and does not change: the plugin they installed
activates the Claude surface for their user account only, while the installer
writes repo-tracked artifacts that reach the team once committed. The commit is
theirs to make and review.

## Install or update from a release checkout

Use a checked-out, reviewed release of the distribution repository:

```bash
python3 /path/to/agent-workspace-guardrails/installer/guardrails.py \
  install --project .
```

The default installs:

- Claude as a native project-scoped plugin.
- Codex as repo-local skills and lifecycle hooks.
- Antigravity as a workspace plugin under `.agents/plugins/`.
- Vendor-neutral Git hooks and `.agents/` workflow state.

Use `--codex-native` only when the user explicitly accepts user-scoped Codex
plugin activation. Run `verify` again after every install or update.

## Records maintenance

Use this when the session-start context says `Over budget`, when the lint warns
about the injection length, old records, the plans index, record paths with no
file, or idle plans, or when the user asks to tidy the records.

### Mechanical part

```bash
python3 .agents/guardrails/maintain.py --check   # print the numbers, change nothing
python3 .agents/guardrails/maintain.py --apply   # archive and repair paths
```

`--apply`:

- moves closed plans with no commit for more than 30 days, and handoffs dated
  more than 30 days ago, into the `archive/` folder beside them, except the
  record `handoffs/LATEST.md` names;
- moves the plans' index rows to `plans/archive/INDEX.md`, under the month in
  the plan's file name;
- repairs paths and links to archived records in this repository's Markdown
  files, then runs the lint and exits with its result.

It never deletes a file, edits prose, or commits. It moves tracked files with
`git mv`, so the renames end up staged, while the path repairs and index changes
do not. Review and stage those too, so that one commit carries the whole result.

It skips files changed in the last 15 minutes, because another session may be
writing them, and lists what it skipped. A recently changed `plans/INDEX.md` or
`plans/archive/INDEX.md` holds back every plan. Run it before you write records,
or again later.

### Part that needs judgment

Never run this part automatically, and ask the user where the records do not
settle a question. Work in this order:

1. An in-progress plan nobody has touched: check its real state, then close it
   (update `## Status` and move its row to the closed section) or write down who
   it waits on.
2. A follow-up nobody has verified for a month: check it and date it, or remove
   it.
3. One fact recorded in two places: keep one home and point to it from the
   other.
4. A decision that later practice contradicts: append a dated `## Update`; do
   not rewrite the decision.
5. A `## Status` that has become a log: keep the current state; the history is
   in git.

### Set up an existing project

An update never changes an existing `plans/INDEX.md`. Without the markers no
plan is archived, and the index size and idle plans are not checked. Add one
marker as the first line under each heading; the heading text is free:

```markdown
## In progress
<!-- guardrails:plans:active -->

## Closed
<!-- guardrails:plans:closed -->
```

If the index is one table with a status column, first split it into an
in-progress section and a closed section, each with its own table header. Each
plan needs its own table row or list item, naming the plan by link or by
backticked file name; the first plan a row names is the one it stands for. Then
run `--check`.

## Extend

Put project-specific rules outside the managed block in `AGENTS.md`. Add durable
facts to `.agents/memory/` and accepted decisions to `.agents/decisions/`, then
update `.agents/memory/INDEX.md` in the same change. Keep vendor adapters thin:
`CLAUDE.md` and `GEMINI.md` import `AGENTS.md` (`@AGENTS.md`) and carry no
rules of their own.

Change portable behavior in the distribution repository, not in a consumer's
managed copy. Validate, bump SemVer, publish the release, then update consumers
explicitly.

## Commit

Before committing, read `.agents/memory/constraints.md`. Generate the active
Codex trailer immediately before a Codex-authored commit:

```bash
.agents/guardrails/hooks/codex-commit-trailer.sh
```

Use its exact output as the final commit-message line. Never guess model or
effort.
