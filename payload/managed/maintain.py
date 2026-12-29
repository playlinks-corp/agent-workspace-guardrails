#!/usr/bin/env python3
"""Measure the .agents record budget, and archive what is mechanically old.

`--check` (the default) prints the measurements. `--apply` moves old closed plans
and old handoffs into their `archive/` folder, files the plans' index rows under
`plans/archive/INDEX.md`, repairs the paths that named them, and runs the lint.

It never deletes a file, edits prose, or commits, and running it twice gives the
same tree. A file changed in the last 15 minutes is left alone, because another
session may be writing it; the next run repairs whatever that leaves behind.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import quote


# The import below must not leave a __pycache__ in the consumer's tracked tree.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_budget  # noqa: E402  (same directory, not an installed package)
import version_notice  # noqa: E402

RECENT_SECONDS = 15 * 60
RECENT = "changed less than 15 minutes ago"
TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")
MONTH = re.compile(r"^## (\d{4}-\d{2})\s*$")
UNDATED = "Undated"
ARCHIVE_INTRO = (
    "# Plans Archive\n\n"
    "Closed plans, newest month first. Each file stays as it was when its plan\n"
    "closed; check newer plans and decisions before relying on one.\n"
)


class Outcome:
    """What one --apply run did, for its closing summary."""

    def __init__(self) -> None:
        self.moved: list[tuple[Path, Path]] = []
        self.rewritten: list[Path] = []
        self.skipped: list[tuple[Path, str]] = []


def is_recent(path: Path) -> bool:
    return path.is_file() and time.time() - path.stat().st_mtime < RECENT_SECONDS


def write(path: Path, text: str) -> None:
    path.write_bytes(text.encode("utf-8"))


# ---- moving records --------------------------------------------------------


def move(project: Path, source: Path, tracked: set[str], outcome: Outcome) -> None:
    """Move one record into the archive/ beside it, never over another file."""
    target = source.parent / "archive" / source.name
    if target.exists():
        outcome.skipped.append((source, "archive/ already has a file of that name"))
        return
    if is_recent(source):
        outcome.skipped.append((source, RECENT))
        return
    target.parent.mkdir(exist_ok=True)
    if source.relative_to(project).as_posix() in tracked:
        completed = subprocess.run(
            ["git", "-C", str(project), "mv", "--", str(source), str(target)],
            check=False,
            capture_output=True,
            text=True,
        )
        if completed.returncode != 0:
            outcome.skipped.append(
                (source, f"git mv failed: {completed.stderr.strip()}")
            )
            return
    else:
        source.rename(target)
    outcome.moved.append((source, target))


# ---- repairing paths -------------------------------------------------------


def repair(project: Path, text: str, before: Path, now: Path) -> str:
    """Point a file's record paths and relative links at where things are now.

    `before` is the folder the text was written for and `now` the folder it sits
    in; they differ for a record that just moved down into archive/. A path that
    still leads to its file, or that leads nowhere at all, is left as written.
    """

    def link(match: re.Match[str]) -> str:
        written = match.group("target")
        target = record_budget.link_path(before, written)
        found = record_budget.record_file(project, target) if target else None
        if found is None or (found == target and before == now):
            return match.group(0)
        relative = Path(os.path.relpath(found, now)).as_posix()
        if "%" in written:
            relative = quote(relative)
        if written.endswith("/"):
            relative += "/"
        return match.group("open") + relative

    def path(match: re.Match[str]) -> str:
        target = record_budget.named_file(project, before, match)
        found = record_budget.record_file(project, target)
        if found is None or found == target:
            return match.group(0)
        return f"{match.group('prefix')}archive/{match.group('name')}"

    return record_budget.RECORD_PATH.sub(path, record_budget.LINK.sub(link, text))


def repair_files(project: Path, outcome: Outcome) -> None:
    origin = {target: source.parent for source, target in outcome.moved}
    for path in sorted({*record_budget.markdown_files(project), *origin}):
        text = record_budget.read(path)
        fixed = repair(project, text, origin.get(path, path.parent), path.parent)
        if fixed == text:
            continue
        if is_recent(path):
            outcome.skipped.append((path, RECENT))
            continue
        write(path, fixed)
        outcome.rewritten.append(path)


# ---- moving index rows -----------------------------------------------------


def split_index(plans: Path, index: str) -> tuple[str, list[tuple[str, str, str]]]:
    """Take the rows of archived plans out of the closed sections.

    Returns the remaining index and one (plan, table header, row) per row taken;
    the header is "" for a list item, which keeps its indented continuation
    lines. A row stays when it is the only line naming some plan still in plans/.
    """
    lines = index.splitlines(keepends=True)
    kinds = record_budget.sections(lines)
    kept: list[str] = []
    taken: list[tuple[str, str, str]] = []
    header = ""
    position = 0
    while position < len(lines):
        line = lines[position]
        end = position + 1
        in_table = line.lstrip().startswith("|")
        if not in_table:
            header = ""
        elif not header and end < len(lines) and TABLE_RULE.match(lines[end]):
            header = line + lines[end]
            kept += lines[position : end + 1]
            position = end + 1
            continue
        name = record_budget.row_plan(line)
        archived = (
            name
            and not (plans / name).exists()
            and (plans / "archive" / name).is_file()
        )
        if not archived or kinds[position] != record_budget.CLOSED:
            kept.append(line)
            position = end
            continue
        indent = len(line) - len(line.lstrip())
        while not in_table and end < len(lines):
            following = lines[end]
            if len(following) - len(following.lstrip()) <= indent:
                break
            if not following.strip():
                break
            end += 1
        row = "".join(lines[position:end])
        rest = "".join(kept + lines[end:])
        if any(
            (plans / other).is_file() and other not in rest
            for other in record_budget.named_plans(row)
        ):
            kept.append(line)
            position += 1
            continue
        taken.append((name, header, row))
        position = end
    return "".join(kept), taken


def month_of(name: str) -> str:
    day = record_budget.DAY.match(name)
    return f"{day.group(1)}-{day.group(2)}" if day else UNDATED


def month_section(lines: list[str], month: str) -> tuple[int, int]:
    """Return the line span under `## <month>`, adding the heading if missing.

    Months run newest first, with the undated plans last.
    """
    heading = f"## {month}"
    if heading not in lines:
        at = len(lines)
        for position, line in enumerate(lines):
            found = MONTH.match(line)
            older = found and month != UNDATED and found.group(1) < month
            if older or (line == f"## {UNDATED}"):
                at = position
                break
        if at and lines[at - 1].strip():
            lines.insert(at, "")
            at += 1
        lines[at:at] = [heading, ""]
    start = lines.index(heading) + 1
    end = start
    while end < len(lines) and not lines[end].startswith("## "):
        end += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    return start, end


def file_row(archive: str, name: str, header: str, row: str) -> str:
    """Add one row under its month, below the same table header if present."""
    lines = archive.splitlines()
    start, end = month_section(lines, month_of(name))
    added = row.splitlines()
    head = header.splitlines()
    if not head:
        joins_list = end > start and not lines[end - 1].lstrip().startswith("|")
        lines[end:end] = added if joins_list else ["", *added]
    elif head[0] in lines[start:end]:
        at = lines.index(head[0], start)
        while at < end and lines[at].lstrip().startswith("|"):
            at += 1
        lines[at:at] = added
    else:
        lines[end:end] = ["", *head, *added]
    newline = "\r\n" if "\r\n" in archive else "\n"
    return newline.join(lines).rstrip() + newline


def archive_index_rows(project: Path, outcome: Outcome) -> None:
    """Bring both plan indexes in line with the plans now in archive/."""
    plans = project / ".agents" / "plans"
    index_path = plans / "INDEX.md"
    archive_path = plans / "archive" / "INDEX.md"
    index = record_budget.read(index_path)
    if not index:
        return
    kept, taken = split_index(plans, index)
    kept = repair(project, kept, plans, plans)
    archive = before = record_budget.read(archive_path)
    for name, header, row in taken:
        row = repair(project, row, plans, plans / "archive")
        archive = file_row(archive or ARCHIVE_INTRO, name, header, row)
    named = {
        name
        for line in archive.splitlines()
        for name in record_budget.named_plans(line)
    }
    for source, _ in outcome.moved:
        if source.parent == plans and source.name not in named:
            row = f"- [{source.stem}]({source.name})"
            archive = file_row(archive or ARCHIVE_INTRO, source.name, "", row)
    # The archive first: an interrupted run may repeat a row but never lose one.
    for path, old, new in ((archive_path, before, archive), (index_path, index, kept)):
        if new != old:
            write(path, new)
            outcome.rewritten.append(path)


# ---- commands --------------------------------------------------------------


def print_table(checks: list[record_budget.Check]) -> None:
    rows = [("Check", "Measured", "Limit", "Result")] + [
        (check.label, check.measured, check.limit, check.level) for check in checks
    ]
    widths = [max(len(row[column]) for row in rows) for column in range(4)]
    for number, row in enumerate(rows):
        print("  ".join(cell.ljust(width) for cell, width in zip(row, widths)).rstrip())
        if number == 0:
            print("  ".join("-" * width for width in widths))
    for check in checks:
        if check.items:
            print(f"\n{check.label}:")
            for item in check.items:
                print(f"  {item}")


def apply(project: Path) -> Outcome:
    outcome = Outcome()
    agents = project / ".agents"
    plans = agents / "plans"
    tracked = set(
        record_budget.git(
            project, "ls-files", "-z", "--", ".agents/plans", ".agents/handoffs"
        ).split("\0")
    )
    for name in record_budget.archivable_handoffs(project):
        move(project, agents / "handoffs" / name, tracked, outcome)

    # A plan and its index row move together, so a busy index holds back both.
    busy = [
        path
        for path in (plans / "INDEX.md", plans / "archive" / "INDEX.md")
        if is_recent(path)
    ]
    for name in record_budget.archivable_plans(project):
        if busy:
            outcome.skipped.append(
                (plans / name, f"plans index {RECENT}, so its row cannot move")
            )
        else:
            move(project, plans / name, tracked, outcome)
    if not busy:
        archive_index_rows(project, outcome)
    repair_files(project, outcome)
    return outcome


def print_outcome(project: Path, outcome: Outcome) -> None:
    def shown(path: Path) -> str:
        return path.relative_to(project).as_posix()

    print(f"moved {len(outcome.moved)} record(s)")
    for source, target in outcome.moved:
        print(f"  {shown(source)} -> {shown(target)}")
    print(f"updated {len(outcome.rewritten)} file(s)")
    for path in outcome.rewritten:
        print(f"  {shown(path)}")
    print(f"skipped {len(outcome.skipped)} file(s)")
    for path, reason in outcome.skipped:
        print(f"  {shown(path)}: {reason}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project", default=".")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check", action="store_true", help="print the measurements (default)"
    )
    mode.add_argument(
        "--apply", action="store_true", help="archive old records, then run the lint"
    )
    args = parser.parse_args()
    project = Path(args.project).resolve()
    if not (project / ".agents").is_dir():
        print(f"guardrails-maintain: no .agents/ in {project}", file=sys.stderr)
        return 2
    if not args.apply:
        print_table(
            [*record_budget.measure(project), version_notice.version_check(project)]
        )
        return 0
    print_outcome(project, apply(project))
    sys.stdout.flush()
    lint = Path(__file__).resolve().parent / "lint.py"
    return subprocess.run(
        [sys.executable, str(lint), "--project", str(project)], check=False
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
