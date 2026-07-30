# Guardrails Ownership and Scope

## Managed content

The installer owns files under `.agents/guardrails/`, the copied Antigravity
plugin, the copied Codex skill, the lock file, and delimited managed blocks it
adds to shared files. Update these only through a reviewed distribution
release.

## Project content

The project owns rules outside managed blocks, its memory and decision records,
plans, handoffs, runbooks, active session notes, and application source. The
installer creates missing skeleton files but never replaces populated project
records.

## Vendor scope

- Claude project installations are recorded in `.claude/settings.json`; the
  plugin cache is an implementation detail in the user's home directory.
- Codex defaults to repository skills and hooks. Native plugin state is
  user-scoped and therefore requires the explicit `--codex-native` option.
- Antigravity discovers the tracked plugin only inside the current workspace's
  `.agents/plugins/` directory.

## Collision policy

Merge supported JSON settings and delimited text blocks. Preserve a compatible
existing rule or hook. Stop on an unmanaged file collision when a safe merge is
not defined; do not silently overwrite it.

## Release policy

Pin a SemVer release in `agent-guardrails.lock.json`. Update source templates,
run every validator and integration test, bump all manifest versions, publish a
tag and GitLab release assets, then update consumers explicitly.
