---
name: manage-workspace-guardrails
description: Install, verify, update, troubleshoot, or extend the project-scoped Agent Workspace Guardrails bundle for Claude Code, Codex, and Antigravity. Use when a repository needs strict shared agent rules, lifecycle context injection, durable plans and handoffs, Git commit attribution, staged-secret scanning, adapter validation, or a pinned guardrails version.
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
