#!/usr/bin/env python3
"""Render Claude/Codex SessionStart context from a cached plugin.

Defers to a project's own `.agents/hooks/session-start.sh` before the managed
hook, so a project that already injects its rules index is never doubled.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys


def project_root() -> Path:
    configured = os.environ.get("CLAUDE_PROJECT_DIR")
    if configured:
        return Path(configured).resolve()
    completed = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode == 0 and completed.stdout.strip():
        return Path(completed.stdout.strip()).resolve()
    return Path.cwd().resolve()


def main() -> int:
    root = project_root()
    legacy = root / ".agents" / "hooks" / "session-start.sh"
    if legacy.is_file():
        print("{}")
        return 0

    managed = root / ".agents" / "guardrails" / "hooks" / "session-start.py"
    if managed.is_file() and managed.resolve() != Path(__file__).resolve():
        return subprocess.run([sys.executable, str(managed)], check=False).returncode

    plugin_root = Path(
        os.environ.get("CLAUDE_PLUGIN_ROOT")
        or os.environ.get("PLUGIN_ROOT")
        or Path(__file__).resolve().parents[1]
    )
    rules = (plugin_root / "rules" / "portable-strict.md").read_text(
        encoding="utf-8"
    )
    payload = {
        "hookSpecificOutput": {
            "hookEventName": "SessionStart",
            "additionalContext": (
                "<workspace-guardrails-context>\n"
                + rules.rstrip()
                + "\n</workspace-guardrails-context>"
            ),
        }
    }
    print(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
