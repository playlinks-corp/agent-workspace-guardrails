# Constraints

## Workflow

- Use a durable plan when the user requests planning or when work spans
  repositories, layers, phases, or a full session.
- Save plans under `.agents/plans/`, include `## Status`, and add them to
  `.agents/plans/INDEX.md`.
- Do not start implementation until the user approves the plan.
- Read this file before any commit.

## Security

- Do not store secrets, credentials, private keys, tokens, or production-only
  access details in tracked files.
