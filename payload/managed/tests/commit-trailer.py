#!/usr/bin/env python3
"""Regression tests for active Codex model/effort commit-trailer enforcement.

A remembered identity ("Codex GPT-5(High)") must be rejected while the exact
active turn identity passes, so the trailer records what actually produced the
commit. Run standalone or via lint.py, which fails when these regress.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile


ROLLOUT = (
    '{"type":"turn_context","payload":{"model":"gpt-5.6-terra","effort":"medium"}}\n'
    '{"type":"turn_context","payload":{"model":"gpt-5.6-sol","effort":"xhigh"}}\n'
)
ACTIVE_IDENTITY = "Co-Authored-By: Codex GPT-5.6-Sol(Extra High)"
CODEX_KEYS = ("CODEX_THREAD_ID", "CODEX_TRANSCRIPT_PATH", "CODEX_SANDBOX")


def locate(project: Path) -> tuple[Path, Path]:
    """Find the trailer helper and commit-msg hook, bundled or native."""
    for helper in (
        project / ".agents" / "guardrails" / "hooks" / "codex-commit-trailer.sh",
        project / ".agents" / "hooks" / "codex-commit-trailer.sh",
    ):
        if helper.is_file():
            break
    else:
        raise SystemExit("commit-trailer: no codex-commit-trailer.sh found")
    hook = project / ".githooks" / "commit-msg"
    if not hook.is_file():
        raise SystemExit("commit-trailer: no .githooks/commit-msg found")
    return helper, hook


class Suite:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.passed = 0
        self.failures: list[str] = []

    def check(
        self,
        label: str,
        command: list[str],
        *,
        environment: dict[str, str],
        expected_code: int,
        expected_text: str = "",
    ) -> None:
        merged = os.environ.copy()
        for key in CODEX_KEYS + ("HUMAN_COMMIT",):
            merged.pop(key, None)
        merged.update(environment)
        # The hook and helper both resolve their root with `git rev-parse`, so
        # the project has to be the working directory, not whatever inherited.
        try:
            completed = subprocess.run(
                command,
                cwd=self.project,
                check=False,
                capture_output=True,
                text=True,
                env=merged,
            )
        except OSError as exc:
            self.failures.append(f"{label} (cannot run {command[0]}: {exc})")
            return
        output = completed.stdout + completed.stderr
        if completed.returncode == expected_code and (
            not expected_text or expected_text in output
        ):
            self.passed += 1
            return
        self.failures.append(
            f"{label} (exit {completed.returncode}, wanted {expected_code}; "
            f"text {expected_text!r})\n  " + output.strip().replace("\n", "\n  ")
        )


def run(project: Path) -> int:
    helper, hook = locate(project)
    suite = Suite(project)
    with tempfile.TemporaryDirectory(prefix="commit-trailer-") as workdir:
        sandbox = Path(workdir)
        rollout = sandbox / "rollout-fixture-session.jsonl"
        rollout.write_text(ROLLOUT, encoding="utf-8")
        message = sandbox / "COMMIT_EDITMSG"
        codex = {
            "CODEX_THREAD_ID": "fixture-session",
            "CODEX_TRANSCRIPT_PATH": str(rollout),
            "CODEX_SANDBOX": "workspace-write",
        }

        suite.check(
            "helper uses latest turn_context",
            [str(helper)],
            environment=codex,
            expected_code=0,
            expected_text=ACTIVE_IDENTITY,
        )

        message.write_text(f"Subject\n\n{ACTIVE_IDENTITY}\n", encoding="utf-8")
        suite.check(
            "exact active identity passes",
            [str(hook), str(message)],
            environment=codex,
            expected_code=0,
        )

        message.write_text(
            "Subject\n\nCo-Authored-By: Codex GPT-5(High)\n", encoding="utf-8"
        )
        suite.check(
            "generic remembered identity is rejected",
            [str(hook), str(message)],
            environment=codex,
            expected_code=1,
            expected_text=f"Expected final line: {ACTIVE_IDENTITY}",
        )

        message.write_text("Subject without trailer\n", encoding="utf-8")
        suite.check(
            "missing Codex trailer is rejected",
            [str(hook), str(message)],
            environment=codex,
            expected_code=1,
            expected_text="trailer does not match the active Codex model/effort",
        )

        message.write_text(
            "Subject\n\nCo-Authored-By: Claude Fable 5(Max)\n", encoding="utf-8"
        )
        suite.check(
            "non-Codex valid trailer keeps generic path",
            [str(hook), str(message)],
            environment={"CLAUDECODE": "1"},
            expected_code=0,
        )

    for failure in suite.failures:
        print(f"commit-trailer test FAIL: {failure}", file=sys.stderr)
    total = suite.passed + len(suite.failures)
    if suite.failures:
        print(
            f"commit-trailer tests: {suite.passed} passed, "
            f"{len(suite.failures)} failed",
            file=sys.stderr,
        )
        return 1
    print(f"commit-trailer tests: {total} passed, 0 failed")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project", default=".")
    args = parser.parse_args()
    return run(Path(args.project).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
