#!/usr/bin/env python3
"""Inject strict context on Antigravity's first model invocation."""

from __future__ import annotations

import json
from pathlib import Path
import sys


def main() -> int:
    try:
        event = json.load(sys.stdin)
    except (json.JSONDecodeError, OSError):
        event = {}

    if event.get("invocationNum", 0) != 0:
        print("{}")
        return 0

    roots = event.get("workspacePaths") or []
    root = Path(roots[0]).resolve() if roots else Path.cwd().resolve()
    index_path = root / ".agents" / "memory" / "INDEX.md"
    handoff_path = root / ".agents" / "handoffs" / "LATEST.md"
    rules_path = (
        root
        / ".agents"
        / "plugins"
        / "agent-workspace-guardrails"
        / "rules"
        / "portable-strict.md"
    )

    chunks = []
    for label, path in (
        ("Portable rules", rules_path),
        ("Rules index", index_path),
        ("Latest handoff", handoff_path),
    ):
        if path.is_file():
            chunks.append(
                f"## {label}\n\n{path.read_text(encoding='utf-8').rstrip()}"
            )

    message = "<workspace-guardrails-context>\n" + "\n\n".join(chunks)
    message += "\n</workspace-guardrails-context>"
    print(
        json.dumps(
            {"injectSteps": [{"ephemeralMessage": message}]},
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
