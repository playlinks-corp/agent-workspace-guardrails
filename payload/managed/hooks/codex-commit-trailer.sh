#!/usr/bin/env bash
set -euo pipefail

transcript="${CODEX_TRANSCRIPT_PATH:-}"
if [ -z "$transcript" ]; then
  if [ -z "${CODEX_THREAD_ID:-}" ]; then
    echo "codex-commit-trailer: CODEX_THREAD_ID is unavailable" >&2
    exit 1
  fi
  codex_state="${CODEX_HOME:-${HOME}/.codex}"
  for sessions_dir in "$codex_state/sessions" "$codex_state/archived_sessions"; do
    [ -d "$sessions_dir" ] || continue
    transcript="$(find "$sessions_dir" -type f \
      -name "rollout-*-${CODEX_THREAD_ID}.jsonl" -print -quit 2>/dev/null || true)"
    [ -n "$transcript" ] && break
  done
fi

if [ -z "$transcript" ] || [ ! -f "$transcript" ]; then
  echo "codex-commit-trailer: active Codex rollout was not found" >&2
  exit 1
fi

python3 -c '
import json, sys
last = None
with open(sys.argv[1], encoding="utf-8") as rollout:
    for raw in rollout:
        try:
            event = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if event.get("type") != "turn_context":
            continue
        payload = event.get("payload") or {}
        if payload.get("model") and payload.get("effort"):
            last = (str(payload["model"]), str(payload["effort"]))
if last is None:
    print("codex-commit-trailer: rollout has no model/effort turn_context", file=sys.stderr)
    raise SystemExit(1)
model_slug, effort_slug = last
parts = model_slug.split("-")
if parts and parts[0].lower() == "gpt":
    model = "-".join(["GPT"] + [p if i == 1 else p.title() for i, p in enumerate(parts[1:], 1)])
else:
    model = model_slug
effort = {
    "minimal": "Minimal", "low": "Low", "medium": "Medium",
    "high": "High", "xhigh": "Extra High", "max": "Max",
}.get(effort_slug.lower(), effort_slug.replace("_", " ").title())
print(f"Co-Authored-By: Codex {model}({effort})")
' "$transcript"
