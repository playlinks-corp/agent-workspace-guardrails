"""What the session-start hook injects, per session source and record budget.

`fixtures/session-start-0.2.3.py` is the hook as 0.2.3 shipped it. Wherever the
hook has nothing to add, its output must equal that copy's, byte for byte.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_record_budget import BudgetHarness, day, run  # noqa: E402


BASELINE = Path(__file__).resolve().parent / "fixtures" / "session-start-0.2.3.py"
RESERVE = 600
CLOSING = "\n</workspace-guardrails-context>"
ARCHIVE_ACTION = (
    "Before this session first writes .agents records, run `python3 "
    ".agents/guardrails/maintain.py --apply` and include its result in the same "
    "change."
)
COMPACT_LINE = (
    "\n- This session was compacted: rule files and plan sections read earlier are "
    "no longer in context. Re-read .agents/memory/constraints.md before plan work "
    "or a commit, and the ## Status of the plan you are continuing."
)


class SessionStartTests(BudgetHarness):
    def setUp(self) -> None:
        super().setUp()
        self.hook = self.agents / "guardrails" / "hooks" / "session-start.py"
        self.module = self.agents / "guardrails" / "record_budget.py"

    def output(self, hook: Path, stdin: str) -> str:
        completed = run(
            [sys.executable, str(hook)],
            cwd=self.project,
            env={"CLAUDE_PROJECT_DIR": str(self.project)},
            stdin=stdin,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        return completed.stdout

    def event(self, source: str) -> str:
        return json.dumps({"hook_event_name": "SessionStart", "source": source})

    def baseline(self) -> str:
        return self.output(BASELINE, "")

    def notice(self, stdin: str) -> str:
        """Return what the hook added to the 0.2.3 context, "" for nothing."""

        def context(output: str) -> str:
            return json.loads(output)["hookSpecificOutput"]["additionalContext"]

        before = context(self.baseline())
        after = context(self.output(self.hook, stdin))
        start = before.removesuffix(CLOSING)
        self.assertTrue(after.startswith(start) and after.endswith(CLOSING), after)
        added = after[len(start) : -len(CLOSING)]
        self.assertLessEqual(len(added), RESERVE)
        return added

    def old_handoffs(self, count: int = 10) -> None:
        for number in range(count):
            self.handoff(f"{day(40)}-h{number}.md")

    def pad_index(self, length: int) -> None:
        """Pad the rules index until the 0.2.3 context has this length."""
        payload = json.loads(self.baseline())
        current = len(payload["hookSpecificOutput"]["additionalContext"])
        index = self.agents / "memory" / "INDEX.md"
        text = index.read_text(encoding="utf-8").rstrip()
        index.write_text(text + "a" * (length - current) + "\n", encoding="utf-8")

    # ---- nothing to add --------------------------------------------------

    def test_output_within_budget_is_byte_identical_to_0_2_3(self) -> None:
        self.write(".agents/sessions/active/2026-01-01-note.md", "# 메모\n")
        self.old_handoffs(9)
        expected = self.baseline()
        for source in ("startup", "clear", "resume", "fork"):
            with self.subTest(source=source):
                self.assertEqual(self.output(self.hook, self.event(source)), expected)
        self.assertEqual(list(self.agents.rglob("*.pyc")), [])

    def test_resume_and_fork_stay_silent_over_budget(self) -> None:
        self.old_handoffs()
        self.pad_index(9000)
        for source in ("resume", "fork"):
            with self.subTest(source=source):
                self.assertEqual(
                    self.output(self.hook, self.event(source)), self.baseline()
                )

    def test_multi_repo_warning_is_unchanged(self) -> None:
        state = self.agents / "guardrails" / "managed-files.json"
        value = json.loads(state.read_text(encoding="utf-8"))
        value["workspaceMode"] = "multi-repo"
        state.write_text(json.dumps(value), encoding="utf-8")
        run(["git", "init", str(self.project / "sibling")], cwd=self.project)
        expected = self.baseline()
        self.assertIn("WARNING: commits in sibling bypass", expected)
        self.assertEqual(self.output(self.hook, self.event("startup")), expected)

    def test_project_owned_hook_still_silences_every_source(self) -> None:
        self.old_handoffs()
        self.write(".agents/hooks/session-start.sh", "#!/bin/sh\n")
        for source in ("startup", "compact"):
            self.assertEqual(self.output(self.hook, self.event(source)), "{}\n")

    # ---- the notices -------------------------------------------------------

    def test_archivable_records_are_announced_to_a_new_session(self) -> None:
        self.old_handoffs()
        expected = (
            "\n- Over budget: records to archive (over 30 days old): "
            "10 (0 plans, 10 handoffs), limit 10."
            f"\n- {ARCHIVE_ACTION}"
        )
        for source in ("startup", "clear"):
            with self.subTest(source=source):
                self.assertEqual(self.notice(self.event(source)), expected)

    def test_injection_length_counts_the_reserve(self) -> None:
        self.pad_index(8000 - RESERVE)
        self.assertEqual(self.notice(self.event("startup")), "")
        self.pad_index(8001 - RESERVE)
        self.assertEqual(
            self.notice(self.event("startup")),
            "\n- Over budget: session-start injection, characters: "
            "7401 (+600 reserved), limit 8000 / 10000."
            "\n- Shorten .agents/memory/INDEX.md or .agents/handoffs/LATEST.md.",
        )

    def test_plans_index_size_is_announced(self) -> None:
        self.index(closed="x" * 10000)
        size = len(self.text(".agents/plans/INDEX.md"))
        self.assertEqual(
            self.notice(self.event("startup")),
            f"\n- Over budget: plans/INDEX.md, characters: {size}, limit 10000."
            "\n- Shorten .agents/plans/INDEX.md.",
        )

    def test_everything_over_budget_fits_two_lines_and_the_reserve(self) -> None:
        self.old_handoffs(120)
        self.index(closed="x" * 123456)
        self.pad_index(123456)
        added = self.notice(self.event("startup"))
        self.assertEqual(added.count("\n"), 2)
        self.assertTrue(
            added.endswith(
                f"\n- {ARCHIVE_ACTION} Shorten .agents/memory/INDEX.md or "
                ".agents/handoffs/LATEST.md. Shorten .agents/plans/INDEX.md."
            ),
            added,
        )

    def test_lint_only_findings_are_not_announced(self) -> None:
        name = self.plan("2026-01-01-idle.md", "See plans/gone.md.\n")
        self.index(active=f"- [idle]({name})\n")
        self.commit(days_ago=45)
        self.assertIn("is in progress but", self.lint().stderr)
        self.assertEqual(self.notice(self.event("startup")), "")

    def test_compact_gets_one_line_whatever_the_budget(self) -> None:
        self.assertEqual(self.notice(self.event("compact")), COMPACT_LINE)
        self.old_handoffs()
        self.assertEqual(self.notice(self.event("compact")), COMPACT_LINE)

    # ---- stdin ---------------------------------------------------------------

    def test_unusable_stdin_counts_as_startup(self) -> None:
        self.old_handoffs()
        for stdin in ("", "not json", "[]", "{}", '{"source": null}', '{"source": 1}'):
            with self.subTest(stdin=stdin):
                self.assertIn("Over budget", self.notice(stdin))

    def finish_with_open_stdin(self, sent: bytes) -> str:
        """Run the hook with a stdin that never reaches its end."""
        read_end, write_end = os.pipe()
        try:
            os.write(write_end, sent)
            completed = subprocess.run(
                [sys.executable, str(self.hook)],
                cwd=self.project,
                env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)},
                stdin=read_end,
                capture_output=True,
                text=True,
                timeout=9,
                check=False,
            )
        finally:
            os.close(read_end)
            os.close(write_end)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        return completed.stdout

    def test_stdin_left_open_does_not_hang_the_session(self) -> None:
        self.assertEqual(self.finish_with_open_stdin(b""), self.baseline())
        self.assertIn(
            "This session was compacted",
            self.finish_with_open_stdin(self.event("compact").encode()),
        )

    @unittest.skipIf(os.name == "nt", "needs a pseudo-terminal")
    def test_terminal_stdin_is_not_read(self) -> None:
        import pty

        controller, terminal = pty.openpty()
        try:
            completed = subprocess.run(
                [sys.executable, str(self.hook)],
                cwd=self.project,
                env={**os.environ, "CLAUDE_PROJECT_DIR": str(self.project)},
                stdin=terminal,
                capture_output=True,
                text=True,
                timeout=9,
                check=False,
            )
        finally:
            os.close(controller)
            os.close(terminal)
        self.assertEqual(completed.stdout, self.baseline())

    # ---- failure -----------------------------------------------------------

    def test_broken_measurement_falls_back_to_the_plain_context(self) -> None:
        self.old_handoffs()
        working = self.module.read_text(encoding="utf-8")
        expected = self.baseline()
        for label, text in (
            ("raises on import", "raise RuntimeError('broken')\n"),
            ("exits on import", "raise SystemExit(3)\n"),
            ("does not parse", "def (\n"),
            (
                "raises while measuring",
                working + "\n\ndef archivable_check(project):\n    raise OSError\n",
            ),
            ("never returns", "import time\ntime.sleep(60)\n"),
        ):
            with self.subTest(label):
                self.module.write_text(text, encoding="utf-8")
                started = time.monotonic()
                self.assertEqual(
                    self.output(self.hook, self.event("startup")), expected
                )
                self.assertLess(time.monotonic() - started, 9)
        self.module.unlink()
        self.assertEqual(self.output(self.hook, self.event("startup")), expected)


# Imported for its helpers only; its own module already runs its tests.
del BudgetHarness


if __name__ == "__main__":
    unittest.main()
