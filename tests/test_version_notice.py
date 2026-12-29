"""The notice about a newer bundle version, from the cache to every surface.

`fixtures/0.3.0/` is the hook and the budget module as 0.3.0 shipped them. When no
notice is due, the hook's output must equal that copy's, byte for byte.

Nothing here uses the network: a `git` placed first on PATH answers `ls-remote`
from a local repository, fails, or hangs, and passes everything else on.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_record_budget import INSTALLER, BudgetHarness, day, run  # noqa: E402


BASELINE = Path(__file__).resolve().parent / "fixtures/0.3.0/hooks/session-start.py"
GIT = shutil.which("git") or "git"
SOURCE = "https://guardrails.invalid/bundle.git"
SSH_SOURCE = "git@guardrails.invalid:bundle.git"
RESERVE = 600
CLOSING = "\n</workspace-guardrails-context>"
HOUR = 3600
STUB = """#!/bin/sh
case " $* " in
  *" ls-remote "*) ;;
  *) exec "$REAL_GIT" "$@" ;;
esac
printf '%s|%s|%s\\n' "$GIT_TERMINAL_PROMPT" "$GIT_ALLOW_PROTOCOL" "$*" >> "$STUB_LOG"
case "$STUB_MODE" in
  hang) echo $$ > "$STUB_LOG.pid"; exec sleep 60 ;;
  fail) exit 128 ;;
esac
unset GIT_ALLOW_PROTOCOL
exec "$REAL_GIT" ls-remote --tags --refs -- "$STUB_REPO"
"""


def notice(newest: str, pinned: str) -> str:
    return (
        f"Guardrails {newest} is available; this project pins {pinned}. Review its "
        "CHANGELOG entry and update when it fits this repository, or record "
        "skipVersion in agent-guardrails.lock.json to dismiss it. Leave it while "
        "another session's uncommitted records are in the tree."
    )


@unittest.skipIf(os.name == "nt", "the git stub is a shell script")
class VersionHarness(BudgetHarness):
    """A consumer that pins 0.3.0, with its own cache and a stubbed git."""

    def setUp(self) -> None:
        super().setUp()
        temp = tempfile.TemporaryDirectory(prefix="guardrails-version-")
        self.addCleanup(temp.cleanup)
        self.outside = Path(temp.name).resolve()
        self.cache_file = (
            self.outside / "cache" / "agent-workspace-guardrails" / "versions.json"
        )
        self.log = self.outside / "lookups.log"
        self.module = self.agents / "guardrails" / "version_notice.py"
        self.hook = self.agents / "guardrails" / "hooks" / "session-start.py"

        stub = self.outside / "bin" / "git"
        stub.parent.mkdir()
        stub.write_text(STUB, encoding="utf-8")
        stub.chmod(0o755)
        environment = {
            "XDG_CACHE_HOME": str(self.outside / "cache"),
            "AGENT_GUARDRAILS_NO_UPDATE_CHECK": "",
            "CI": "",
            "PATH": f"{stub.parent}{os.pathsep}{os.environ['PATH']}",
            "REAL_GIT": GIT,
            "STUB_LOG": str(self.log),
            "STUB_MODE": "answer",
            "STUB_REPO": str(self.outside / "released"),
        }
        before = {name: os.environ.get(name) for name in environment}
        self.addCleanup(self.restore, before)
        os.environ.update(environment)
        self.pin("0.3.0", SOURCE)

    @staticmethod
    def restore(before: dict[str, str | None]) -> None:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    # ---- helpers -------------------------------------------------------

    def lock(self) -> dict:
        return json.loads(self.text("agent-guardrails.lock.json"))

    def pin(self, version: str, source: str = SOURCE, **extra: object) -> None:
        value = {**self.lock(), "version": version, "source": source, **extra}
        self.write("agent-guardrails.lock.json", json.dumps(value))

    def write_cache(self, value: object) -> None:
        self.cache_file.parent.mkdir(parents=True, exist_ok=True)
        text = value if isinstance(value, str) else json.dumps(value)
        self.cache_file.write_text(text, encoding="utf-8")

    def know(
        self,
        latest: str | None = None,
        installed: str | None = None,
        checked: float = 0,
        attempted: float | None = None,
        source: str = SOURCE,
    ) -> None:
        """Write a cache whose lookups happened that many seconds ago."""
        now = int(time.time())
        entry: dict[str, object] = {
            "checkedAt": now - int(checked),
            "attemptedAt": now - int(checked if attempted is None else attempted),
        }
        if latest:
            entry["latest"] = latest
        cache: dict[str, object] = {"sources": {source: entry}}
        if installed:
            cache["highestInstalled"] = installed
        self.write_cache(cache)

    def cached(self) -> dict:
        return json.loads(self.cache_file.read_text(encoding="utf-8"))

    def entry(self) -> dict:
        return self.cached()["sources"][SOURCE]

    def release(self, *tags: str) -> None:
        repo = self.outside / "released"
        if not repo.exists():
            for command in (
                ["init", str(repo)],
                ["-C", str(repo), "config", "user.email", "r@example.com"],
                ["-C", str(repo), "config", "user.name", "Release"],
                ["-C", str(repo), "config", "commit.gpgsign", "false"],
                ["-C", str(repo), "config", "tag.gpgsign", "false"],
                ["-C", str(repo), "commit", "--allow-empty", "-m", "release"],
            ):
                completed = run([GIT, *command], cwd=self.outside)
                self.assertEqual(completed.returncode, 0, completed.stderr)
        for tag in tags:
            completed = run([GIT, "-C", str(repo), "tag", tag], cwd=self.outside)
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def lookups(self) -> int:
        if not self.log.exists():
            return 0
        return len(self.log.read_text(encoding="utf-8").splitlines())

    def wait_for(self, condition, seconds: float = 15) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            try:
                if condition():
                    return
            except (OSError, ValueError, KeyError):
                pass
            time.sleep(0.02)
        self.fail("timed out waiting for the detached lookup")

    def refresh(self, source: str = SOURCE) -> None:
        """Run what the hook starts, and wait for it."""
        completed = run([sys.executable, "-B", str(self.module), source], cwd=self.project)
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stdout + completed.stderr, "")

    def session(self, source: str = "startup", hook: Path | None = None) -> str:
        completed = run(
            [sys.executable, str(hook or self.hook)],
            cwd=self.project,
            env={"CLAUDE_PROJECT_DIR": str(self.project)},
            stdin=json.dumps({"hook_event_name": "SessionStart", "source": source}),
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(completed.stderr, "")
        return completed.stdout

    def added(self, source: str = "startup") -> str:
        """Return what the hook adds to the 0.3.0 output, "" for nothing."""
        before = self.session(source, BASELINE)
        after = self.session(source)
        if before == after:
            return ""
        context = [
            json.loads(output)["hookSpecificOutput"]["additionalContext"]
            for output in (before, after)
        ]
        start = context[0].removesuffix(CLOSING)
        self.assertTrue(context[1].startswith(start), context[1])
        self.assertTrue(context[1].endswith(CLOSING), context[1])
        return context[1][len(start) : -len(CLOSING)]

    def guardrails(self, *arguments: str) -> subprocess.CompletedProcess[str]:
        script = self.agents / "guardrails" / "bin" / "guardrails"
        return run(
            [sys.executable, str(script), *arguments, "--project", str(self.project)],
            cwd=self.project,
        )

    def version_row(self) -> str:
        completed = self.script("maintain.py", "--check")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rows = [
            line
            for line in completed.stdout.splitlines()
            if line.startswith("guardrails version")
        ]
        self.assertEqual(len(rows), 1, completed.stdout)
        return rows[0]


class SessionVersionTests(VersionHarness):
    def test_new_session_gets_one_line_and_other_sources_none(self) -> None:
        self.know(latest="0.3.1")
        for source in ("startup", "clear"):
            with self.subTest(source=source):
                self.assertEqual(
                    self.added(source), f"\n- {notice('0.3.1', '0.3.0')}"
                )
        for source in ("resume", "fork", "compact"):
            with self.subTest(source=source):
                self.assertEqual(self.added(source), "")
        self.assertEqual(self.lookups(), 0)

    def test_highest_of_installed_and_released_is_announced(self) -> None:
        for latest, installed, expected in (
            ("0.3.1", "0.4.0", "0.4.0"),
            ("0.10.0", "0.9.9", "0.10.0"),
            (None, "0.3.1", "0.3.1"),
        ):
            with self.subTest(latest=latest, installed=installed):
                self.know(latest=latest, installed=installed)
                self.assertIn(notice(expected, "0.3.0"), self.added())

    def test_output_is_0_3_0s_when_no_notice_is_due(self) -> None:
        ssh = {"pin": SSH_SOURCE}
        cases = (
            ("up to date", {"latest": "0.3.0", "installed": "0.3.0"}, {}),
            ("ahead of the release", {"latest": "0.2.9"}, {}),
            ("switched off", {"latest": "9.0.0"}, {"off": "1"}),
            ("in CI", {"latest": "9.0.0"}, {"ci": "true"}),
            ("skipped", {"latest": "0.3.1"}, {"skip": "0.3.1"}),
            ("no cache, ssh source", None, ssh),
        )
        for budget in ("within budget", "over budget"):
            if budget == "over budget":
                for number in range(10):
                    self.handoff(f"{day(40)}-h{number}.md")
                self.index(closed="x" * 10000)
            # The 0.3.0 hook reads neither the cache nor the lock.
            expected = {
                source: self.session(source, BASELINE)
                for source in ("startup", "clear", "resume", "fork", "compact")
            }
            for label, known, how in cases:
                with self.subTest(label, budget=budget):
                    os.environ["AGENT_GUARDRAILS_NO_UPDATE_CHECK"] = how.get("off", "")
                    os.environ["CI"] = how.get("ci", "")
                    self.pin(
                        "0.3.0", how.get("pin", SOURCE), skipVersion=how.get("skip")
                    )
                    self.cache_file.unlink(missing_ok=True)
                    if known is not None:
                        self.know(**known)
                    for source, output in expected.items():
                        self.assertEqual(self.session(source), output, source)
        self.assertEqual(self.lookups(), 0)

    def test_malformed_cache_means_nothing_known(self) -> None:
        self.pin("0.3.0", SSH_SOURCE)
        huge = 10**400
        for text in (
            "",
            "not json",
            "[]",
            "null",
            "[" * 100000,
            '{"highestInstalled": 9, "sources": []}',
            '{"highestInstalled": "9.9.9; rm -rf", "sources": {"%s": 1}}' % SSH_SOURCE,
            '{"sources": {"%s": {"latest": "v9", "checkedAt": %d}}}'
            % (SSH_SOURCE, huge),
        ):
            with self.subTest(text=text[:60]):
                self.write_cache(text)
                self.assertEqual(self.added(), "")
                self.assertEqual(self.lint().stderr, "")
                self.assertIn("skipped", self.version_row())
        self.cache_file.write_bytes(b"\xff\xfe")
        self.assertEqual(self.added(), "")
        self.cache_file.unlink()
        self.cache_file.mkdir()
        self.assertEqual(self.added(), "")

    def test_malformed_lock_gives_no_notice(self) -> None:
        self.know(latest="9.0.0", installed="9.0.0")
        for text in ("", "[]", '{"version": 3}', '{"version": "0.3.0", "source": 1}'):
            with self.subTest(text=text):
                self.write("agent-guardrails.lock.json", text)
                self.assertEqual(self.added(), "")
                self.assertIn("skipped", self.version_row())

    def test_skip_version_silences_up_to_that_version(self) -> None:
        self.know(latest="0.3.2")
        for skip, silent in (
            ("0.3.1", False),
            ("0.3.2", True),
            ("0.4.0", True),
            ("nonsense", False),
            (None, False),
        ):
            with self.subTest(skip=skip):
                self.pin("0.3.0", skipVersion=skip)
                self.assertEqual(self.added() == "", silent)
                self.assertEqual("Guardrails" not in self.lint().stderr, silent)

    def test_line_follows_the_budget_lines(self) -> None:
        for number in range(10):
            self.handoff(f"{day(40)}-h{number}.md")
        self.know(latest="0.3.1")
        self.assertEqual(self.added(), f"\n- {notice('0.3.1', '0.3.0')}")

    def test_line_is_left_out_whole_when_the_reserve_is_used_up(self) -> None:
        for number in range(10):
            self.handoff(f"{day(40)}-h{number}.md")
        self.index(closed="x" * 10000)
        self.know(latest="0.3.1")
        plain = self.session("resume")
        self.assertNotEqual(self.added(), "")
        after = self.session()
        self.assertLessEqual(len(after) - len(plain), RESERVE + 10)

        index = self.agents / "memory" / "INDEX.md"
        index.write_text(self.text(".agents/memory/INDEX.md") + "a" * 8000)
        self.assertEqual(self.added(), "")
        self.assertIn("Guardrails 0.3.1 is available", self.lint().stderr)

    def test_broken_module_leaves_the_budget_lines(self) -> None:
        for number in range(10):
            self.handoff(f"{day(40)}-h{number}.md")
        for label, text in (
            ("does not parse", "def (\n"),
            ("exits on import", "raise SystemExit(3)\n"),
            ("never returns", "import time\ntime.sleep(60)\n"),
        ):
            with self.subTest(label):
                self.module.write_text(text, encoding="utf-8")
                self.assertEqual(self.added(), "")
                self.assertIn("Over budget", self.session())


class LookupTests(VersionHarness):
    def test_stale_cache_is_refreshed_for_the_next_session(self) -> None:
        self.release("v0.3.0", "v0.3.1")
        self.assertEqual(self.added(), "")
        self.wait_for(lambda: self.entry()["latest"] == "0.3.1")
        self.assertEqual(self.added(), f"\n- {notice('0.3.1', '0.3.0')}")
        self.assertEqual(self.lookups(), 1)
        prompt, protocol, arguments = self.log.read_text().strip().split("|")
        self.assertEqual((prompt, protocol), ("0", "https"))
        self.assertTrue(
            arguments.endswith(f"ls-remote --tags --refs -- {SOURCE}"), arguments
        )
        self.assertEqual(list(self.project.rglob("*.pyc")), [])
        self.assertEqual(list(self.project.rglob("versions.json")), [])

    def test_stale_notice_is_still_shown_while_refreshing(self) -> None:
        self.know(latest="0.3.1", checked=25 * HOUR)
        self.release("v0.3.2")
        self.assertIn("Guardrails 0.3.1 is available", self.session())
        self.wait_for(lambda: self.entry()["latest"] == "0.3.2")

    def test_only_a_new_session_starts_a_lookup(self) -> None:
        self.release("v0.3.1")
        for source in ("resume", "fork", "compact"):
            self.session(source)
        self.lint()
        self.version_row()
        time.sleep(0.5)
        self.assertEqual(self.lookups(), 0)
        self.assertFalse(self.cache_file.exists())

    def test_one_lookup_a_day_and_one_failure_an_hour(self) -> None:
        self.release("v0.3.1")
        for checked, attempted, expected in (
            (23 * HOUR, 23 * HOUR, 0),
            (25 * HOUR, 25 * HOUR, 1),
            (25 * HOUR, 0.9 * HOUR, 0),
            (25 * HOUR, 1.1 * HOUR, 1),
            (-HOUR, -HOUR, 1),
        ):
            with self.subTest(checked=checked, attempted=attempted):
                self.log.unlink(missing_ok=True)
                self.know(checked=checked, attempted=attempted)
                self.refresh()
                self.assertEqual(self.lookups(), expected)

    def test_failed_lookup_keeps_what_was_known_and_backs_off(self) -> None:
        os.environ["STUB_MODE"] = "fail"
        self.know(latest="0.3.1", checked=25 * HOUR)
        before = self.entry()
        self.refresh()
        after = self.entry()
        self.assertEqual(after["latest"], "0.3.1")
        self.assertEqual(after["checkedAt"], before["checkedAt"])
        self.assertGreater(after["attemptedAt"], before["attemptedAt"])
        self.refresh()
        self.assertEqual(self.lookups(), 1)

    def test_missing_git_is_a_failed_lookup(self) -> None:
        empty = self.outside / "empty"
        empty.mkdir()
        os.environ["PATH"] = str(empty)
        self.refresh()
        self.assertNotIn("checkedAt", self.entry())

    def test_other_sources_are_never_contacted(self) -> None:
        for source in (
            SSH_SOURCE,
            "ssh://git@guardrails.invalid/bundle.git",
            "http://guardrails.invalid/bundle.git",
            str(self.outside / "released"),
            "--upload-pack=touch",
            "https://guardrails.invalid/a b",
        ):
            with self.subTest(source=source):
                self.pin("0.3.0", source)
                self.session()
                self.refresh(source)
                self.assertFalse(self.cache_file.exists())
        time.sleep(0.5)
        self.assertEqual(self.lookups(), 0)

    def test_off_switch_and_ci_stop_everything(self) -> None:
        self.release("v0.3.1")
        for name in ("AGENT_GUARDRAILS_NO_UPDATE_CHECK", "CI"):
            with self.subTest(name):
                os.environ[name] = "1"
                self.know(latest="0.3.1", checked=25 * HOUR)
                self.assertEqual(self.added(), "")
                self.refresh()
                self.assertEqual(self.lint().stderr, "")
                self.assertIn("skipped", self.version_row())
                verified = self.guardrails("verify", "--latest")
                self.assertIn("nothing looked up", verified.stdout)
                self.assertNotIn("0.3.1", verified.stdout)
                os.environ[name] = ""
        self.assertEqual(self.lookups(), 0)

    def test_unwritable_cache_means_no_lookup(self) -> None:
        self.write_cache({})
        shutil.rmtree(self.outside / "cache")
        (self.outside / "cache").write_text("a file, not a folder")
        self.assertEqual(self.added(), "")
        self.refresh()
        self.assertEqual(self.lookups(), 0)

    def test_hook_does_not_wait_for_a_lookup_that_hangs(self) -> None:
        os.environ["STUB_MODE"] = "hang"
        pid_file = Path(f"{self.log}.pid")
        self.know(latest="0.3.1", checked=25 * HOUR)
        started = time.monotonic()
        # run() also waits for the end of stdout, which a child could hold open.
        output = self.session()
        elapsed = time.monotonic() - started
        self.wait_for(lambda: pid_file.read_text().strip() != "")
        pid = int(pid_file.read_text())
        os.kill(pid, 0)  # still hanging, so the hook cannot have waited for it
        os.killpg(pid, signal.SIGKILL)
        # The hook's own guard ends a wait after 4 seconds and drops the notice.
        self.assertLess(elapsed, 3)
        self.assertIn("Guardrails 0.3.1 is available", output)

    def test_lookup_that_hangs_is_killed_and_counts_as_failed(self) -> None:
        os.environ["STUB_MODE"] = "hang"
        code = (
            "import sys; sys.path.insert(0, sys.argv[1]); import version_notice as v; "
            "v.LOOKUP_SECONDS = 1; v.look_up_if_due(sys.argv[2])"
        )
        folder = str(self.module.parent)
        completed = run(
            [sys.executable, "-B", "-c", code, folder, SOURCE], cwd=self.project
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(list(self.entry()), ["attemptedAt"])
        with self.assertRaises(ProcessLookupError):
            os.kill(int(Path(f"{self.log}.pid").read_text()), 0)

    def test_only_release_tags_count(self) -> None:
        self.release(
            "v0.3.9",
            "v0.3.10",
            "v0.4.0-rc1",
            "v1.0",
            "v1.2.3.4",
            "1.0.0",
            "vv2.0.0",
            "xv3.0.0",
            "v4.0.x",
            "release/v5.0.0",
            "v6.0.\N{ARABIC-INDIC DIGIT ONE}",
            "v7.0.0;id",
            "v8.0.99999999999999999999",
        )
        self.refresh()
        self.assertEqual(self.entry()["latest"], "0.3.10")

    def test_answer_without_a_release_counts_as_looked_up(self) -> None:
        self.release("nightly")
        self.refresh()
        self.assertNotIn("latest", self.entry())
        self.refresh()
        self.assertEqual(self.lookups(), 1)

    def test_git_configuration_cannot_turn_the_lookup_into_ssh(self) -> None:
        """Real git, against a closed local port: it must not fall back to SSH."""
        os.environ["PATH"] = os.environ["PATH"].split(os.pathsep, 1)[1]
        source = "https://127.0.0.1:1/bundle.git"
        touched = self.outside / "ssh-was-used"
        for rewritten in ("https://127.0.0.1:1/", source):
            with self.subTest(rewritten=rewritten):
                config = self.outside / "gitconfig"
                config.write_text(
                    f'[url "ssh://git@127.0.0.1:1/"]\n\tinsteadOf = {rewritten}\n'
                )
                environment = {
                    "GIT_CONFIG_GLOBAL": str(config),
                    "GIT_SSH_COMMAND": f"touch '{touched}'; false",
                    "no_proxy": "*",
                }
                run(
                    [GIT, "ls-remote", source], cwd=self.outside, env=environment
                )
                self.assertTrue(touched.exists(), "the rewrite is not in effect")
                touched.unlink()
                self.cache_file.unlink(missing_ok=True)
                completed = run(
                    [sys.executable, "-B", str(self.module), source],
                    cwd=self.project,
                    env=environment,
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                self.assertIn("attemptedAt", self.cached()["sources"][source])
                self.assertFalse(touched.exists())

    def test_default_cache_folder_and_a_relative_one(self) -> None:
        home = self.outside / "home"
        home.mkdir()
        os.environ["STUB_MODE"] = "fail"
        for value in ("", "relative/cache"):
            with self.subTest(value=value):
                completed = run(
                    [sys.executable, "-B", str(self.module), SOURCE],
                    cwd=self.project,
                    env={"XDG_CACHE_HOME": value, "HOME": str(home)},
                )
                self.assertEqual(completed.returncode, 0, completed.stderr)
                folder = home / ".cache" / "agent-workspace-guardrails"
                self.assertEqual(
                    [path.name for path in folder.iterdir()], ["versions.json"]
                )
                shutil.rmtree(home / ".cache")
        self.assertFalse((self.project / "relative").exists())


class CommandTests(VersionHarness):
    def install(self, command: str = "update") -> None:
        completed = run(
            [
                sys.executable,
                str(INSTALLER),
                command,
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def bundle_version(self) -> str:
        return self.text(".agents/guardrails/VERSION").strip()

    def test_lint_warns_and_passes(self) -> None:
        self.know(latest="0.3.1")
        result = self.lint()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stderr,
            f"guardrails-lint warning: {notice('0.3.1', '0.3.0')}\n",
        )

    def test_maintain_row(self) -> None:
        self.assertIn("no newer one looked up yet", self.version_row())
        self.know(latest="0.3.1", checked=25 * HOUR)
        self.assertRegex(self.version_row(), r"0\.3\.0 +newest known 0\.3\.1 +warning$")
        self.pin("0.3.0", skipVersion="0.3.1")
        self.assertRegex(self.version_row(), r"newer one skipped .* ok$")
        self.pin("0.3.1")
        self.assertRegex(self.version_row(), r"0\.3\.1 +newest known 0\.3\.1 +ok$")
        self.assertEqual(self.lookups(), 0)

    def test_verify_latest_looks_up_despite_a_fresh_cache(self) -> None:
        pinned = self.bundle_version()
        self.pin(pinned)
        self.know(latest=pinned)
        self.release("v99.0.0")
        verified = self.guardrails("verify", "--latest")
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn(
            f"newest release 99.0.0; this project pins {pinned}\n", verified.stdout
        )
        self.assertIn("Guardrails 99.0.0 is available", verified.stderr)
        self.assertEqual(self.entry()["latest"], "99.0.0")
        self.assertEqual(list(self.project.rglob("*.pyc")), [])

        os.environ["STUB_MODE"] = "fail"
        verified = self.guardrails("verify", "--latest")
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn("could not be looked up", verified.stdout)
        self.assertEqual(self.entry()["latest"], "99.0.0")

        looked_up = self.lookups()
        self.pin(pinned, SSH_SOURCE)
        verified = self.guardrails("verify", "--latest")
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertIn("SSH is not used", verified.stdout)
        self.assertEqual(self.lookups(), looked_up)

    def test_plain_verify_accepts_skip_version_and_stays_offline(self) -> None:
        self.pin(self.bundle_version(), skipVersion="99.0.0")
        verified = self.guardrails("verify")
        self.assertEqual(verified.returncode, 0, verified.stderr)
        self.assertEqual(self.lookups(), 0)

    def test_install_and_update_raise_the_highest_installed_version(self) -> None:
        version = self.bundle_version()
        for command in ("install", "update"):
            for known, expected in (
                (None, version),
                ("0.0.1", version),
                ("99.0.0", "99.0.0"),
                ("broken", version),
            ):
                with self.subTest(command, known=known):
                    self.know(latest="0.0.2", installed=known)
                    self.install(command)
                    self.assertEqual(self.cached()["highestInstalled"], expected)
                    self.assertEqual(self.entry()["latest"], "0.0.2")

    def test_update_without_a_usable_cache_succeeds(self) -> None:
        (self.outside / "cache").write_text("a file, not a folder")
        self.install()
        self.assertEqual((self.outside / "cache").read_text(), "a file, not a folder")

    def test_failed_install_leaves_the_cache_alone(self) -> None:
        self.write(".agents/plans/2026-01-01-bad.md", "# No status\n")
        completed = run(
            [
                sys.executable,
                str(INSTALLER),
                "update",
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(completed.returncode, 1)
        self.assertFalse(self.cache_file.exists())

    def test_update_keeps_a_higher_skip_version_only(self) -> None:
        version = self.bundle_version()
        for skip, kept in (
            ("99.0.0", True),
            (version, False),
            ("0.0.1", False),
            ("nonsense", False),
        ):
            with self.subTest(skip=skip):
                self.pin("0.3.0", skipVersion=skip)
                self.install()
                lock = self.lock()
                self.assertEqual(lock["version"], version)
                self.assertEqual(lock.get("skipVersion"), skip if kept else None)

    def test_unknown_cache_keys_survive(self) -> None:
        self.write_cache({"later": {"a": 1}, "sources": {"https://other/": {"b": 2}}})
        self.release("v0.3.1")
        self.refresh()
        self.install()
        cached = self.cached()
        self.assertEqual(cached["later"], {"a": 1})
        self.assertEqual(cached["sources"]["https://other/"], {"b": 2})
        self.assertEqual(
            [path.name for path in self.cache_file.parent.iterdir()], ["versions.json"]
        )


# Imported for their helpers only; their own module already runs its tests.
del BudgetHarness, VersionHarness


if __name__ == "__main__":
    unittest.main()
