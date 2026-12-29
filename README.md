# Agent Workspace Guardrails

Strict, shared working rules for Claude Code, Codex, and Antigravity —
installed into **one Git repository**, not your global config. Every rule is
reproduced by files the project tracks and by Git hooks, so a teammate who
clones the repo gets the same guardrails without setting anything up.

Current release: `v0.3.1`

## Why

Agent rules that live in a user's global config do not travel with the code.
Rules that live in one long instruction file get skimmed. This bundle puts the
rules in the repository, keeps the always-loaded context small through an
index, and enforces the parts that matter at the boundary where work becomes
permanent: the Git commit.

## What gets installed

| Surface | Default scope | Implementation |
|---|---|---|
| Claude Code | project | bundled local marketplace + native plugin |
| Codex | project | `.agents/skills/` + `.codex/hooks.json` |
| Antigravity | workspace | `.agents/plugins/agent-workspace-guardrails/` |
| Git | clone/project | `.githooks/` + `core.hooksPath` |

The Claude marketplace source is installed alongside the plugin at
`.agents/guardrails/claude-marketplace/`, so native registration needs no
network access and no credentials. Codex's native plugin activates at user
scope, so it is left out of the default install and only enabled with an
explicit `--codex-native`.

Your `AGENTS.md`, memory, decisions, plans, and handoffs stay project-owned.
The installer creates missing skeleton files and never replaces existing
content.

## Install

```bash
# macOS / Linux
bash install.sh --project .

# Windows
powershell -ExecutionPolicy Bypass -File install.ps1 -Project .

# any host with Python 3.11+ and nothing else
python3 agent-workspace-guardrails-0.3.1.pyz install --project .
```

Each script fetches the release, verifies its checksum, installs, and runs
`verify`. Add `--adopt-compatible` for a repository that already has
compatible Git hooks, `--no-claude-native` to install tracked artifacts
without the Claude CLI, or `--workspace-mode multi-repo` when sibling
checkouts sit beside the project and should route through the same hooks.

Verify at any time:

```bash
python3 .agents/guardrails/bin/guardrails verify --project .
```

From 0.3.1 on, an installed project says when a newer version exists: one line
at session start, a lint warning, and a row in `maintain.py --check`. It never
updates itself. To know, a background `git ls-remote` reads the tags of the
lock's `https://` source about once a day;
`AGENT_GUARDRAILS_NO_UPDATE_CHECK=1` turns the whole feature off. See section 9
of the [user guide](docs/user-guide.md).

## Use it as a plugin marketplace

```bash
claude plugin marketplace add playlinks-corp/agent-workspace-guardrails
claude plugin install agent-workspace-guardrails@playlinks-agent-guardrails
```

That activates the Claude surface for **you**. The installed, repo-tracked
artifacts are what a team shares, so ask the plugin's skill to "install the
guardrails in this repository" and it runs the installer for the project. See
[docs/marketplaces.md](docs/marketplaces.md) for Codex and Antigravity.

## What the rules enforce

- `AGENTS.md` as the single source of truth, with thin vendor adapters that
  import it (`CLAUDE.md` carries `@AGENTS.md`, since Claude Code loads
  `CLAUDE.md` only)
- index-based progressive disclosure for memory
- approved durable plans with a status index
- active session notes and a handoff lifecycle
- staged secret-pattern blocking
- `.agents` structure lint
- commit trailers carrying the model and effort that actually did the work
- managed-file drift and unmanaged collision blocking
- hook coverage across every discovered sibling repository

No telemetry, dashboards, service names, or credentials are included.

## Parity, measured

The bundle grew out of a hand-written `.agents` layer. Rather than assert
equivalence, the harness measures it: `tests/test_parity.py` drives a scratch
consumer through real `git commit` calls, all eight secret patterns, and every
drift case, and `scripts/verify_parity.py` runs the same mutations past both
layers and reports where the verdicts differ.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/validate.py
python3 scripts/verify_parity.py --native-root <checkout-with-native-layer>
```

## Documentation

Reference docs are in Korean; this README is the English entry point.

- [User guide](docs/user-guide.md)
- [Structure and ownership](docs/architecture.md)
- [Marketplace registration](docs/marketplaces.md)
- [Maintainer release process](docs/maintainer-release.md)
- [Changelog](CHANGELOG.md)

## License

[Apache-2.0](LICENSE)
