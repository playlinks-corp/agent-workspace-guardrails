#!/usr/bin/env bash
set -euo pipefail
exec python3 "${CLAUDE_PLUGIN_ROOT}/hooks/session-start.py"
