# Constraints

Project-specific limits that every agent honors before planning or committing.
The shared rules (plan approval, no secrets, commit trailer) already live in
`AGENTS.md`; record here only what is specific to this project and what hooks
cannot enforce, each with its reason. Replace the examples below.

## Git and remotes

- Example: `main` is protected; push a feature branch and open a merge request.

## Environments

- Example: production is never changed from an agent session; say what is
  allowed instead.

## Conventions

- Example: commit messages in English; generated files are changed through
  their generator, never by hand.
