#!/usr/bin/env python3
"""The prose surfaces that must name the current release, in one place.

`set_version.py` kept `VERSION` and the three plugin manifests in sync, and
`validate.py` checked exactly those four. Nothing covered the docs, so 0.2.2
shipped with `README.md` still announcing `v0.2.1` and `docs/user-guide.md` still
telling people to `git clone --branch v0.2.1` — pointing every reader of a
bug-fix release at the release that had the bug.

Only patterns that *resolve to a downloadable or checkout-able release* belong
here. Illustrative command examples deliberately do not match: `install.sh
--version 0.2.0` and `set_version.py 0.2.0` are teaching the flag, not naming the
current release, and rewriting them every bump would be noise.

Import from both scripts so the fixer and the checker can never disagree.
"""

from __future__ import annotations

from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]

# Prose files that carry release pointers. CHANGELOG.md is excluded on purpose:
# its old version headings are history and must never be rewritten.
DOCS: tuple[str, ...] = (
    "README.md",
    "docs/user-guide.md",
    "docs/marketplaces.md",
    "docs/maintainer-release.md",
)

_V = r"(\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?)"

# Each pattern has exactly one group: the version that must be current.
PATTERNS: tuple[re.Pattern[str], ...] = (
    # Release assets: agent-workspace-guardrails-0.2.2.{pyz,tar.gz,sha256}
    re.compile(rf"agent-workspace-guardrails-{_V}\.(?:pyz|tar\.gz|sha256)"),
    # Checkout directory: agent-workspace-guardrails-v0.2.2
    re.compile(rf"agent-workspace-guardrails-v{_V}"),
    re.compile(rf"Current release: `v{_V}`"),
    re.compile(rf"--branch v{_V}"),
    re.compile(rf"--ref v{_V}"),
    re.compile(rf"release download v{_V}"),
    re.compile(rf"push github v{_V}"),
    re.compile(rf"download/v{_V}/"),
)


def find_stale(version: str, root: Path = ROOT) -> list[tuple[str, int, str]]:
    """Return (relative path, 1-based line, matched text) for every stale pointer."""
    stale: list[tuple[str, int, str]] = []
    for relative in DOCS:
        path = root / relative
        if not path.exists():
            stale.append((relative, 0, "missing file"))
            continue
        for number, line in enumerate(
            path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            for pattern in PATTERNS:
                for match in pattern.finditer(line):
                    if match.group(1) != version:
                        stale.append((relative, number, match.group(0)))
    return stale


def rewrite(version: str, root: Path = ROOT) -> list[str]:
    """Point every release pointer at `version`. Returns the files changed."""
    changed: list[str] = []
    for relative in DOCS:
        path = root / relative
        if not path.exists():
            continue
        original = path.read_text(encoding="utf-8")
        updated = original
        for pattern in PATTERNS:
            # Rebuild each match with the group replaced, so surrounding text and
            # the pattern's own literals are preserved exactly.
            def substitute(match: re.Match[str]) -> str:
                start, end = match.span(1)
                return match.group(0)[: start - match.start()] + version + match.group(
                    0
                )[end - match.start() :]

            updated = pattern.sub(substitute, updated)
        if updated != original:
            path.write_text(updated, encoding="utf-8")
            changed.append(relative)
    return changed


if __name__ == "__main__":
    current = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    problems = find_stale(current)
    for relative, number, found in problems:
        print(f"{relative}:{number}: {found} != {current}")
    raise SystemExit(1 if problems else 0)
