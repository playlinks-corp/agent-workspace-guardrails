#!/usr/bin/env python3
"""Render indexed project rules for Claude and Codex SessionStart hooks.

Stays silent when the project keeps its own `.agents/hooks/session-start.sh`,
so an adopted project injects the rules index exactly once per session.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess


def root_dir() -> Path:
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


def read_or(path: Path, fallback: str) -> str:
    try:
        return path.read_text(encoding="utf-8").rstrip()
    except OSError:
        return fallback


def unprotected_warning(root: Path) -> str:
    """Name sibling repos whose commits bypass the hooks, in multi-repo mode.

    Single-repo output stays byte-identical: this returns an empty string unless
    the project opted into governing its siblings.
    """
    try:
        state = json.loads(
            (root / ".agents" / "guardrails" / "managed-files.json").read_text(
                encoding="utf-8"
            )
        )
    except (OSError, ValueError):
        return ""
    if not isinstance(state, dict) or state.get("workspaceMode") != "multi-repo":
        return ""

    expected = str(root / ".githooks")
    unprotected = []
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not (child / ".git").exists():
            continue
        configured = subprocess.run(
            ["git", "-C", str(child), "config", "core.hooksPath"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if configured != expected:
            unprotected.append(child.name)
    if not unprotected:
        return ""
    return (
        "\n- WARNING: commits in "
        + ", ".join(unprotected)
        + " bypass the trailer and secret checks. Run: bash "
        ".agents/guardrails/hooks/install-githooks.sh"
    )


def main() -> int:
    root = root_dir()
    if (root / ".agents" / "hooks" / "session-start.sh").is_file():
        print("{}")
        return 0

    index = read_or(
        root / ".agents" / "memory" / "INDEX.md",
        "ERROR: .agents/memory/INDEX.md is missing.",
    )
    latest = read_or(
        root / ".agents" / "handoffs" / "LATEST.md",
        "ERROR: .agents/handoffs/LATEST.md is missing.",
    )
    active_dir = root / ".agents" / "sessions" / "active"
    active = []
    if active_dir.is_dir():
        active = sorted(
            path.name
            for path in active_dir.iterdir()
            if path.is_file() and path.name != ".gitkeep"
        )

    context = (
        "<workspace-guardrails-context>\n"
        + index
        + "\n\n## Live project state\n\n"
        + f"- Active session notes: {', '.join(active) if active else 'none'}\n"
        + "- "
        + latest.replace("\n", "\n  ")
        + unprotected_warning(root)
        + "\n</workspace-guardrails-context>"
    )
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": context,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
