# Agent Instructions — agent-workspace-guardrails

Read the workspace root `../AGENTS.md` first. It contains the shared workflow,
coordination, plan, security, and commit-trailer rules.

## Repository Purpose

`agent-workspace-guardrails` packages the workspace's portable strict AI-agent
rules for tracked, project-scoped use with Claude Code, Codex, and Antigravity.
It owns the canonical portable payload, vendor adapters, installer, validation,
documentation, packaging, and SemVer release process.

## Product Boundaries

- Keep portable policy vendor-neutral and generate thin vendor adapters.
- Default to tracked project scope. Native Codex plugin installation is
  optional because its activation is user-scoped.
- Preserve consumer-owned rules and files. Fail on unmanaged collisions rather
  than overwriting them.
- Do not add workspace-specific telemetry, dashboards, browser e2e, WithAI,
  concrete sibling names, credentials, or organization-only policy.
- Treat generated files as artifacts; edit their source templates or generator
  instead of hand-maintaining divergent copies.

## Verification

Before calling a change done, run:

```text
python3 -m unittest discover -s tests -v
python3 scripts/validate.py
python3 scripts/package_release.py --check
```

Run the native Claude, Codex, and Antigravity validators when those CLIs are
installed.

## Commit Trailer

Append the shared workspace trailer as the final commit-message line:

```text
Co-Authored-By: ${LLM_NAME} ${Model}(${Effort})
```
