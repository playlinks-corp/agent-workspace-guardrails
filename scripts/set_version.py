#!/usr/bin/env python3
"""Update every release-version surface consistently."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_pointers  # noqa: E402  (same directory, not an installed package)


ROOT = Path(__file__).resolve().parents[1]
VERSIONED_JSON = (
    ROOT / ".claude-plugin" / "marketplace.json",
    ROOT
    / "plugins"
    / "agent-workspace-guardrails"
    / ".claude-plugin"
    / "plugin.json",
    ROOT
    / "plugins"
    / "agent-workspace-guardrails"
    / ".codex-plugin"
    / "plugin.json",
)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("version")
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", args.version):
        parser.error("version must be SemVer, for example 1.2.3")

    (ROOT / "VERSION").write_text(args.version + "\n", encoding="utf-8")
    for path in VERSIONED_JSON:
        value = json.loads(path.read_text(encoding="utf-8"))
        value["version"] = args.version
        if path.name == "marketplace.json":
            for plugin in value.get("plugins", []):
                if plugin.get("name") == "agent-workspace-guardrails":
                    plugin["version"] = args.version
        path.write_text(
            json.dumps(value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    # Prose pointers too. Leaving these behind is how 0.2.2 was published with a
    # README still announcing v0.2.1 and an install guide still checking out the
    # release that carried the bug being fixed.
    docs = release_pointers.rewrite(args.version, ROOT)
    print(f"updated release surfaces to {args.version}")
    if docs:
        print("  release pointers rewritten in: " + ", ".join(docs))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
