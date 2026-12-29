"""Behavioural parity with the native .agents guardrails this bundle came from.

Asserts what a consumer actually experiences rather than what the source says:
real `git commit` calls, every secret pattern, each drift the native negative
suite injects, and the measured size of the session injection.

Secret fixtures are assembled at runtime from fragments. A literal that matches
one of the patterns would make this file unstageable through the very hook it
tests.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolation  # noqa: E402, F401  (no network, no real user cache)


REPO = Path(__file__).resolve().parents[1]
INSTALLER = REPO / "installer" / "guardrails.py"
PLUGIN = REPO / "plugins" / "agent-workspace-guardrails"
SESSION_CONTEXT_LIMIT = 6000

# (label, staged line) — each line matches exactly one hook pattern.
SECRET_FIXTURES = (
    ("aws access key", "AKIA" + "A" * 16),
    ("github token", "gh" + "p_" + "b" * 24),
    ("gitlab token", "glpat" + "-" + "c" * 24),
    ("anthropic key", "sk-" + "ant-" + "d" * 24),
    ("private key", "-----BEGIN " + "RSA PRIVATE KEY" + "-----"),
    ("slack token", "xox" + "b-" + "1" * 16),
    ("jwt", "ey" + "J" + "e" * 32 + "." + "f" * 24 + "."),
    ("bearer header", "Authorization: " + "Bearer " + "g" * 32),
)
ROLLOUT = (
    '{"type":"turn_context","payload":{"model":"gpt-5.6-terra","effort":"medium"}}\n'
    '{"type":"turn_context","payload":{"model":"gpt-5.6-sol","effort":"xhigh"}}\n'
)
ACTIVE_IDENTITY = "Co-Authored-By: Codex GPT-5.6-Sol(Extra High)"
HUMAN_KEYS = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CODEX_TRANSCRIPT_PATH",
    "GEMINI_CLI",
    "AGENT_COMMIT",
)


def run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
    for key in HUMAN_KEYS:
        merged.pop(key, None)
    if env:
        merged.update(env)
    return subprocess.run(
        command,
        cwd=cwd,
        env=merged,
        check=False,
        capture_output=True,
        text=True,
    )


class ParityHarness(unittest.TestCase):
    """A scratch consumer with one compliant sibling repo, as the native suite has."""

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="guardrails-parity-")
        self.project = Path(self.temp.name)
        self.init_repo(self.project)
        self.sibling = self.make_sibling("good-repo")
        installed = run(
            [
                sys.executable,
                str(INSTALLER),
                "install",
                "--project",
                str(self.project),
                "--no-claude-native",
                "--workspace-mode",
                "multi-repo",
            ],
            cwd=REPO,
        )
        self.assertEqual(installed.returncode, 0, installed.stderr)
        self.seed_lifecycle()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def init_repo(self, path: Path) -> None:
        path.mkdir(parents=True, exist_ok=True)
        for command in (
            ["git", "init", "-b", "main"],
            ["git", "config", "user.email", "parity@example.com"],
            ["git", "config", "user.name", "Parity"],
            ["git", "config", "commit.gpgsign", "false"],
        ):
            completed = run(command, cwd=path)
            self.assertEqual(completed.returncode, 0, completed.stderr)

    def make_sibling(self, name: str) -> Path:
        sibling = self.project / name
        self.init_repo(sibling)
        (sibling / "AGENTS.md").write_text(
            f"# Agent Instructions — {name}\n\n"
            "Read the workspace root `../AGENTS.md` first.\n",
            encoding="utf-8",
        )
        (sibling / "CLAUDE.md").write_text(
            "# Claude Project Entry\n\nRead `AGENTS.md` first.\n",
            encoding="utf-8",
        )
        run(
            [
                "git",
                "config",
                "core.hooksPath",
                str((self.project / ".githooks").resolve()),
            ],
            cwd=sibling,
        )
        return sibling

    def seed_lifecycle(self) -> None:
        """Give the sandbox the lifecycle files a real consumer accumulates."""
        agents = self.project / ".agents"
        (agents / "handoffs" / "2026-01-02-first.md").write_text(
            "# First handoff\n", encoding="utf-8"
        )
        (agents / "handoffs" / "LATEST.md").write_text(
            "# Latest handoff\n\nFile: 2026-01-02-first.md\n"
            "Summary: sandbox baseline.\n",
            encoding="utf-8",
        )
        plan = agents / "plans" / "2026-01-02-example.md"
        plan.write_text("# Plan\n\n## Status\n\nDone\n", encoding="utf-8")
        index = agents / "plans" / "INDEX.md"
        index.write_text(
            index.read_text(encoding="utf-8")
            + "\n| `2026-01-02-example.md` | Done | sandbox baseline |\n",
            encoding="utf-8",
        )

    # ---- helpers -------------------------------------------------------

    def lint(self, project: Path | None = None) -> subprocess.CompletedProcess[str]:
        target = project or self.project
        return run(
            [
                sys.executable,
                str(target / ".agents" / "guardrails" / "lint.py"),
                "--project",
                str(target),
            ],
            cwd=target,
        )

    def assert_lint_clean(self, note: str = "") -> None:
        result = self.lint()
        self.assertEqual(result.returncode, 0, f"{note}\n{result.stderr}")

    def assert_lint_blocks(self, expected: str, label: str) -> None:
        result = self.lint()
        self.assertEqual(result.returncode, 1, f"{label} was not blocked")
        self.assertIn(expected, result.stderr, label)

    def commit(
        self,
        message: str,
        *,
        env: dict[str, str] | None = None,
        repo: Path | None = None,
    ) -> subprocess.CompletedProcess[str]:
        return run(
            ["git", "commit", "-m", message],
            cwd=repo or self.project,
            env=env,
        )

    def stage(self, relative: str, content: str, repo: Path | None = None) -> None:
        target = (repo or self.project) / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        added = run(["git", "add", relative], cwd=repo or self.project)
        self.assertEqual(added.returncode, 0, added.stderr)


class RealCommitParity(ParityHarness):
    def test_agent_commit_without_a_trailer_is_rejected(self) -> None:
        self.stage("note.txt", "content\n")
        blocked = self.commit("Subject only", env={"CLAUDECODE": "1"})
        self.assertEqual(blocked.returncode, 1)
        self.assertIn(
            "required trailer is missing", blocked.stdout + blocked.stderr
        )

        allowed = self.commit(
            "Subject\n\nCo-Authored-By: Claude Opus 5[1m](Max)",
            env={"CLAUDECODE": "1"},
        )
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)

    def test_human_commit_escape_hatch_skips_the_trailer(self) -> None:
        self.stage("human.txt", "content\n")
        allowed = self.commit("Human subject", env={"HUMAN_COMMIT": "1"})
        self.assertEqual(allowed.returncode, 0, allowed.stdout + allowed.stderr)

    def test_codex_commit_requires_the_active_turn_identity(self) -> None:
        rollout = self.project / "rollout.jsonl"
        rollout.write_text(ROLLOUT, encoding="utf-8")
        codex = {
            "CODEX_THREAD_ID": "parity",
            "CODEX_TRANSCRIPT_PATH": str(rollout),
            "CODEX_SANDBOX": "workspace-write",
        }
        self.stage("codex.txt", "content\n")
        remembered = self.commit(
            "Subject\n\nCo-Authored-By: Codex GPT-5(High)", env=codex
        )
        self.assertEqual(remembered.returncode, 1)
        self.assertIn(
            f"Expected final line: {ACTIVE_IDENTITY}",
            remembered.stdout + remembered.stderr,
        )

        exact = self.commit(f"Subject\n\n{ACTIVE_IDENTITY}", env=codex)
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)

    def test_every_secret_pattern_blocks_and_every_pragma_passes(self) -> None:
        for label, secret in SECRET_FIXTURES:
            with self.subTest(pattern=label):
                self.stage("fixture.txt", secret + "\n")
                hook = run(
                    [str(self.project / ".githooks" / "pre-commit")],
                    cwd=self.project,
                )
                self.assertEqual(hook.returncode, 1, f"{label} was not blocked")
                self.assertIn("possible secret", hook.stderr)

                self.stage(
                    "fixture.txt",
                    f"{secret}  # pragma: allowlist secret\n",
                )
                allowed = run(
                    [str(self.project / ".githooks" / "pre-commit")],
                    cwd=self.project,
                )
                self.assertEqual(
                    allowed.returncode,
                    0,
                    f"{label} pragma was not honoured: {allowed.stderr}",
                )

    def test_secret_scan_reaches_a_governed_sibling_repo(self) -> None:
        secret = SECRET_FIXTURES[0][1]
        self.stage("leak.txt", secret + "\n", repo=self.sibling)
        blocked = run(
            [str(self.project / ".githooks" / "pre-commit")], cwd=self.sibling
        )
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("possible secret", blocked.stderr)

    def test_clean_commit_in_a_governed_sibling_repo_succeeds(self) -> None:
        """A sibling has no .agents/ of its own; that must not abort its commits.

        Regression: the managed pre-commit ran the structural lint against
        `git rev-parse --show-toplevel`, which is the *sibling* root when the
        commit happens there, so every multi-repo sibling commit died on a
        missing lint.py.
        """
        self.stage("note.txt", "content\n", repo=self.sibling)
        allowed = self.commit(
            "Subject\n\nCo-Authored-By: Claude Opus 5[1m](Max)",
            env={"CLAUDECODE": "1"},
            repo=self.sibling,
        )
        self.assertEqual(
            allowed.returncode,
            0,
            f"sibling commit was blocked: {allowed.stdout}{allowed.stderr}",
        )
        self.assertNotIn("lint.py", allowed.stdout + allowed.stderr)

    def test_codex_trailer_is_still_enforced_in_a_governed_sibling_repo(self) -> None:
        """The Codex check must reach siblings, not be skipped there.

        Regression, same root cause as the lint failure above but needing the
        opposite fix: commit-msg resolved its helper against
        `git rev-parse --show-toplevel`, so in a sibling it looked for
        `.agents/guardrails/hooks/codex-commit-trailer.sh` under the *sibling*
        and died reporting that the model could not be resolved. Guarding the
        call would have stopped enforcing attribution in exactly the repos an
        agent commits to, so the helper is resolved from the hook's own location
        instead — and both halves of the check still work here.
        """
        rollout = self.sibling / "rollout.jsonl"
        rollout.write_text(ROLLOUT, encoding="utf-8")
        codex = {
            "CODEX_THREAD_ID": "parity-sibling",
            "CODEX_TRANSCRIPT_PATH": str(rollout),
            "CODEX_SANDBOX": "workspace-write",
        }

        self.stage("codex.txt", "content\n", repo=self.sibling)
        remembered = self.commit(
            "Subject\n\nCo-Authored-By: Codex GPT-5(High)",
            env=codex,
            repo=self.sibling,
        )
        self.assertEqual(remembered.returncode, 1)
        output = remembered.stdout + remembered.stderr
        self.assertIn(f"Expected final line: {ACTIVE_IDENTITY}", output)
        self.assertNotIn("could not be resolved", output)

        exact = self.commit(
            f"Subject\n\n{ACTIVE_IDENTITY}", env=codex, repo=self.sibling
        )
        self.assertEqual(exact.returncode, 0, exact.stdout + exact.stderr)


class MutationParity(ParityHarness):
    """Every drift the native negative suite injects, plus bundle-only ones."""

    def test_baseline_sandbox_is_clean(self) -> None:
        self.assert_lint_clean("freshly installed sandbox")

    def test_new_sibling_repo_with_hooks_never_installed(self) -> None:
        new = self.make_sibling("new-repo")
        run(["git", "config", "--unset", "core.hooksPath"], cwd=new)
        self.assert_lint_blocks(
            "git hooks NOT installed in new-repo", "unprotected sibling"
        )

    def test_sibling_hooks_path_pointing_elsewhere(self) -> None:
        new = self.make_sibling("new-repo")
        run(["git", "config", "core.hooksPath", "/elsewhere/hooks"], cwd=new)
        self.assert_lint_blocks("does not point at", "sibling pointing elsewhere")

    def test_project_repo_itself_missing_hooks(self) -> None:
        run(["git", "config", "--unset", "core.hooksPath"], cwd=self.project)
        self.assert_lint_blocks(
            "core.hooksPath does not point to project .githooks",
            "project without hooks",
        )

    def test_sibling_repo_with_no_agents_file(self) -> None:
        new = self.make_sibling("new-repo")
        (new / "AGENTS.md").unlink()
        result = self.lint()
        self.assertEqual(result.returncode, 0, "should warn, not fail")
        self.assertIn("new-repo/ has no AGENTS.md", result.stderr)

    def test_sibling_agents_file_without_back_pointer(self) -> None:
        new = self.make_sibling("new-repo")
        (new / "AGENTS.md").write_text(
            "# standalone rules, no back-pointer\n", encoding="utf-8"
        )
        result = self.lint()
        self.assertEqual(result.returncode, 0, "should warn, not fail")
        self.assertIn("has no workspace back-pointer", result.stderr)

    def test_sibling_adapter_drift(self) -> None:
        new = self.make_sibling("new-repo")
        (new / "CLAUDE.md").write_text(
            "padding line to exceed the 200B adapter cap\n" * 20,
            encoding="utf-8",
        )
        result = self.lint()
        self.assertEqual(result.returncode, 0, "should warn, not fail")
        self.assertIn("adapters must stay a symlink", result.stderr)

    def test_non_git_directory_beside_the_project_is_ignored(self) -> None:
        (self.project / "not-a-repo" / "nested").mkdir(parents=True)
        self.assert_lint_clean("plain directory beside the project")

    def test_memory_file_missing_from_the_index(self) -> None:
        (self.project / ".agents" / "memory" / "2026-01-01-unindexed.md").write_text(
            "- placeholder\n", encoding="utf-8"
        )
        self.assert_lint_blocks(
            "memory/INDEX.md missing memory/2026-01-01-unindexed.md",
            "unindexed memory file",
        )

    def test_index_referencing_a_missing_file(self) -> None:
        index = self.project / ".agents" / "memory" / "INDEX.md"
        index.write_text(
            index.read_text(encoding="utf-8")
            + "\n- pointer to nothing: memory/ghost-note.md\n",
            encoding="utf-8",
        )
        self.assert_lint_blocks(
            "references missing file: memory/ghost-note.md", "dangling index entry"
        )

    def test_plan_with_no_status_section(self) -> None:
        (self.project / ".agents" / "plans" / "2026-01-01-statusless.md").write_text(
            "# Plan without status\n", encoding="utf-8"
        )
        self.assert_lint_blocks("has no ## Status", "statusless plan")

    def test_handoff_from_a_newer_day_than_the_pointer(self) -> None:
        (self.project / ".agents" / "handoffs" / "2099-01-01-newer.md").write_text(
            "# Handoff newer than LATEST\n", encoding="utf-8"
        )
        self.assert_lint_blocks(
            "newer handoff(s) exist from 2099-01-01", "stale LATEST pointer"
        )

    def test_same_day_handoff_sorting_before_the_pointer_is_allowed(self) -> None:
        """Day granularity, not lexicographic order, or filenames get 'z-' hacks."""
        (
            self.project / ".agents" / "handoffs" / "2026-01-02-aaa-same-day.md"
        ).write_text("# Same-day sibling handoff\n", encoding="utf-8")
        self.assert_lint_clean("same-day handoff before the pointer target")

    def test_root_adapter_replaced_by_a_fat_file(self) -> None:
        (self.project / "CLAUDE.md").write_text(
            "root adapter must not carry rules\n" * 20, encoding="utf-8"
        )
        self.assert_lint_blocks(
            "adapters must be a symlink or <=200B pointer", "fat root adapter"
        )

    def test_narrowed_codex_matcher_is_blocked(self) -> None:
        """Bundle-only: a startup-only matcher drops resumed sessions."""
        hooks = self.project / ".codex" / "hooks.json"
        config = json.loads(hooks.read_text(encoding="utf-8"))
        config["hooks"]["SessionStart"][0]["matcher"] = "startup"
        hooks.write_text(json.dumps(config, indent=2), encoding="utf-8")
        self.assert_lint_blocks(
            "must inject a session-start hook for", "narrowed Codex matcher"
        )

    def test_commit_hook_no_longer_referencing_the_trailer_helper(self) -> None:
        """Bundle-only: the hook must keep deferring to the helper."""
        hook = self.project / ".githooks" / "commit-msg"
        hook.write_text(
            hook.read_text(encoding="utf-8").replace(
                "codex-commit-trailer.sh", "some-other-helper.sh"
            ),
            encoding="utf-8",
        )
        self.assert_lint_blocks(
            "does not enforce the active Codex identity", "unhooked trailer helper"
        )

    def test_deleted_trailer_regression_suite_is_blocked(self) -> None:
        """Bundle-only: the suite has to ship, or nothing proves the rule holds."""
        (
            self.project / ".agents" / "guardrails" / "tests" / "commit-trailer.py"
        ).unlink()
        self.assert_lint_blocks(
            "guardrails/tests/commit-trailer.py is missing", "deleted trailer suite"
        )

    def test_sandbox_is_clean_again_after_every_injection(self) -> None:
        self.assert_lint_clean("final state")


class InjectionParity(ParityHarness):
    def session_payload(self, hook: Path) -> dict:
        completed = run(
            [sys.executable, str(hook)],
            cwd=self.project,
            env={"CLAUDE_PROJECT_DIR": str(self.project)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout)

    def test_session_injection_is_non_empty_and_within_the_limit(self) -> None:
        hook = self.project / ".agents" / "guardrails" / "hooks" / "session-start.py"
        context = self.session_payload(hook)["hookSpecificOutput"][
            "additionalContext"
        ]
        self.assertGreater(len(context), 0)
        self.assertLessEqual(len(context), SESSION_CONTEXT_LIMIT)
        self.assertIn("Live project state", context)

    def registered_commands(self, adapter: Path) -> list[str]:
        """Session-start commands an agent would actually run, per adapter."""
        if not adapter.is_file():
            return []
        try:
            config = json.loads(adapter.read_text(encoding="utf-8"))
        except ValueError:
            return []
        commands = []
        groups = config.get("hooks", {}).get("SessionStart", [])
        for group in groups if isinstance(groups, list) else []:
            for hook in group.get("hooks", []) if isinstance(group, dict) else []:
                command = hook.get("command", "") if isinstance(hook, dict) else ""
                if command:
                    commands.append(command)
        return commands

    def effective_injectors(self, adapter: Path) -> list[str]:
        """Run each registered command and keep those that emit context."""
        emitting = []
        for command in self.registered_commands(adapter):
            completed = run(
                ["bash", "-c", command],
                cwd=self.project,
                env={"CLAUDE_PROJECT_DIR": str(self.project)},
            )
            if completed.returncode != 0:
                continue
            try:
                payload = json.loads(completed.stdout or "{}")
            except ValueError:
                continue
            if payload.get("hookSpecificOutput", {}).get("additionalContext"):
                emitting.append(command)
        return emitting

    def test_each_surface_has_exactly_one_effective_injector(self) -> None:
        """R1 guard: what a session receives, counted per adapter, not per file.

        Three bundled copies of the hook exist, but only registered commands
        run, and the duplicated injection R1 caused was two registered
        commands both emitting into one Claude session.
        """
        codex = self.effective_injectors(self.project / ".codex" / "hooks.json")
        self.assertEqual(len(codex), 1, f"Codex injectors: {codex}")

        claude = self.effective_injectors(
            self.project / ".claude" / "settings.json"
        )
        self.assertLessEqual(len(claude), 1, f"Claude injectors: {claude}")

    def test_a_project_owned_hook_leaves_one_injector_per_surface(self) -> None:
        """The adopted-consumer shape that regressed: both layers registered."""
        legacy = self.project / ".agents" / "hooks" / "session-start.sh"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(
            "#!/usr/bin/env bash\n"
            'printf \'{"hookSpecificOutput":{"hookEventName":"SessionStart",\''
            '\n'
            'printf \'"additionalContext":"<project-rules/>"}}\'\n',
            encoding="utf-8",
        )
        legacy.chmod(0o755)
        codex = self.project / ".codex" / "hooks.json"
        config = json.loads(codex.read_text(encoding="utf-8"))
        config["hooks"]["SessionStart"].append(
            {
                "matcher": "startup|resume|clear|compact",
                "hooks": [
                    {
                        "type": "command",
                        "command": '"$(git rev-parse --show-toplevel)"'
                        "/.agents/hooks/session-start.sh",
                    }
                ],
            }
        )
        codex.write_text(json.dumps(config, indent=2), encoding="utf-8")

        emitting = self.effective_injectors(codex)
        self.assertEqual(
            len(emitting),
            1,
            f"expected the project hook to be the only injector, got: {emitting}",
        )
        self.assertIn("session-start.sh", emitting[0])

    def test_project_owned_hook_takes_over_every_bundled_injector(self) -> None:
        legacy = self.project / ".agents" / "hooks" / "session-start.sh"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text("#!/usr/bin/env bash\nprintf '{}'\n", encoding="utf-8")
        legacy.chmod(0o755)
        for name in (
            self.project / ".agents" / "guardrails" / "hooks" / "session-start.py",
            self.project
            / ".agents"
            / "plugins"
            / "agent-workspace-guardrails"
            / "hooks"
            / "session-start.py",
        ):
            self.assertEqual(self.session_payload(name), {}, str(name))

    def test_multi_repo_session_warning_names_unprotected_repos(self) -> None:
        new = self.make_sibling("new-repo")
        run(["git", "config", "--unset", "core.hooksPath"], cwd=new)
        hook = self.project / ".agents" / "guardrails" / "hooks" / "session-start.py"
        context = self.session_payload(hook)["hookSpecificOutput"][
            "additionalContext"
        ]
        self.assertIn("WARNING", context)
        self.assertIn("new-repo", context)

    def test_antigravity_injects_on_the_first_invocation_only(self) -> None:
        hook = PLUGIN / "hooks" / "antigravity-pre-invocation.py"
        first = subprocess.run(
            [sys.executable, str(hook)],
            cwd=self.project,
            input=json.dumps(
                {"invocationNum": 0, "workspacePaths": [str(self.project)]}
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(first.returncode, 0, first.stderr)
        payload = json.loads(first.stdout)
        message = payload["injectSteps"][0]["ephemeralMessage"]
        self.assertIn("<workspace-guardrails-context>", message)
        self.assertIn("Rules index", message)

        later = subprocess.run(
            [sys.executable, str(hook)],
            cwd=self.project,
            input=json.dumps(
                {"invocationNum": 1, "workspacePaths": [str(self.project)]}
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(later.returncode, 0, later.stderr)
        self.assertEqual(json.loads(later.stdout), {})

    def test_antigravity_command_runs_from_the_installed_plugin_folder(self) -> None:
        """`agy plugin validate`: hook commands run in the plugin folder."""
        plugin = self.project / ".agents" / "plugins" / PLUGIN.name
        hooks = json.loads((plugin / "hooks.json").read_text(encoding="utf-8"))
        entry = hooks["workspace-guardrails-context"]["PreInvocation"][0]
        for event in (
            {"invocationNum": 0, "workspacePaths": [str(self.project)]},
            {"invocationNum": 0},
        ):
            completed = subprocess.run(
                entry["command"],
                shell=True,
                cwd=plugin,
                input=json.dumps(event),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, completed.stderr)
            message = json.loads(completed.stdout)["injectSteps"][0][
                "ephemeralMessage"
            ]
            self.assertIn("Rules index", message)
            self.assertIn("Portable rules\n\n# Portable Strict", message)
            self.assertNotIn("trigger:", message)

    def test_antigravity_rule_declares_when_it_applies(self) -> None:
        """Antigravity never applies a rule file without a trigger."""
        rule = PLUGIN / "rules" / "portable-strict.md"
        self.assertTrue(
            rule.read_text(encoding="utf-8").startswith(
                "---\ntrigger: always_on\n---\n"
            )
        )


class SourceParity(unittest.TestCase):
    """Byte-level agreement with the native layer, when it is beside us."""

    NATIVE = REPO.parent

    def native_file(self, relative: str) -> Path | None:
        path = self.NATIVE / relative
        return path if path.is_file() else None

    def test_trailer_helper_agrees_with_the_native_helper(self) -> None:
        """The bundled helper is a reimplementation, so compare what it decides.

        Byte equality would be the stronger claim but has never held: the two
        resolve the active turn differently. What has to match is the trailer
        they derive from the same rollout.
        """
        native = self.native_file(".agents/hooks/codex-commit-trailer.sh")
        if native is None:
            self.skipTest("no native layer beside this checkout")
        bundled = REPO / "payload" / "managed" / "hooks" / "codex-commit-trailer.sh"

        with tempfile.TemporaryDirectory(prefix="trailer-parity-") as workdir:
            rollout = Path(workdir) / "rollout-fixture.jsonl"
            rollout.write_text(ROLLOUT, encoding="utf-8")
            environment = {
                "CODEX_THREAD_ID": "fixture",
                "CODEX_TRANSCRIPT_PATH": str(rollout),
                "CODEX_SANDBOX": "workspace-write",
            }
            outputs = {}
            for label, helper in (("native", native), ("bundled", bundled)):
                completed = run([str(helper)], cwd=REPO, env=environment)
                self.assertEqual(
                    completed.returncode, 0, f"{label}: {completed.stderr}"
                )
                outputs[label] = completed.stdout.strip()

        self.assertEqual(outputs["native"], ACTIVE_IDENTITY)
        self.assertEqual(outputs["bundled"], outputs["native"])

    def test_secret_patterns_match_the_native_hook(self) -> None:
        native = self.native_file(".githooks/pre-commit")
        if native is None:
            self.skipTest("no native layer beside this checkout")
        bundled = REPO / "payload" / "managed" / "git-hooks" / "pre-commit"

        def patterns(text: str) -> list[str]:
            collected = []
            inside = False
            for line in text.splitlines():
                if line.lower().startswith("patterns=("):
                    inside = True
                    continue
                if inside:
                    if line.strip() == ")":
                        break
                    collected.append(line.strip())
            return collected

        native_patterns = patterns(native.read_text(encoding="utf-8"))
        self.assertEqual(len(native_patterns), 8, "native pattern count changed")
        self.assertEqual(
            native_patterns, patterns(bundled.read_text(encoding="utf-8"))
        )


if __name__ == "__main__":
    unittest.main()
