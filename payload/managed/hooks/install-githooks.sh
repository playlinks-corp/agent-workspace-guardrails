#!/usr/bin/env bash
# Install this project's git hooks (.githooks/) into every local repo clone — the
# project itself and every sibling checkout, discovered via list-repos.sh (no
# hardcoded repo list). Idempotent; re-run after cloning a new sibling repo.
# guardrails-lint FAILS in multi-repo mode while a discovered repo is missing them.
#
# This is the explicit remediation tool, so it does replace a differing
# core.hooksPath and says so. The installer never replaces one on its own.
set -euo pipefail
WS="$(cd "$(dirname "$0")/../../.." && pwd -P)"
HOOKS_DIR="$WS/.githooks"

[ -d "$HOOKS_DIR" ] || { echo "missing $HOOKS_DIR" >&2; exit 1; }
chmod +x "$HOOKS_DIR"/*

while IFS= read -r repo; do
  [ -n "$repo" ] || continue
  prev="$(git -C "$repo" config core.hooksPath 2>/dev/null || true)"
  git -C "$repo" config core.hooksPath "$HOOKS_DIR"
  case "$prev" in
    "$HOOKS_DIR") echo "already ok: $(basename "$repo")" ;;
    "")           echo "installed:  $(basename "$repo") -> core.hooksPath=$HOOKS_DIR" ;;
    *)            echo "REPLACED:   $(basename "$repo") had core.hooksPath=$prev -> $HOOKS_DIR" ;;
  esac
done < <(bash "$WS/.agents/guardrails/hooks/list-repos.sh" "$WS")

echo "done. Verify: bash .agents/guardrails/hooks/list-repos.sh | while read r; do \\"
echo "  printf '%-18s %s\\n' \"\$(basename \$r)\" \"\$(git -C \$r config core.hooksPath || echo NOT SET)\"; done"
