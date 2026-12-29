"""Measure how much the .agents records cost a session, and what can be archived.

One place on purpose: the lint, `maintain.py`, and the session-start hook all
read their numbers from here, so they never disagree about what is over budget.
Nothing in this module writes to the project.

Sizes are over budget above their limit; counts are over budget at their limit.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote


INJECTION_WARN_CHARS = 8000
# Claude Code replaces a longer hook output with a short preview of it.
INJECTION_MAX_CHARS = 10000
# The most the session-start hook may append to that output, the version notice
# included. The length checks add it to what they measure, so a notice never
# pushes a session over.
NOTICE_RESERVE_CHARS = 600
# The Codex adapter registers its hook with additionalContextLimit 6000; the
# token count is an estimate, so it warns early and never blocks.
INJECTION_WARN_TOKENS = 6000 * 80 // 100
PLANS_INDEX_MAX_CHARS = 10000
ARCHIVABLE_LIMIT = 10
DANGLING_LIMIT = 1
RECORD_DAYS = 30

OK = "ok"
WARNING = "warning"
ERROR = "error"
SKIPPED = "skipped"

ACTIVE = "active"
CLOSED = "closed"
UNMARKED = "unmarked"

NO_MARKERS = "no section markers in plans/INDEX.md"
NO_INJECTION = "the bundled hook injects nothing here"

DAY = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
RECORD_FOLDERS = ("plans", "handoffs", "decisions", "memory")
NOT_RECORDS = {"README.md", "INDEX.md", "LATEST.md"}
SECTION_MARKER = re.compile(
    r"^\s*<!--\s*guardrails:plans:(active|closed)\s*-->\s*$"
)
# A table row or a list item: the line that stands for one plan in the index.
INDEX_ROW = re.compile(r"^\s*(?:\||[-*+]\s|\d+[.)]\s)")
PLAN_LINK = re.compile(r"\]\((?:\./)?([^)\s#/]+\.md)(?=[)\s#])")
# An index row may also name a plan in backticks, without linking it.
PLAN_NAME = re.compile(PLAN_LINK.pattern + r"|`(?:\./)?([^`\s/]+\.md)`")
# `plans/<name>.md` as projects write it: bare, from `.agents/`, or with leading
# `../`. A longer prefix (`other-repo/plans/x.md`, a URL) names another file.
# The boundaries are ASCII so that text in any language may touch the path.
RECORD_PATH = re.compile(
    r"(?<![A-Za-z0-9_./-])"
    r"(?P<prefix>(?:\.\.?/)*(?:\.agents/)?(?P<folder>"
    + "|".join(RECORD_FOLDERS)
    + r")/)(?P<name>(?:archive/)?[\w.-]+?\.md)"
    r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])"
)
# An inline link target or a reference definition, without its #fragment.
LINK = re.compile(
    r"(?P<open>\]\(|^\[[^\]\n]+\]:[ \t]+)(?P<target>[^)\s#<>]+)", re.MULTILINE
)


COMPACT_NOTICE = (
    "- This session was compacted: rule files and plan sections read earlier are "
    "no longer in context. Re-read .agents/memory/constraints.md before plan work "
    "or a commit, and the ## Status of the plan you are continuing."
)
ARCHIVE_ACTION = (
    "Before this session first writes .agents records, run `python3 "
    ".agents/guardrails/maintain.py --apply` and include its result in the same "
    "change."
)
INJECTION_ACTION = "Shorten .agents/memory/INDEX.md or .agents/handoffs/LATEST.md."
PLANS_INDEX_ACTION = "Shorten .agents/plans/INDEX.md."


@dataclass(frozen=True)
class Check:
    """One measurement: a table row for people, messages for lint and hook."""

    label: str
    measured: str
    limit: str
    level: str = OK
    messages: tuple[str, ...] = ()
    items: tuple[str, ...] = ()

    @property
    def over(self) -> bool:
        return self.level in (WARNING, ERROR)


def read(path: Path) -> str:
    """Return the text with its line endings intact, or "" when unreadable."""
    try:
        return path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


def git(project: Path, *arguments: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(project), "-c", "core.quotePath=false", *arguments],
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    return completed.stdout if completed.returncode == 0 else ""


def markdown_files(project: Path, folder: str = ".") -> list[Path]:
    """Every *.md file git does not ignore, except the bundle's own copies.

    Managed files are pinned by hash, so nothing may report on or rewrite them.
    """
    try:
        state = json.loads(
            read(project / ".agents" / "guardrails" / "managed-files.json")
        )
        managed = set(state.get("files", {}))
    except (ValueError, AttributeError, TypeError):
        managed = set()
    listed = git(
        project,
        "ls-files",
        "-z",
        "--cached",
        "--others",
        "--exclude-standard",
        "--",
        folder,
    )
    return [
        project / name
        for name in sorted(set(listed.split("\0")))
        if name.endswith(".md")
        and name not in managed
        and (project / name).is_file()
        and not (project / name).is_symlink()
    ]


# ---- records and their age -------------------------------------------------


def sections(lines: list[str]) -> list[str]:
    """Name the kind of plans/INDEX.md section each line sits in.

    A section runs from one `## ` heading to the next. Its marker is the first
    non-blank line under the heading; lines before any heading get "".
    """
    kinds: list[str] = []
    kind = ""
    for position, line in enumerate(lines):
        if line.startswith("## "):
            below = next((text for text in lines[position + 1 :] if text.strip()), "")
            marker = SECTION_MARKER.match(below)
            kind = marker.group(1) if marker else UNMARKED
        kinds.append(kind)
    return kinds


def named_plans(line: str) -> list[str]:
    """List the plans a line names, in order.

    A link counts on any line, a backticked file name only in an index row.
    """
    pattern = PLAN_NAME if INDEX_ROW.match(line) else PLAN_LINK
    return [match.group(match.lastindex) for match in pattern.finditer(line)]


def row_plan(line: str) -> str:
    """Return the plan an index row stands for: the first one it names."""
    names = named_plans(line) if INDEX_ROW.match(line) else []
    return names[0] if names else ""


def has_markers(index: str) -> bool:
    return bool({ACTIVE, CLOSED} & set(sections(index.splitlines())))


def plan_states(index: str) -> dict[str, str]:
    """Map each plan the index names onto ACTIVE, CLOSED, or UNMARKED.

    A plan's own row decides. A mention elsewhere, such as an active row naming the
    closed plan it follows, only counts for a plan that has no row of its own.
    """
    own: dict[str, set[str]] = {}
    mentioned: dict[str, set[str]] = {}
    lines = index.splitlines()
    for line, kind in zip(lines, sections(lines)):
        if not kind:
            continue
        for name in named_plans(line):
            mentioned.setdefault(name, set()).add(kind)
        if row_plan(line):
            own.setdefault(row_plan(line), set()).add(kind)
    states = {}
    for name, kinds in {**mentioned, **own}.items():
        if ACTIVE in kinds:
            states[name] = ACTIVE
        else:
            states[name] = CLOSED if kinds == {CLOSED} else UNMARKED
    return states


def last_commit_days(project: Path) -> dict[str, date]:
    """Map each committed plan file name to the day of its last commit."""
    days: dict[str, date] = {}
    day = date.today()
    for line in git(
        project,
        "log",
        "--no-show-signature",
        "--format=commit %ct",
        "--name-only",
        "--",
        ".agents/plans",
    ).splitlines():
        if line.startswith("commit "):
            day = date.fromtimestamp(int(line.split()[1]))
        elif line:
            folder, _, name = line.rpartition("/")
            if folder == ".agents/plans":
                days.setdefault(name, day)
    return days


def plans_untouched(project: Path, state: str) -> list[tuple[str, int]]:
    """Plans in that state with no commit for RECORD_DAYS, and their idle days.

    A plan that was never committed has no age and is never listed.
    """
    plans = project / ".agents" / "plans"
    states = plan_states(read(plans / "INDEX.md"))
    names = sorted(
        name
        for name, kind in states.items()
        if kind == state and name not in NOT_RECORDS and (plans / name).is_file()
    )
    if not names:
        return []
    days = last_commit_days(project)
    today = date.today()
    return [
        (name, (today - days[name]).days)
        for name in names
        if name in days and (today - days[name]).days > RECORD_DAYS
    ]


def latest_field(text: str, field: str) -> str:
    """Return the value of a `Field: value` line in handoffs/LATEST.md, or ""."""
    match = re.search(rf"^{field}: (.+)$", text, re.MULTILINE)
    return match.group(1).strip() if match else ""


def archivable_plans(project: Path) -> list[str]:
    """Closed plans untouched for RECORD_DAYS, except the one LATEST names."""
    latest = latest_field(read(project / ".agents" / "handoffs" / "LATEST.md"), "Plan")
    return [name for name, _ in plans_untouched(project, CLOSED) if name != latest]


def archivable_handoffs(project: Path) -> list[str]:
    """Handoffs dated more than RECORD_DAYS ago, except the one LATEST names."""
    handoffs = project / ".agents" / "handoffs"
    latest = latest_field(read(handoffs / "LATEST.md"), "File")
    today = date.today()
    names = []
    for path in sorted(handoffs.glob("2*.md")):
        day = DAY.match(path.name)
        if not day or path.name == latest:
            continue
        try:
            written = date(*(int(part) for part in day.groups()))
        except ValueError:
            continue
        if (today - written).days > RECORD_DAYS:
            names.append(path.name)
    return names


# ---- paths to records --------------------------------------------------------


def record_file(project: Path, path: Path) -> Path | None:
    """Find what a path means now: the file itself, or its archived copy."""
    if path.exists():
        return path
    archived = path.parent / "archive" / path.name
    folders = [project / ".agents" / folder for folder in RECORD_FOLDERS]
    if path.parent in folders and archived.is_file():
        return archived
    return None


def named_file(project: Path, base: Path, match: re.Match[str]) -> Path:
    """Resolve a RECORD_PATH match found in a file that lives in `base`.

    It means the project's record, unless the path as written leads to some
    other existing file, such as a `plans/` folder outside `.agents/`.
    """
    for start in (base, project):
        literal = Path(os.path.normpath(start / match.group(0)))
        if literal.is_file():
            return literal
    return project / ".agents" / match.group("folder") / match.group("name")


def link_path(base: Path, target: str) -> Path | None:
    """Resolve a relative link target, or None for a URL or absolute path."""
    if target.startswith("/") or re.match(r"[A-Za-z][A-Za-z0-9+.-]*:", target):
        return None
    return Path(os.path.normpath(base / unquote(target)))


def dangling_paths(project: Path) -> list[tuple[str, str]]:
    """List (file, record path) for each record path in .agents/ with no file.

    Session notes and templates are left out: they name files still to be
    written. So is a `YYYY-MM-DD` placeholder. Files under an archive/ folder
    are left out too: they stay as they were, so nobody would fix their paths.
    """
    agents = project / ".agents"
    record_parents = {agents / folder for folder in RECORD_FOLDERS}
    record_parents |= {parent / "archive" for parent in record_parents}
    found = []
    for path in markdown_files(project, ".agents"):
        folders = path.relative_to(agents).parts[:-1]
        if "archive" in folders or folders[:1] in {("sessions",), ("templates",)}:
            continue
        text = read(path)
        targets = {
            named_file(project, path.parent, match)
            for match in RECORD_PATH.finditer(text)
        }
        for match in LINK.finditer(text):
            target = link_path(path.parent, match.group("target"))
            if target and target.suffix == ".md" and target.parent in record_parents:
                targets.add(target)
        for target in sorted(targets):
            if "YYYY" not in target.name and not target.is_file():
                found.append(
                    (
                        path.relative_to(project).as_posix(),
                        target.relative_to(agents).as_posix(),
                    )
                )
    return found


# ---- the checks ----------------------------------------------------------------


def session_injection(project: Path) -> str:
    """Run the managed hook and return the context it injects, "" for none.

    `resume` is the source whose output never carries a budget notice, so the
    hook can call this module without the two running each other in circles.
    """
    hook = project / ".agents" / "guardrails" / "hooks" / "session-start.py"
    if not hook.is_file():
        return ""
    completed = subprocess.run(
        [sys.executable, str(hook)],
        cwd=project,
        env={
            **os.environ,
            "CLAUDE_PROJECT_DIR": str(project),
            "PYTHONIOENCODING": "utf-8",
        },
        input=json.dumps({"hook_event_name": "SessionStart", "source": "resume"}),
        check=False,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
    )
    try:
        payload = json.loads(completed.stdout)
        return payload.get("hookSpecificOutput", {}).get("additionalContext", "")
    except (ValueError, AttributeError):
        return ""


def estimated_tokens(text: str) -> int:
    """Four ASCII characters, or one other character, count as one token."""
    ascii_count = sum(1 for character in text if character.isascii())
    return (ascii_count + 3) // 4 + len(text) - ascii_count


def shorten(items: list[str], limit: int = 5) -> str:
    listed = ", ".join(items[:limit])
    more = len(items) - limit
    return f"{listed}, and {more} more" if more > 0 else listed


def injection_checks(context: str) -> list[Check]:
    """Length and estimated tokens of an injected context without a notice."""
    length_label = "session-start injection, characters"
    token_label = "session-start injection, estimated tokens"
    length_limit = f"{INJECTION_WARN_CHARS} / {INJECTION_MAX_CHARS}"
    token_limit = str(INJECTION_WARN_TOKENS)
    if not context:
        return [
            Check(length_label, NO_INJECTION, length_limit, SKIPPED),
            Check(token_label, NO_INJECTION, token_limit, SKIPPED),
        ]

    length = len(context)
    level, messages = OK, ()
    if length + NOTICE_RESERVE_CHARS > INJECTION_MAX_CHARS:
        level = ERROR
        messages = (
            f"session-start injection is {length} characters plus "
            f"{NOTICE_RESERVE_CHARS} reserved for notices, over the "
            f"{INJECTION_MAX_CHARS} Claude Code accepts — a session would get a "
            "short preview instead of the rules index; shorten memory/INDEX.md "
            "or handoffs/LATEST.md",
        )
    elif length + NOTICE_RESERVE_CHARS > INJECTION_WARN_CHARS:
        level = WARNING
        messages = (
            f"session-start injection is {length} characters plus "
            f"{NOTICE_RESERVE_CHARS} reserved for notices — over "
            f"{INJECTION_MAX_CHARS} commits are blocked; shorten memory/INDEX.md "
            "or handoffs/LATEST.md",
        )
    measured = f"{length} (+{NOTICE_RESERVE_CHARS} reserved)"
    checks = [Check(length_label, measured, length_limit, level, messages)]

    tokens = estimated_tokens(context)
    level, messages = OK, ()
    if tokens > INJECTION_WARN_TOKENS:
        level = WARNING
        messages = (
            f"session-start injection is about {tokens} tokens, over "
            f"{INJECTION_WARN_TOKENS} (80% of the Codex hook limit) — shorten "
            "memory/INDEX.md or handoffs/LATEST.md",
        )
    checks.append(Check(token_label, str(tokens), token_limit, level, messages))
    return checks


def archivable_check(project: Path) -> Check:
    plans = archivable_plans(project)
    handoffs = archivable_handoffs(project)
    total = len(plans) + len(handoffs)
    over = total >= ARCHIVABLE_LIMIT
    return Check(
        f"records to archive (over {RECORD_DAYS} days old)",
        f"{total} ({len(plans)} plans, {len(handoffs)} handoffs)",
        str(ARCHIVABLE_LIMIT),
        WARNING if over else OK,
        (
            f"{len(plans)} closed plan(s) and {len(handoffs)} handoff(s) are over "
            f"{RECORD_DAYS} days old — run: python3 "
            ".agents/guardrails/maintain.py --apply",
        )
        if over
        else (),
        tuple(
            [f"plans/{name}" for name in plans]
            + [f"handoffs/{name}" for name in handoffs]
        ),
    )


def plans_index_check(project: Path) -> Check:
    label = "plans/INDEX.md, characters"
    limit = str(PLANS_INDEX_MAX_CHARS)
    index = read(project / ".agents" / "plans" / "INDEX.md")
    if not has_markers(index):
        return Check(label, NO_MARKERS, limit, SKIPPED)
    if len(index) <= PLANS_INDEX_MAX_CHARS:
        return Check(label, str(len(index)), limit)
    return Check(
        label,
        str(len(index)),
        limit,
        WARNING,
        (
            f"plans/INDEX.md is {len(index)} characters, over "
            f"{PLANS_INDEX_MAX_CHARS} — archive closed plans or shorten their rows",
        ),
    )


def dangling_check(project: Path) -> Check:
    items = [f"{source} -> {target}" for source, target in dangling_paths(project)]
    over = len(items) >= DANGLING_LIMIT
    return Check(
        "record paths with no file",
        str(len(items)),
        str(DANGLING_LIMIT),
        WARNING if over else OK,
        (
            f"{len(items)} record path(s) in .agents/ name a file that does not "
            f"exist: {shorten(items)}",
        )
        if over
        else (),
        tuple(items),
    )


def idle_plans_check(project: Path) -> Check:
    label = f"active plans with no commit for {RECORD_DAYS} days"
    if not has_markers(read(project / ".agents" / "plans" / "INDEX.md")):
        return Check(label, NO_MARKERS, "1", SKIPPED)
    idle = plans_untouched(project, ACTIVE)
    return Check(
        label,
        str(len(idle)),
        "1",
        WARNING if idle else OK,
        tuple(
            f"plans/{name} is in progress but has had no commit for {days} days — "
            "write down who it waits on, or close it"
            for name, days in idle
        ),
        tuple(f"plans/{name} ({days} days)" for name, days in idle),
    )


def session_notice(project: Path, context: str, source: str) -> str:
    """Return the lines the session-start hook appends to `context`, or "".

    Only what a session can act on right away: paths with no file and idle plans
    are left to the lint. Never longer than NOTICE_RESERVE_CHARS.
    """
    if source == "compact":
        lines = [COMPACT_NOTICE]
    elif source in ("startup", "clear"):
        length, _ = injection_checks(context)
        over = [
            (check, action)
            for check, action in (
                (archivable_check(project), ARCHIVE_ACTION),
                (length, INJECTION_ACTION),
                (plans_index_check(project), PLANS_INDEX_ACTION),
            )
            if check.over
        ]
        if not over:
            return ""
        lines = [
            "- Over budget: "
            + "; ".join(
                f"{check.label}: {check.measured}, limit {check.limit}"
                for check, _ in over
            )
            + ".",
            "- " + " ".join(action for _, action in over),
        ]
    else:
        return ""
    return "".join(f"\n{line}" for line in lines)[:NOTICE_RESERVE_CHARS]


def measure(project: Path) -> list[Check]:
    """Run every check."""
    return [
        *injection_checks(session_injection(project)),
        archivable_check(project),
        plans_index_check(project),
        dangling_check(project),
        idle_plans_check(project),
    ]
