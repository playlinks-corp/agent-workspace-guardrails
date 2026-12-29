#!/usr/bin/env python3
"""Render indexed project rules for Claude and Codex SessionStart hooks.

Stays silent when the project keeps its own `.agents/hooks/session-start.sh`,
so an adopted project injects the rules index exactly once per session.

A new session that finds the records over budget, and a compacted one, get up to
two more lines from `record_budget.py`. A new session may also get one line from
`version_notice.py` about a newer version of this bundle. Both parts are bounded in
time and may fail in any way: the session then gets the same context without them.
"""

from __future__ import annotations

import importlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import ModuleType
from typing import Callable


# The hook is registered with a 10 second timeout, and running into it would
# cost the session its rules index.
STDIN_SECONDS = 1
NOTICE_SECONDS = 4


def bounded(work: Callable[[], str], seconds: float, fallback: str) -> str:
    """Return work(), or the fallback when it fails or takes too long."""
    results: list[str] = []

    def attempt() -> None:
        try:
            results.append(work())
        except BaseException:  # even a SystemExit from the imported module
            pass

    thread = threading.Thread(target=attempt, daemon=True)
    thread.start()
    thread.join(seconds)
    return results[0] if results else fallback


def read_source() -> str:
    """Read `source` from the hook event on stdin.

    Stops at the first complete JSON value, in case the caller leaves stdin
    open. os.read, because a thread still blocked in sys.stdin would hold its
    lock and abort the interpreter at exit.
    """
    received = b""
    while chunk := os.read(0, 65536):
        received += chunk
        try:
            event = json.loads(received)
        except ValueError:
            continue
        source = event.get("source")
        return source if source and isinstance(source, str) else "startup"
    return "startup"


def session_source() -> str:
    if sys.stdin is None or sys.stdin.isatty():
        return "startup"
    return bounded(read_source, STDIN_SECONDS, "startup")


def managed_module(name: str) -> ModuleType:
    # The import must not leave a __pycache__ in the consumer's tracked tree.
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    return importlib.import_module(name)


def notices(root: Path, context: str, source: str) -> str:
    """Return the lines to append; the two parts share NOTICE_SECONDS.

    One after the other, so a version notice that fails or hangs cannot take the
    budget lines with it.
    """
    deadline = time.monotonic() + NOTICE_SECONDS

    def budget() -> str:
        module = managed_module("record_budget")
        return module.session_notice(root, context, source)

    lines = bounded(budget, NOTICE_SECONDS, "")

    def version() -> str:
        room = managed_module("record_budget").NOTICE_RESERVE_CHARS - len(lines)
        return managed_module("version_notice").session_notice(root, source, room)

    return lines + bounded(version, max(0, deadline - time.monotonic()), "")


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
    source = session_source()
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
    )
    closing = "\n</workspace-guardrails-context>"
    notice = notices(root, context + closing, source)
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": context + notice + closing,
                }
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
