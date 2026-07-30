#!/usr/bin/env bash
# Enumerate every git repo this project governs: the project itself plus each
# sibling checkout beside it. Prints one absolute path per line, project root
# first, then siblings in glob (alphabetical) order.
#
# Single source of truth for the enforcement loops — install-githooks.sh, lint.py,
# and session-start.py all derive their repo list from here, so a newly cloned
# sibling repo is covered without editing a hardcoded list anywhere. A hardcoded
# list is how a sibling repo ends up accumulating commits outside the hooks.
#
# Matches only direct children, so nested vendor checkouts (.venv, node_modules)
# are ignored; `-e` not `-d` because a worktree's .git is a file.
set -euo pipefail

WS="${1:-$(cd "$(dirname "$0")/../../.." && pwd -P)}"

[ -e "$WS/.git" ] && printf '%s\n' "$WS"
for d in "$WS"/*/; do
  [ -e "${d}.git" ] || continue
  printf '%s\n' "${d%/}"
done
exit 0
