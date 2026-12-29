#!/usr/bin/env python3
"""Mechanical validation for the portable .agents workflow.

Each check is a function so a failure names one rule. Hard errors (E*) fail the
run and block a commit; warnings (W*) are printed and do not.
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
import json
from pathlib import Path
import re
import subprocess
import sys


# The import below must not leave a __pycache__ in the consumer's tracked tree.
sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
import record_budget  # noqa: E402  (same directory, not an installed package)
import version_notice  # noqa: E402

DAY = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
SESSION_SOURCES = ("startup", "resume", "clear", "compact")
# A Claude Code `@path` import line pointing at the canonical rules file.
ADAPTER_IMPORT = re.compile(r"^@(\./)?AGENTS\.md\s*$", re.MULTILINE)


class Report:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.warnings: list[str] = []

    def error(self, message: str) -> None:
        self.errors.append(message)

    def warn(self, message: str) -> None:
        self.warnings.append(message)


def read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


def state_of(project: Path) -> dict:
    try:
        value = json.loads(
            (
                project / ".agents" / "guardrails" / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
    except (OSError, json.JSONDecodeError):
        return {}
    return value if isinstance(value, dict) else {}


def git_config(repo: Path, key: str) -> str:
    completed = subprocess.run(
        ["git", "-C", str(repo), "config", key],
        check=False,
        capture_output=True,
        text=True,
    )
    return completed.stdout.strip()


def same_path(configured: str, base: Path, expected: Path) -> bool:
    """Compare hook paths by target, not spelling.

    A shell helper reports the logical path while Python resolves the physical
    one, so a project reached through a symlink would otherwise never satisfy
    this check no matter how often the remediation script runs.
    """
    candidate = Path(configured).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    try:
        return candidate.resolve() == expected.resolve()
    except OSError:
        return False


def discovered_repos(project: Path) -> list[Path]:
    """Mirror list-repos.sh: the project plus every direct child holding .git."""
    repos = []
    if (project / ".git").exists():
        repos.append(project)
    for child in sorted(project.iterdir()):
        if child.is_dir() and (child / ".git").exists():
            repos.append(child)
    return repos


def check_memory_index(project: Path, report: Report) -> None:
    """E1: the index covers the corpus, and every entry it names exists."""
    agents = project / ".agents"
    index = agents / "memory" / "INDEX.md"
    text = read(index)
    if not text:
        report.error(".agents/memory/INDEX.md is missing or empty")
        return
    for folder, exclusions in (
        ("memory", {"README.md", "INDEX.md"}),
        ("decisions", {"README.md"}),
    ):
        directory = agents / folder
        if not directory.is_dir():
            continue
        for path in sorted(directory.glob("*.md")):
            if path.name in exclusions:
                continue
            if f"{folder}/{path.name}" not in text:
                report.error(f"memory/INDEX.md missing {folder}/{path.name}")
    for reference in sorted(
        set(re.findall(r"(?:memory|decisions)/[A-Za-z0-9._-]+\.md", text))
    ):
        name = Path(reference).name
        if (agents / reference).is_file():
            continue
        if (agents / "memory" / "archive" / name).is_file():
            continue
        report.error(f"memory/INDEX.md references missing file: {reference}")


def check_plans(project: Path, report: Report) -> None:
    """E2: every plan carries ## Status and appears in the plans index."""
    plans = project / ".agents" / "plans"
    index_text = read(plans / "INDEX.md")
    if not index_text:
        report.error(".agents/plans/INDEX.md is missing or empty")
    if not plans.is_dir():
        return
    for path in sorted(plans.glob("*.md")):
        if path.name in {"README.md", "INDEX.md"}:
            continue
        if not re.search(r"^## Status\s*$", read(path), re.MULTILINE):
            report.error(f"plans/{path.name} has no ## Status")
        if index_text and path.name not in index_text:
            report.error(f"plans/INDEX.md missing {path.name}")


def check_latest_handoff(project: Path, report: Report) -> None:
    """E3: LATEST points at the newest handoff day, or at a plan updated since.

    `File:` names a handoff. `Plan:` with `Updated:` names a plan whose Status
    carries the outcome instead; it is read only when there is no `File:`.

    Day granularity on purpose: same-day handoffs carry no filename-derivable
    order, and ranking them lexicographically pushes sessions into renaming
    files just to satisfy the check.
    """
    handoffs = project / ".agents" / "handoffs"
    latest = handoffs / "LATEST.md"
    if not latest.is_file():
        report.error(".agents/handoffs/LATEST.md is missing")
        return
    text = read(latest)
    target = record_budget.latest_field(text, "File")
    plan = record_budget.latest_field(text, "Plan")
    if target:
        if not (handoffs / target).is_file():
            report.error(f"handoffs/LATEST.md File: target {target!r} does not exist")
            return
        target_day = DAY.match(target)
        covered = target_day.group(0) if target_day else ""
    elif plan:
        if (
            Path(plan).name != plan
            or plan in record_budget.NOT_RECORDS
            or not (project / ".agents" / "plans" / plan).is_file()
        ):
            report.error(
                f"handoffs/LATEST.md Plan: target {plan!r} is not a plan in plans/"
            )
            return
        target = plan
        covered = record_budget.latest_field(text, "Updated")
        try:
            valid = date.fromisoformat(covered).isoformat() == covered
        except ValueError:
            valid = False
        if not valid:
            report.error(
                "handoffs/LATEST.md names a plan, so it needs an "
                f"`Updated: YYYY-MM-DD` line, got {covered!r}"
            )
            return
    else:
        report.error("handoffs/LATEST.md has neither a File: nor a Plan: line")
        return
    days = sorted(
        found.group(0)
        for path in handoffs.glob("2*.md")
        if (found := DAY.match(path.name))
    )
    if not days:
        return
    if covered and covered < days[-1]:
        newer = sorted(path.name for path in handoffs.glob(f"{days[-1]}*.md"))
        report.error(
            f"handoffs/LATEST.md points at {target} but newer handoff(s) exist "
            f"from {days[-1]}: {', '.join(newer)}"
        )


def check_trailer_enforcement(project: Path, report: Report) -> None:
    """E4/E5: the commit-msg hook defers to the helper, and the suite passes."""
    agents = project / ".agents"
    helper = agents / "guardrails" / "hooks" / "codex-commit-trailer.sh"
    hook = project / ".githooks" / "commit-msg"
    if not helper.is_file():
        report.error("guardrails/hooks/codex-commit-trailer.sh is missing")
    hook_text = read(hook)
    if not hook_text:
        report.error(".githooks/commit-msg is missing")
    elif "codex-commit-trailer.sh" not in hook_text:
        report.error(
            ".githooks/commit-msg does not enforce the active Codex identity"
        )

    suite = agents / "guardrails" / "tests" / "commit-trailer.py"
    if not suite.is_file():
        report.error("guardrails/tests/commit-trailer.py is missing")
        return
    if not hook_text or not helper.is_file():
        return
    if not hook.stat().st_mode & 0o111 or not helper.stat().st_mode & 0o111:
        # W1 already reports the missing executable bit; running the suite here
        # would only restate it as a confusing trailer regression.
        return
    completed = subprocess.run(
        [sys.executable, str(suite), "--project", str(project)],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        detail = (completed.stdout + completed.stderr).strip()
        report.error(f"Codex commit-trailer regression failed: {detail}")


def check_codex_hook(project: Path, report: Report) -> None:
    """E6: the Codex adapter injects a session hook for every session source.

    Parsed, not substring-matched: a matcher narrowed to `startup` silently
    drops rules from resumed and compacted sessions.
    """
    path = project / ".codex" / "hooks.json"
    if not path.is_file():
        report.error(".codex/hooks.json is missing")
        return
    try:
        config = json.loads(read(path))
    except json.JSONDecodeError as exc:
        report.error(f".codex/hooks.json is not valid JSON: {exc}")
        return
    if not isinstance(config, dict):
        report.error(".codex/hooks.json must be a JSON object")
        return
    groups = config.get("hooks", {}).get("SessionStart", [])
    for group in groups if isinstance(groups, list) else []:
        if not isinstance(group, dict):
            continue
        matcher = group.get("matcher", "")
        try:
            covers_all = matcher in ("", "*") or all(
                re.search(matcher, source) for source in SESSION_SOURCES
            )
        except re.error:
            covers_all = False
        if not covers_all:
            continue
        for hook in group.get("hooks", []):
            if not isinstance(hook, dict) or hook.get("type") != "command":
                continue
            command = hook.get("command", "")
            if (
                ".agents/guardrails/hooks/session-start.py" in command
                or ".agents/hooks/session-start.sh" in command
            ):
                return
    report.error(
        ".codex/hooks.json must inject a session-start hook for "
        + "/".join(SESSION_SOURCES)
    )


def check_adapters(project: Path, report: Report) -> None:
    """E7/W8: adapters stay thin, and the Claude one actually imports the rules.

    W8 is a warning, not an error: a custom pointer file is project-owned and
    still valid, it just leaves Claude Code without the rules unless the agent
    follows the pointer by hand.
    """
    claude = project / "CLAUDE.md"
    if not claude.exists():
        report.error("CLAUDE.md adapter is missing")
    elif not claude.is_symlink():
        size = claude.stat().st_size
        if size > 200:
            report.error(
                f"CLAUDE.md is a {size}B regular file — adapters must be a "
                "symlink or <=200B pointer (drift)"
            )
        elif not ADAPTER_IMPORT.search(read(claude)):
            report.warn(
                "CLAUDE.md does not import AGENTS.md — Claude Code loads "
                "CLAUDE.md only and never AGENTS.md on its own; add an "
                "`@AGENTS.md` line or make CLAUDE.md a symlink to AGENTS.md"
            )
    gemini = project / "GEMINI.md"
    if gemini.is_file() and gemini.stat().st_size > 500:
        report.error(
            f"GEMINI.md grew to {gemini.stat().st_size}B — keep it a thin "
            "adapter that imports AGENTS.md"
        )


def check_git_hooks_path(project: Path, report: Report) -> None:
    """E8: this repo routes commits through the guardrails hooks."""
    state = state_of(project)
    mode = state.get("gitConfigMode", "")
    mode = mode if isinstance(mode, str) else ""
    configured = git_config(project, "core.hooksPath")
    expected = project / ".githooks"
    allowed = {".githooks", str(expected)}
    if mode.startswith("compatible-existing:"):
        allowed.add(mode.partition(":")[2])
    resolved = Path(configured).expanduser() if configured else None
    if resolved is not None and not resolved.is_absolute():
        resolved = project / resolved
    points_at_project = (
        mode == "compatible-project-.githooks"
        and resolved is not None
        and resolved.resolve() == expected.resolve()
    )
    if configured not in allowed and not points_at_project:
        report.error("core.hooksPath does not point to project .githooks")


def check_workspace_coverage(project: Path, report: Report) -> None:
    """E9/W7: in multi-repo mode every sibling repo must route through .githooks.

    A hard error, not a warning: a warning is what lets a sibling repo
    accumulate commits outside the trailer and secret checks.
    """
    state = state_of(project)
    multi_repo = state.get("workspaceMode") == "multi-repo"
    repos = discovered_repos(project)
    siblings = [repo for repo in repos if repo != project]
    if not multi_repo:
        if siblings:
            report.warn(
                f"{len(siblings)} sibling repo(s) sit beside this project but "
                "workspaceMode is single-repo, so their commits are not checked: "
                + ", ".join(repo.name for repo in siblings)
                + " — reinstall with --workspace-mode multi-repo to govern them"
            )
        return
    expected = project / ".githooks"
    if not repos:
        report.error(
            "no repos discovered — enforcement coverage is unverifiable"
        )
    for repo in siblings:
        configured = git_config(repo, "core.hooksPath")
        if not configured:
            report.error(
                f"git hooks NOT installed in {repo.name} — commits there bypass "
                "the trailer and secret checks. Run: bash "
                ".agents/guardrails/hooks/install-githooks.sh"
            )
        elif not same_path(configured, repo, expected):
            report.error(
                f"{repo.name} core.hooksPath={configured!r} does not point at "
                f"{expected} — run: bash "
                ".agents/guardrails/hooks/install-githooks.sh"
            )


def warn_hook_permissions(project: Path, report: Report) -> None:
    """W1: a non-executable hook is a hook git silently skips."""
    for path in sorted((project / ".githooks").glob("*")):
        if path.is_file() and not path.stat().st_mode & 0o111:
            report.warn(f".githooks/{path.name} is not executable")


def warn_stale_sessions(project: Path, report: Report) -> None:
    """W2: an idle note is an abandoned claim on shared files."""
    active = project / ".agents" / "sessions" / "active"
    if not active.is_dir():
        return
    now = datetime.now(tz=timezone.utc).timestamp()
    stale = sorted(
        path.name
        for path in active.glob("2*.md")
        if now - path.stat().st_mtime > 7 * 86400
    )
    if stale:
        report.warn(
            "stale (>7d idle) session notes — abandoned, deletable: "
            + ", ".join(stale)
        )


def warn_resolved_questions(project: Path, report: Report) -> None:
    """W3: resolved items get deleted, not annotated in place."""
    questions = project / ".agents" / "memory" / "open-questions.md"
    if questions.is_file() and "RESOLVED" in read(questions):
        report.warn(
            "open-questions.md contains RESOLVED text — resolved items should "
            "be deleted (handoff first)"
        )


def warn_archive_candidates(project: Path, report: Report) -> None:
    """W4: dated notes older than six weeks stop earning their context cost."""
    memory = project / ".agents" / "memory"
    if not memory.is_dir():
        return
    today = date.today()
    for path in sorted(memory.glob("2*.md")):
        match = DAY.match(path.name)
        if not match:
            continue
        try:
            written = date(*(int(part) for part in match.groups()))
        except ValueError:
            continue
        if (today - written).days > 42:
            report.warn(
                f"memory/{path.name} is >6 weeks old — archive candidate"
            )


def warn_sibling_docs(project: Path, report: Report) -> None:
    """W5: the rules cascade only reaches a sibling repo that points back."""
    if state_of(project).get("workspaceMode") != "multi-repo":
        return
    for repo in discovered_repos(project):
        if repo == project:
            continue
        agents = repo / "AGENTS.md"
        if not agents.is_file():
            report.warn(
                f"{repo.name}/ has no AGENTS.md — the rules cascade does not "
                "reach this repo"
            )
            continue
        if "workspace" not in read(agents).lower():
            report.warn(f"{repo.name}/AGENTS.md has no workspace back-pointer")
        adapter = repo / "CLAUDE.md"
        if not adapter.exists():
            report.warn(f"{repo.name}/ has no CLAUDE.md adapter")
        elif not adapter.is_symlink() and adapter.stat().st_size > 200:
            report.warn(
                f"{repo.name}/CLAUDE.md is {adapter.stat().st_size}B — adapters "
                "must stay a symlink or <=200B pointer (drift)"
            )


def warn_unregistered_session_hook(project: Path, report: Report) -> None:
    """W6: a project session hook nobody registered injects nothing."""
    native = project / ".agents" / "hooks" / "session-start.sh"
    if not native.is_file():
        return
    registered = False
    for path in (
        project / ".codex" / "hooks.json",
        project / ".claude" / "settings.json",
    ):
        if "session-start.sh" in read(path):
            registered = True
    if not registered:
        report.warn(
            ".agents/hooks/session-start.sh exists but no adapter registers it, "
            "and the bundled hooks stay silent while it is present — no rules "
            "reach a session"
        )


def report_budget(report: Report, *checks: record_budget.Check) -> None:
    for check in checks:
        send = report.error if check.level == record_budget.ERROR else report.warn
        for message in check.messages:
            send(message)


def check_session_injection(project: Path, report: Report) -> None:
    """E10/W9/W10: what the managed hook injects fits what an agent accepts.

    Over its limit Claude Code hands the session a short preview instead of the
    rules index and says nothing, so E10 blocks. W9 is the early warning, and
    W10 only estimates the Codex token limit. A project-owned session hook
    silences the managed one, and with it these checks.
    """
    context = record_budget.session_injection(project)
    report_budget(report, *record_budget.injection_checks(context))


def warn_archivable_records(project: Path, report: Report) -> None:
    """W11: old closed plans and handoffs pile up until someone moves them."""
    report_budget(report, record_budget.archivable_check(project))


def warn_plans_index_size(project: Path, report: Report) -> None:
    """W12: a session reads the plans index whole to find one plan."""
    report_budget(report, record_budget.plans_index_check(project))


def warn_dangling_paths(project: Path, report: Report) -> None:
    """W13: a record that names a missing file sends the reader nowhere."""
    report_budget(report, record_budget.dangling_check(project))


def warn_idle_plans(project: Path, report: Report) -> None:
    """W14: a plan nobody touches is waiting on someone, or finished."""
    report_budget(report, record_budget.idle_plans_check(project))


def warn_newer_version(project: Path, report: Report) -> None:
    """W15: a newer version of this bundle is known. Reads a cache, never the
    network."""
    report_budget(report, version_notice.version_check(project))


CHECKS = (
    check_memory_index,
    check_plans,
    check_latest_handoff,
    check_trailer_enforcement,
    check_codex_hook,
    check_adapters,
    check_git_hooks_path,
    check_workspace_coverage,
    warn_hook_permissions,
    warn_stale_sessions,
    warn_resolved_questions,
    warn_archive_candidates,
    warn_sibling_docs,
    warn_unregistered_session_hook,
    check_session_injection,
    warn_archivable_records,
    warn_plans_index_size,
    warn_dangling_paths,
    warn_idle_plans,
    warn_newer_version,
)


def lint(project: Path) -> list[str]:
    report = Report()
    for check in CHECKS:
        check(project, report)
    for warning in report.warnings:
        print(f"guardrails-lint warning: {warning}", file=sys.stderr)
    return report.errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--project", default=".")
    args = parser.parse_args()
    project = Path(args.project).resolve()
    errors = lint(project)
    for error in errors:
        print(f"guardrails-lint ERROR: {error}", file=sys.stderr)
    if errors:
        print("guardrails-lint: FAILED", file=sys.stderr)
        return 1
    print("guardrails-lint: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
