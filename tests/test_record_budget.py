"""The record budget: what the lint reports and what `maintain.py` archives.

Every test drives the installed scripts in a scratch consumer. Plans get their
age from backdated commits and handoffs from their file names, so nothing here
depends on the day the suite runs.
"""

from __future__ import annotations

from datetime import date, timedelta
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolation  # noqa: E402, F401  (no network, no real user cache)


REPO = Path(__file__).resolve().parents[1]
INSTALLER = REPO / "installer" / "guardrails.py"
ACTIVE = "<!-- guardrails:plans:active -->"
CLOSED = "<!-- guardrails:plans:closed -->"
TABLE = "| Plan | Result |\n|---|---|\n"


def day(days_ago: int) -> str:
    return (date.today() - timedelta(days=days_ago)).isoformat()


def run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
    stdin: str = "",
) -> subprocess.CompletedProcess[str]:
    # PYTHONDONTWRITEBYTECODE stays unset: the scripts have to keep a
    # __pycache__ out of the consumer's tree on their own.
    merged = os.environ.copy()
    merged.pop("PYTHONDONTWRITEBYTECODE", None)
    if env:
        merged.update(env)
    return subprocess.run(
        command,
        cwd=cwd,
        env=merged,
        input=stdin,
        check=False,
        capture_output=True,
        text=True,
    )


class BudgetHarness(unittest.TestCase):
    """A scratch consumer, installed once per class and copied for each test."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.template_dir = tempfile.TemporaryDirectory(prefix="guardrails-budget-")
        cls.addClassCleanup(cls.template_dir.cleanup)
        cls.template = Path(cls.template_dir.name) / "template"
        for command in (
            ["git", "init", "-b", "main", str(cls.template)],
            ["git", "-C", str(cls.template), "config", "user.email", "b@example.com"],
            ["git", "-C", str(cls.template), "config", "user.name", "Budget"],
            ["git", "-C", str(cls.template), "config", "commit.gpgsign", "false"],
            [
                sys.executable,
                str(INSTALLER),
                "install",
                "--project",
                str(cls.template),
                "--no-claude-native",
            ],
        ):
            completed = run(command, cwd=REPO)
            if completed.returncode != 0:
                raise AssertionError(completed.stderr)

    def setUp(self) -> None:
        temp = tempfile.TemporaryDirectory(prefix="guardrails-budget-")
        self.addCleanup(temp.cleanup)
        self.project = Path(temp.name).resolve() / "project"
        shutil.copytree(self.template, self.project, symlinks=True)
        self.agents = self.project / ".agents"
        self.plans = self.agents / "plans"
        self.handoffs = self.agents / "handoffs"

    # ---- helpers -------------------------------------------------------

    def write(self, relative: str, text: str) -> Path:
        path = self.project / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def text(self, relative: str) -> str:
        return (self.project / relative).read_text(encoding="utf-8")

    def plan(self, name: str, body: str = "") -> str:
        self.write(f".agents/plans/{name}", f"# Plan\n\n## Status\n\nDone\n\n{body}")
        return name

    def handoff(self, name: str, body: str = "") -> str:
        self.write(f".agents/handoffs/{name}", f"# Handoff\n\n{body}")
        return name

    def latest(self, name: str) -> None:
        self.write(".agents/handoffs/LATEST.md", f"# Latest\n\nFile: {name}\n")

    def index(self, active: str = "", closed: str = "") -> None:
        self.write(
            ".agents/plans/INDEX.md",
            f"# Plans Index\n\n## Open\n{ACTIVE}\n\n{active}\n"
            f"## Done\n{CLOSED}\n\n{closed}",
        )

    def commit(self, days_ago: int) -> None:
        stamp = f"{int(time.time()) - days_ago * 86400} +0000"
        for command in (
            ["git", "add", "-A"],
            ["git", "commit", "--no-verify", "-m", "seed"],
        ):
            completed = run(
                command,
                cwd=self.project,
                env={"GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp},
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def settle(self, *recent: str) -> None:
        """Age every file past the 15-minute window, and touch the ones named."""
        hour_ago = time.time() - 3600
        for path in self.project.rglob("*"):
            if ".git" in path.relative_to(self.project).parts or not path.is_file():
                continue
            os.utime(path, (hour_ago, hour_ago))
        for relative in recent:
            os.utime(self.project / relative)

    def script(self, name: str, *extra: str) -> subprocess.CompletedProcess[str]:
        return run(
            [
                sys.executable,
                str(self.agents / "guardrails" / name),
                "--project",
                str(self.project),
                *extra,
            ],
            cwd=self.project,
        )

    def lint(self) -> subprocess.CompletedProcess[str]:
        return self.script("lint.py")

    def apply(self, expected: int = 0) -> str:
        completed = self.script("maintain.py", "--apply")
        self.assertEqual(
            completed.returncode, expected, completed.stdout + completed.stderr
        )
        return completed.stdout

    def snapshot(self) -> dict[str, str]:
        return {
            path.relative_to(self.project).as_posix(): hashlib.sha256(
                path.read_bytes()
            ).hexdigest()
            for path in sorted(self.project.rglob("*"))
            if path.is_file() and ".git" not in path.relative_to(self.project).parts
        }


class LintBudgetTests(BudgetHarness):
    def grow_injection(self, length: int, filler: str = "a") -> None:
        """Pad the rules index until the injected context has this length."""
        hook = self.agents / "guardrails" / "hooks" / "session-start.py"
        payload = json.loads(
            run(
                [sys.executable, str(hook)],
                cwd=self.project,
                env={"CLAUDE_PROJECT_DIR": str(self.project)},
                stdin='{"source": "resume"}',
            ).stdout
        )
        current = len(payload["hookSpecificOutput"]["additionalContext"])
        index = self.agents / "memory" / "INDEX.md"
        padding = filler * (length - current)
        index.write_text(
            index.read_text(encoding="utf-8").rstrip() + padding + "\n",
            encoding="utf-8",
        )

    def test_fresh_install_is_within_budget_and_leaves_no_cache(self) -> None:
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.script("maintain.py").returncode, 0)
        self.assertEqual(list(self.agents.rglob("record_budget*.pyc")), [])

    def test_injection_length_limits(self) -> None:
        for length, code, expected in (
            # Each limit less the 600 characters reserved for the hook's notices.
            (7400, 0, ""),
            (7401, 0, "warning: session-start injection is 7401 characters plus 600"),
            (9400, 0, "warning: session-start injection is 9400 characters plus 600"),
            (9401, 1, "ERROR: session-start injection is 9401 characters plus 600"),
        ):
            with self.subTest(length=length):
                self.grow_injection(length)
                result = self.lint()
                self.assertEqual(result.returncode, code, result.stderr)
                if expected:
                    self.assertIn(expected, result.stderr)
                else:
                    self.assertEqual(result.stderr, "")

    def test_non_ascii_text_reaches_the_token_estimate_first(self) -> None:
        self.grow_injection(6000, filler="가")
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("tokens, over 4800", result.stderr)
        self.assertNotIn("characters", result.stderr)

    def test_project_owned_session_hook_skips_the_injection_checks(self) -> None:
        self.grow_injection(10001)
        self.write(".agents/hooks/session-start.sh", "#!/bin/sh\nprintf '{}'\n")
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("injection", result.stderr)

    def test_archivable_records_warn_at_ten_and_spare_the_latest(self) -> None:
        for number in range(10):
            self.handoff(f"{day(40)}-h{number}.md")
        self.latest(f"{day(40)}-h0.md")
        self.assertNotIn("days old", self.lint().stderr)

        self.index(closed=f"- [p]({self.plan('2026-01-01-p.md')})\n")
        self.commit(days_ago=31)
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 closed plan(s) and 9 handoff(s)", result.stderr)

    def test_plan_age_is_its_last_commit(self) -> None:
        old, fresh = self.plan("2026-01-01-old.md"), self.plan("2026-01-01-fresh.md")
        self.commit(days_ago=40)
        self.plan(fresh, "touched\n")
        self.commit(days_ago=5)
        never = self.plan("2026-01-01-never.md")
        self.index(closed="".join(f"- [p]({n})\n" for n in (old, fresh, never)))
        listed = self.script("maintain.py").stdout
        self.assertIn("1 (1 plans, 0 handoffs)", listed)
        self.assertIn(f"plans/{old}", listed)

    def test_idle_active_plans_warn_one_by_one(self) -> None:
        names = [self.plan("2026-01-01-a.md"), self.plan("2026-01-01-b.md")]
        followed = self.plan("2026-01-01-before.md")
        self.index(
            active=f"- [a]({names[0]}) follows [before]({followed})\n"
            f"- [b]({names[1]})\n",
            closed=f"- [before]({followed})\n",
        )
        self.commit(days_ago=45)
        errors = self.lint().stderr
        for name in names:
            self.assertIn(f"plans/{name} is in progress", errors)
        self.assertEqual(errors.count("is in progress"), 2)

    def test_index_without_markers_silences_every_plan_check(self) -> None:
        name = self.plan("2026-01-01-old.md")
        self.write(
            ".agents/plans/INDEX.md",
            f"# Plans Index\n\n## Open\n\n- [p]({name})\n\n## Done\n\n"
            f"- [p]({name})\n" + "x" * 10001 + "\n",
        )
        self.commit(days_ago=90)
        self.settle()
        self.assertEqual(self.lint().stderr, "")
        before = self.snapshot()
        self.apply()
        self.assertEqual(before, self.snapshot())

    def test_plans_index_size(self) -> None:
        self.index(closed="x" * 10001)
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("plans/INDEX.md is", result.stderr)

    def test_dangling_record_paths(self) -> None:
        self.write(
            ".agents/memory/project.md",
            "See `plans/gone.md`, .agents/handoffs/gone.md, and [x](gone.md).\n"
            "Not ours: other-repo/plans/x.md, https://example.com/plans/x.md,\n"
            "plans/YYYY-MM-DD-topic.md, plans/<name>.md; real: memory/glossary.md.\n",
        )
        self.write(".agents/sessions/README.md", "Will add plans/soon.md.\n")
        self.write(".agents/plans/archive/2026-01-01-a.md", "See plans/lost.md.\n")
        self.write(".agents/memory/archive/b.md", "[x](../lost.md)\n")
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("3 record path(s)", result.stderr)
        for target in ("plans/gone.md", "handoffs/gone.md", "memory/gone.md"):
            self.assertIn(f".agents/memory/project.md -> {target}", result.stderr)


    def test_backticked_rows_name_their_plan(self) -> None:
        old, idle = self.plan("2026-01-01-old.md"), self.plan("2026-01-01-idle.md")
        self.index(
            active=TABLE + f"| `{idle}` | follows `{old}` |\n",
            closed=TABLE + f"| `{old}` | done |\n",
        )
        self.commit(days_ago=45)
        listed = self.script("maintain.py").stdout
        self.assertIn("1 (1 plans, 0 handoffs)", listed)
        self.assertIn(f"plans/{old}\n", listed)
        self.assertIn(f"plans/{idle} (45 days)", listed)

    def test_backticks_outside_a_row_name_no_plan(self) -> None:
        name = self.plan("2026-01-01-old.md")
        self.index(closed=f"Once there was `{name}`.\n")
        self.commit(days_ago=45)
        self.assertIn("0 (0 plans, 0 handoffs)", self.script("maintain.py").stdout)


class LatestPointerTests(BudgetHarness):
    """E3 when handoffs/LATEST.md names a plan instead of a handoff."""

    def point(self, text: str) -> subprocess.CompletedProcess[str]:
        self.write(".agents/handoffs/LATEST.md", f"# Latest\n\n{text}\n")
        return self.lint()

    def setUp(self) -> None:
        super().setUp()
        self.name = self.plan("2026-01-01-work.md")
        self.index(active=f"- `{self.name}`\n")
        self.handoff("2026-02-02-before.md")

    def test_plan_updated_since_the_newest_handoff_is_accepted(self) -> None:
        for updated in ("2026-02-02", "2026-02-03"):
            result = self.point(f"Plan: {self.name}\nUpdated: {updated}")
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_newer_handoff_makes_the_plan_pointer_stale(self) -> None:
        result = self.point(f"Plan: {self.name}\nUpdated: 2026-02-01")
        self.assertEqual(result.returncode, 1)
        self.assertIn(
            f"points at {self.name} but newer handoff(s) exist from 2026-02-02: "
            "2026-02-02-before.md",
            result.stderr,
        )

    def test_plan_pointer_needs_a_plan_and_a_date(self) -> None:
        self.write(".agents/plans/archive/2026-01-01-gone.md", "# Gone\n")
        for text, expected in (
            ("Plan: 2026-01-01-gone.md\nUpdated: 2026-02-02", "is not a plan in plans/"),
            (
                "Plan: archive/2026-01-01-gone.md\nUpdated: 2026-02-02",
                "is not a plan in plans/",
            ),
            ("Plan: INDEX.md\nUpdated: 2026-02-02", "is not a plan in plans/"),
            (f"Plan: {self.name}", "needs an `Updated: YYYY-MM-DD` line"),
            (f"Plan: {self.name}\nUpdated: 2026-02-30", "got '2026-02-30'"),
            ("Summary: nothing named", "neither a File: nor a Plan: line"),
        ):
            with self.subTest(text=text):
                result = self.point(text)
                self.assertEqual(result.returncode, 1)
                self.assertIn(expected, result.stderr)

    def test_file_decides_when_both_are_present(self) -> None:
        result = self.point("File: 2026-02-02-before.md\nPlan: free text")
        self.assertEqual(result.returncode, 0, result.stderr)
        result = self.point(f"File: gone.md\nPlan: {self.name}\nUpdated: 2026-02-02")
        self.assertEqual(result.returncode, 1)
        self.assertIn("File: target 'gone.md' does not exist", result.stderr)


class MaintainTests(BudgetHarness):
    def seed(self) -> tuple[str, str, str]:
        """Two old closed plans, one active plan, and an old handoff."""
        old = self.plan(
            "2026-01-05-old.md",
            "[next](2026-02-06-next.md) [active](2026-03-07-active.md#goal)\n"
            "[rules](../memory/constraints.md) [code](../../src/)\n"
            "[me](https://example.com/plans/2026-01-05-old.md)\n",
        )
        following = self.plan("2026-02-06-next.md", "After `plans/2026-01-05-old.md`.\n")
        active = self.plan(
            "2026-03-07-active.md", "[old](2026-01-05-old.md) [n](./2026-02-06-next.md)\n"
        )
        gone = self.handoff(
            f"{day(40)}-gone.md", "Plan: [old](../plans/2026-01-05-old.md)\n"
        )
        self.latest(self.handoff(f"{day(35)}-kept.md", f"Before: {gone}\n"))
        self.index(
            active=TABLE + f"| [active]({active}) | follows [old]({old}) |\n",
            closed=TABLE
            + f"| [next]({following}) | see [active]({active}) |\n"
            + f"| [old]({old}) | done |\n",
        )
        self.write(
            "README.md",
            f"See .agents/plans/{old}, [h](.agents/handoffs/{gone}) and "
            f"other-repo/.agents/plans/{old}.\n",
        )
        self.write("src/main.py", f"# plans/{old}\n")
        self.commit(days_ago=40)
        self.settle()
        return old, following, gone

    def test_check_is_the_default_and_changes_nothing(self) -> None:
        old, _, gone = self.seed()
        before = self.snapshot()
        default = self.script("maintain.py")
        explicit = self.script("maintain.py", "--check")
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertEqual(default.stdout, explicit.stdout)
        self.assertIn("3 (2 plans, 1 handoffs)", default.stdout)
        self.assertIn(f"plans/{old}", default.stdout)
        self.assertIn(f"handoffs/{gone}", default.stdout)
        self.assertEqual(before, self.snapshot())

    def test_apply_moves_records_rows_and_references(self) -> None:
        old, following, gone = self.seed()
        self.apply()

        for name in (old, following):
            self.assertFalse((self.plans / name).exists())
            self.assertTrue((self.plans / "archive" / name).is_file())
        self.assertTrue((self.handoffs / "archive" / gone).is_file())
        self.assertTrue((self.handoffs / f"{day(35)}-kept.md").is_file())
        staged = run(
            ["git", "diff", "--cached", "-M", "--name-status"], cwd=self.project
        ).stdout
        self.assertEqual(staged.count("R100"), 3, staged)

        index = self.text(".agents/plans/INDEX.md")
        self.assertIn(f"follows [old](archive/{old})", index)
        self.assertNotIn("[next]", index)
        self.assertEqual(
            self.text(".agents/plans/archive/INDEX.md").split("\n\n", 2)[2],
            f"## 2026-02\n\n{TABLE}"
            "| [next](2026-02-06-next.md) | see [active](../2026-03-07-active.md) |\n"
            f"\n## 2026-01\n\n{TABLE}| [old]({old}) | done |\n",
        )

        archived = self.text(f".agents/plans/archive/{old}")
        self.assertIn(
            "[next](2026-02-06-next.md) [active](../2026-03-07-active.md#goal)\n"
            "[rules](../../memory/constraints.md) [code](../../../src/)\n"
            "[me](https://example.com/plans/2026-01-05-old.md)\n",
            archived,
        )
        self.assertIn(
            f"`plans/archive/{old}`", self.text(f".agents/plans/archive/{following}")
        )
        self.assertIn(
            f"[old](archive/{old}) [n](archive/{following})",
            self.text(".agents/plans/2026-03-07-active.md"),
        )
        self.assertIn(
            f"[old](../../plans/archive/{old})",
            self.text(f".agents/handoffs/archive/{gone}"),
        )
        self.assertEqual(
            self.text("README.md"),
            f"See .agents/plans/archive/{old}, [h](.agents/handoffs/archive/{gone}) "
            f"and other-repo/.agents/plans/{old}.\n",
        )
        self.assertEqual(self.text("src/main.py"), f"# plans/{old}\n")
        self.assertIn("0 (0 plans, 0 handoffs)", self.script("maintain.py").stdout)
        self.assertNotIn("name a file", self.lint().stderr)

    def test_second_apply_gives_the_same_tree(self) -> None:
        self.seed()
        self.apply()
        before = self.snapshot()
        self.assertIn("moved 0 record(s)\nupdated 0 file(s)", self.apply())
        self.assertEqual(before, self.snapshot())
        self.settle()
        self.assertIn("moved 0 record(s)\nupdated 0 file(s)", self.apply())
        self.assertEqual(before, self.snapshot())

    def test_recent_files_are_skipped_and_repaired_by_the_next_run(self) -> None:
        old, following, _ = self.seed()
        self.settle("README.md", f".agents/plans/{following}")
        readme = self.text("README.md")
        output = self.apply()
        self.assertIn("  README.md: changed less than 15 minutes ago", output)
        self.assertIn(f"  .agents/plans/{following}: changed less than", output)
        self.assertEqual(self.text("README.md"), readme)
        self.assertTrue((self.plans / following).is_file())
        self.assertIn(f"[next]({following})", self.text(".agents/plans/INDEX.md"))

        self.settle()
        self.apply()
        self.assertIn(f".agents/plans/archive/{old}", self.text("README.md"))
        self.assertTrue((self.plans / "archive" / following).is_file())
        self.assertNotIn("[next]", self.text(".agents/plans/INDEX.md"))

    def test_recent_index_holds_back_plans_but_not_handoffs(self) -> None:
        old, _, gone = self.seed()
        self.settle(".agents/plans/INDEX.md")
        index = self.text(".agents/plans/INDEX.md")
        self.assertIn("so its row cannot move", self.apply())
        self.assertTrue((self.plans / old).is_file())
        self.assertEqual(self.text(".agents/plans/INDEX.md"), index)
        self.assertTrue((self.handoffs / "archive" / gone).is_file())

    def test_later_rows_join_the_month_they_belong_to(self) -> None:
        self.seed()
        self.apply()
        late = self.plan("2026-01-20-late.md")
        middle = self.plan("undated.md")
        listed = self.plan("2025-12-01-listed.md")
        self.index(
            active="- [active](2026-03-07-active.md)\n",
            closed=TABLE
            + f"| [late]({late}) | ok |\n\n"
            + f"- [listed]({listed})\n  second line\n- [undated]({middle})\n",
        )
        self.commit(days_ago=40)
        self.settle()
        self.apply()
        archive = self.text(".agents/plans/archive/INDEX.md")
        self.assertIn(
            f"\n## 2026-01\n\n{TABLE}| [old](2026-01-05-old.md) | done |\n"
            f"| [late]({late}) | ok |\n"
            f"\n## 2025-12\n\n- [listed]({listed})\n  second line\n"
            f"\n## Undated\n\n- [undated]({middle})\n",
            archive,
        )
        self.assertNotIn("second line", self.text(".agents/plans/INDEX.md"))

    def test_row_shared_with_a_plan_that_stays_is_kept(self) -> None:
        old = self.plan("2026-01-01-old.md")
        shared = self.plan("2026-01-02-shared.md")
        self.index(closed=f"- [old]({old}) and [shared]({shared})\n")
        self.commit(days_ago=40)
        self.plan(shared, "touched\n")
        self.commit(days_ago=5)
        self.settle()
        self.apply()
        self.assertIn(
            f"- [old](archive/{old}) and [shared]({shared})\n",
            self.text(".agents/plans/INDEX.md"),
        )
        self.assertIn(
            f"- [2026-01-01-old]({old})", self.text(".agents/plans/archive/INDEX.md")
        )

    def test_backticked_rows_move_like_linked_ones(self) -> None:
        old = self.plan("2026-01-01-old.md")
        first = self.plan("2026-01-02-first.md")
        shared = self.plan("2026-01-03-shared.md")
        self.index(
            closed=TABLE
            + f"| `{old}` | done |\n"
            + f"| `{first}` | with `{shared}` |\n"
        )
        self.commit(days_ago=40)
        self.plan(shared, "touched\n")
        self.commit(days_ago=5)
        self.settle()
        self.apply()
        index = self.text(".agents/plans/INDEX.md")
        self.assertNotIn(old, index)
        self.assertIn(f"| `{first}` | with `{shared}` |\n", index)
        archive = self.text(".agents/plans/archive/INDEX.md")
        self.assertIn(f"| `{old}` | done |\n", archive)
        self.assertEqual(archive.count(old), 1)
        self.assertIn(f"- [2026-01-02-first]({first})", archive)
        before = self.snapshot()
        self.settle()
        self.apply()
        self.assertEqual(before, self.snapshot())

    def test_plan_named_by_latest_stays(self) -> None:
        old, _, _ = self.seed()
        self.write(
            ".agents/handoffs/LATEST.md",
            f"# Latest\n\nPlan: {old}\nUpdated: {day(0)}\n",
        )
        self.settle()
        self.apply()
        self.assertTrue((self.plans / old).is_file())
        self.assertIn(f"| [old]({old}) | done |", self.text(".agents/plans/INDEX.md"))
        self.assertNotIn(f"plans/{old}", self.script("maintain.py").stdout)

    def test_paths_inside_archived_files_are_still_repaired(self) -> None:
        old, _, _ = self.seed()
        self.write(".agents/plans/archive/2025-01-01-a.md", f"After plans/{old}.\n")
        self.settle()
        self.apply()
        self.assertEqual(
            self.text(".agents/plans/archive/2025-01-01-a.md"),
            f"After plans/archive/{old}.\n",
        )

    def test_fresh_install_can_archive_from_the_skeleton_index(self) -> None:
        name = self.plan("2026-01-01-first.md")
        index = self.plans / "INDEX.md"
        index.write_text(
            index.read_text(encoding="utf-8") + f"| `{name}` | Done | - |\n",
            encoding="utf-8",
        )
        self.commit(days_ago=40)
        self.settle()
        self.apply()
        self.assertTrue((self.plans / "archive" / name).is_file())
        self.assertEqual(
            self.text(".agents/plans/INDEX.md"),
            (
                REPO / "payload" / "skeleton" / ".agents" / "plans" / "INDEX.md"
            ).read_text(encoding="utf-8"),
        )

    def test_untracked_handoff_is_renamed_and_collision_is_left(self) -> None:
        loose = self.handoff(f"{day(50)}-loose.md")
        taken = self.handoff(f"{day(51)}-taken.md", "new\n")
        self.write(f".agents/handoffs/archive/{taken}", "old\n")
        self.settle()
        output = self.apply()
        self.assertTrue((self.handoffs / "archive" / loose).is_file())
        self.assertIn("archive/ already has a file of that name", output)
        self.assertTrue((self.handoffs / taken).is_file())
        self.assertEqual(self.text(f".agents/handoffs/archive/{taken}"), "old\n")

    def test_line_endings_and_managed_files_are_preserved(self) -> None:
        old, _, _ = self.seed()
        crlf = self.project / "crlf.md"
        crlf.write_bytes(f"one\r\nplans/{old}\r\n".encode())
        self.settle()
        self.apply()
        self.assertEqual(crlf.read_bytes(), f"one\r\nplans/archive/{old}\r\n".encode())
        verified = run(
            [
                sys.executable,
                str(self.agents / "guardrails" / "bin" / "guardrails"),
                "verify",
                "--project",
                str(self.project),
            ],
            cwd=self.project,
        )
        self.assertEqual(verified.returncode, 0, verified.stderr)

    def test_apply_exits_with_the_lint_result(self) -> None:
        self.write(".agents/plans/2026-01-01-bad.md", "# No status\n")
        self.settle()
        self.apply(expected=1)

    def test_missing_agents_folder_is_a_usage_error(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            completed = run(
                [
                    sys.executable,
                    str(self.agents / "guardrails" / "maintain.py"),
                    "--project",
                    empty,
                ],
                cwd=self.project,
            )
        self.assertEqual(completed.returncode, 2)


if __name__ == "__main__":
    unittest.main()
