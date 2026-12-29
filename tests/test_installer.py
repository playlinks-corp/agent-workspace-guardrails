from __future__ import annotations

import hashlib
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
VERSION = (REPO / "VERSION").read_text(encoding="utf-8").strip()


def run(
    command: list[str],
    *,
    cwd: Path,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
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


class InstallerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="guardrails-test-")
        self.project = Path(self.temp.name)
        completed = run(
            ["git", "init", "-b", "main", str(self.project)],
            cwd=REPO,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def tearDown(self) -> None:
        self.temp.cleanup()

    def install(self, *extra: str) -> subprocess.CompletedProcess[str]:
        return run(
            [
                sys.executable,
                str(INSTALLER),
                "install",
                "--project",
                str(self.project),
                "--no-claude-native",
                *extra,
            ],
            cwd=REPO,
        )

    def snapshot(self) -> dict[str, tuple[str, int]]:
        result: dict[str, tuple[str, int]] = {}
        for path in sorted(self.project.rglob("*")):
            if not path.is_file() or ".git" in path.relative_to(self.project).parts:
                continue
            digest = hashlib.sha256(path.read_bytes()).hexdigest()
            result[path.relative_to(self.project).as_posix()] = (
                digest,
                path.stat().st_mode & 0o777,
            )
        return result

    def test_clean_install_verify_and_idempotence(self) -> None:
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stderr)
        before = self.snapshot()

        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(before, self.snapshot())

        verify = run(
            [
                sys.executable,
                str(
                    self.project
                    / ".agents"
                    / "guardrails"
                    / "bin"
                    / "guardrails"
                ),
                "verify",
                "--project",
                str(self.project),
            ],
            cwd=self.project,
        )
        self.assertEqual(verify.returncode, 0, verify.stderr)
        lock = json.loads(
            (self.project / "agent-guardrails.lock.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(lock["surfaces"]["claude"], "copied-only")
        self.assertEqual(lock["surfaces"]["codex"], "project")
        self.assertEqual(lock["surfaces"]["antigravity"], "workspace-plugin")

    def test_project_rules_are_preserved(self) -> None:
        original = "# Project Rules\n\nRun `make verify` before release.\n"
        (self.project / "AGENTS.md").write_text(original, encoding="utf-8")
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        content = (self.project / "AGENTS.md").read_text(encoding="utf-8")
        self.assertIn(original.rstrip(), content)
        self.assertIn("BEGIN AGENT-WORKSPACE-GUARDRAILS", content)

    def test_unmanaged_hook_collision_requires_reviewed_adoption(self) -> None:
        hooks = self.project / ".githooks"
        hooks.mkdir()
        (hooks / "commit-msg").write_text(
            "# Co-Authored-By:\n# codex-commit-trailer.sh\n",
            encoding="utf-8",
        )
        (hooks / "pre-commit").write_text(
            "# possible secret\n# agents-lint\n",
            encoding="utf-8",
        )
        rejected = self.install()
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("unmanaged Git hook collision", rejected.stderr)

        adopted = self.install("--adopt-compatible")
        self.assertEqual(adopted.returncode, 0, adopted.stderr)
        state = json.loads(
            (
                self.project
                / ".agents"
                / "guardrails"
                / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(state["gitHookMode"], "compatible-existing")

    def test_managed_drift_blocks_update(self) -> None:
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        lint = self.project / ".agents" / "guardrails" / "lint.py"
        lint.write_text(lint.read_text(encoding="utf-8") + "# local edit\n")
        update = self.install()
        self.assertEqual(update.returncode, 2)
        self.assertIn("managed file was edited", update.stderr)

    def test_reviewed_external_core_hooks_path_is_preserved(self) -> None:
        hooks = self.project / "central-hooks"
        hooks.mkdir()
        (hooks / "commit-msg").write_text(
            "# Co-Authored-By:\n# codex-commit-trailer.sh\n",
            encoding="utf-8",
        )
        (hooks / "pre-commit").write_text(
            "# possible secret\n# agents-lint\n",
            encoding="utf-8",
        )
        configured = run(
            [
                "git",
                "config",
                "core.hooksPath",
                str(hooks),
            ],
            cwd=self.project,
        )
        self.assertEqual(configured.returncode, 0, configured.stderr)

        completed = self.install("--adopt-compatible")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        current = run(
            ["git", "config", "core.hooksPath"],
            cwd=self.project,
        )
        self.assertEqual(current.stdout.strip(), str(hooks))
        state = json.loads(
            (
                self.project
                / ".agents"
                / "guardrails"
                / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            state["gitConfigMode"],
            f"compatible-existing:{hooks}",
        )

    def test_absolute_project_core_hooks_path_is_preserved(self) -> None:
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stderr)
        absolute = str(self.project / ".githooks")
        configured = run(
            ["git", "config", "core.hooksPath", absolute],
            cwd=self.project,
        )
        self.assertEqual(configured.returncode, 0, configured.stderr)

        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        current = run(
            ["git", "config", "core.hooksPath"],
            cwd=self.project,
        )
        self.assertEqual(current.stdout.strip(), absolute)
        state = json.loads(
            (
                self.project
                / ".agents"
                / "guardrails"
                / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(
            state["gitConfigMode"],
            "compatible-project-.githooks",
        )

    def test_incompatible_external_core_hooks_path_is_rejected(self) -> None:
        hooks = self.project / "unreviewed-hooks"
        hooks.mkdir()
        (hooks / "commit-msg").write_text("# unrelated\n", encoding="utf-8")
        configured = run(
            ["git", "config", "core.hooksPath", str(hooks)],
            cwd=self.project,
        )
        self.assertEqual(configured.returncode, 0, configured.stderr)

        rejected = self.install("--adopt-compatible")
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("does not contain compatible", rejected.stderr)

    def test_dynamic_codex_trailer_and_secret_gate(self) -> None:
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        rollout = self.project / "rollout-fixture.jsonl"
        rollout.write_text(
            "\n".join(
                (
                    '{"type":"turn_context","payload":'
                    '{"model":"gpt-5.6-terra","effort":"medium"}}',
                    '{"type":"turn_context","payload":'
                    '{"model":"gpt-5.6-sol","effort":"xhigh"}}',
                )
            )
            + "\n",
            encoding="utf-8",
        )
        message = self.project / "COMMIT_EDITMSG"
        message.write_text(
            "Subject\n\nCo-Authored-By: Codex GPT-5.6-Sol(Extra High)\n",
            encoding="utf-8",
        )
        environment = {
            "CODEX_THREAD_ID": "fixture",
            "CODEX_TRANSCRIPT_PATH": str(rollout),
            "CODEX_SANDBOX": "workspace-write",
        }
        valid = run(
            [str(self.project / ".githooks" / "commit-msg"), str(message)],
            cwd=self.project,
            env=environment,
        )
        self.assertEqual(valid.returncode, 0, valid.stderr)

        message.write_text(
            "Subject\n\nCo-Authored-By: Codex GPT-5(High)\n",
            encoding="utf-8",
        )
        invalid = run(
            [str(self.project / ".githooks" / "commit-msg"), str(message)],
            cwd=self.project,
            env=environment,
        )
        self.assertEqual(invalid.returncode, 1)
        self.assertIn("Expected final line", invalid.stderr)

        secret = self.project / "fixture.txt"
        secret.write_text("AKIA" + ("A" * 16) + "\n", encoding="utf-8")
        staged = run(["git", "add", "fixture.txt"], cwd=self.project)
        self.assertEqual(staged.returncode, 0, staged.stderr)
        blocked = run(
            [str(self.project / ".githooks" / "pre-commit")],
            cwd=self.project,
        )
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("possible secret", blocked.stderr)

    def test_native_commands_use_explicit_scopes(self) -> None:
        fake_bin = self.project / "fake-bin"
        fake_bin.mkdir()
        log = self.project / "native.log"
        claude = fake_bin / "claude"
        claude.write_text(
            "#!/usr/bin/env python3\n"
            "import json, os, pathlib, sys\n"
            "with open(os.environ['NATIVE_LOG'], 'a', encoding='utf-8') as f:\n"
            "    f.write('claude ' + ' '.join(sys.argv[1:]) + '\\n')\n"
            "if sys.argv[1:3] == ['plugin', 'install']:\n"
            "    path = pathlib.Path('.claude/settings.json')\n"
            "    path.parent.mkdir(parents=True, exist_ok=True)\n"
            "    path.write_text(json.dumps({'enabledPlugins': "
            "{'agent-workspace-guardrails@playlinks-agent-guardrails': True}}))\n",
            encoding="utf-8",
        )
        codex = fake_bin / "codex"
        codex.write_text(
            "#!/usr/bin/env python3\n"
            "import os, sys\n"
            "with open(os.environ['NATIVE_LOG'], 'a', encoding='utf-8') as f:\n"
            "    f.write('codex ' + ' '.join(sys.argv[1:]) + '\\n')\n",
            encoding="utf-8",
        )
        claude.chmod(0o755)
        codex.chmod(0o755)
        environment = {
            "NATIVE_LOG": str(log),
            "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        }
        completed = run(
            [
                sys.executable,
                str(INSTALLER),
                "install",
                "--project",
                str(self.project),
                "--codex-native",
            ],
            cwd=REPO,
            env=environment,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        calls = log.read_text(encoding="utf-8")
        self.assertIn(
            "claude plugin marketplace add "
            "./.agents/guardrails/claude-marketplace "
            "--scope project",
            calls,
        )
        self.assertIn(
            "claude plugin install "
            "agent-workspace-guardrails@playlinks-agent-guardrails "
            "--scope project",
            calls,
        )
        self.assertIn(
            "claude plugin update "
            "agent-workspace-guardrails@playlinks-agent-guardrails "
            "--scope project",
            calls,
        )
        self.assertIn(
            "codex plugin marketplace add "
            "https://github.com/playlinks-corp/agent-workspace-guardrails.git "
            f"--ref v{VERSION} --json",
            calls,
        )
        self.assertIn("codex plugin add", calls)
        settings = json.loads(
            (self.project / ".claude" / "settings.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(
            settings["extraKnownMarketplaces"]["playlinks-agent-guardrails"][
                "source"
            ]["path"],
            "./.agents/guardrails/claude-marketplace",
        )

    def test_native_failure_records_state_for_safe_retry(self) -> None:
        fake_bin = self.project / "fake-bin"
        fake_bin.mkdir()
        claude = fake_bin / "claude"
        claude.write_text(
            "#!/usr/bin/env python3\n"
            "import sys\n"
            "print('intentional native failure', file=sys.stderr)\n"
            "raise SystemExit(23)\n",
            encoding="utf-8",
        )
        claude.chmod(0o755)
        environment = {
            "PATH": str(fake_bin) + os.pathsep + os.environ["PATH"],
        }
        failed = run(
            [
                sys.executable,
                str(INSTALLER),
                "install",
                "--project",
                str(self.project),
            ],
            cwd=REPO,
            env=environment,
        )
        self.assertEqual(failed.returncode, 2)
        self.assertIn("intentional native failure", failed.stderr)

        state = json.loads(
            (
                self.project
                / ".agents"
                / "guardrails"
                / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        lock = json.loads(
            (self.project / "agent-guardrails.lock.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(state["version"], VERSION)
        self.assertEqual(lock["surfaces"]["claude"], "pending-native-project")
        self.assertTrue(
            (
                self.project
                / ".agents"
                / "guardrails"
                / "claude-marketplace"
                / ".claude-plugin"
                / "marketplace.json"
            ).is_file()
        )

        retried = self.install()
        self.assertEqual(retried.returncode, 0, retried.stderr)
        lock = json.loads(
            (self.project / "agent-guardrails.lock.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(lock["surfaces"]["claude"], "copied-only")

    def session_hooks(self) -> tuple[Path, Path]:
        guardrails = self.project / ".agents" / "guardrails"
        return (
            self.project
            / ".agents"
            / "plugins"
            / "agent-workspace-guardrails"
            / "hooks"
            / "session-start.py",
            guardrails / "hooks" / "session-start.py",
        )

    def session_context(self, hook: Path) -> str:
        completed = run(
            [sys.executable, str(hook)],
            cwd=self.project,
            env={"CLAUDE_PROJECT_DIR": str(self.project)},
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        payload = json.loads(completed.stdout)
        return (
            payload.get("hookSpecificOutput", {}).get("additionalContext", "")
        )

    def test_fresh_install_injects_rules_index_once(self) -> None:
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        plugin_hook, managed_hook = self.session_hooks()

        managed_context = self.session_context(managed_hook)
        self.assertIn("<workspace-guardrails-context>", managed_context)
        self.assertIn("Live project state", managed_context)
        self.assertEqual(self.session_context(plugin_hook), managed_context)
        self.assertLessEqual(len(managed_context), 6000)

    def test_project_owned_session_hook_suppresses_bundled_injection(self) -> None:
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        legacy = self.project / ".agents" / "hooks" / "session-start.sh"
        legacy.parent.mkdir(parents=True, exist_ok=True)
        legacy.write_text(
            "#!/usr/bin/env bash\nprintf '{}'\n",
            encoding="utf-8",
        )
        legacy.chmod(0o755)

        for hook in self.session_hooks():
            self.assertEqual(self.session_context(hook), "", str(hook))

    def add_sibling(self, name: str) -> Path:
        sibling = self.project / name
        created = run(["git", "init", "-b", "main", str(sibling)], cwd=REPO)
        self.assertEqual(created.returncode, 0, created.stderr)
        return sibling

    def hooks_path(self, repo: Path) -> str:
        return run(["git", "config", "core.hooksPath"], cwd=repo).stdout.strip()

    def lint(self) -> subprocess.CompletedProcess[str]:
        return run(
            [
                sys.executable,
                str(self.project / ".agents" / "guardrails" / "lint.py"),
                "--project",
                str(self.project),
            ],
            cwd=self.project,
        )

    def test_multi_repo_mode_governs_every_sibling_repo(self) -> None:
        first = self.add_sibling("service-a")
        second = self.add_sibling("service-b")
        completed = self.install("--workspace-mode", "multi-repo")
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Workspace: multi-repo", completed.stdout)

        expected = (self.project / ".githooks").resolve()
        for sibling in (first, second):
            self.assertEqual(
                Path(self.hooks_path(sibling)).resolve(), expected, sibling.name
            )
        lock = json.loads(
            (self.project / "agent-guardrails.lock.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(lock["workspaceMode"], "multi-repo")
        self.assertEqual(self.lint().returncode, 0)

    def test_multi_repo_mode_reports_an_unprotected_sibling(self) -> None:
        sibling = self.add_sibling("service-a")
        completed = self.install("--workspace-mode", "multi-repo")
        self.assertEqual(completed.returncode, 0, completed.stderr)

        unset = run(
            ["git", "config", "--unset", "core.hooksPath"], cwd=sibling
        )
        self.assertEqual(unset.returncode, 0, unset.stderr)
        lint = self.lint()
        self.assertEqual(lint.returncode, 1)
        self.assertIn("git hooks NOT installed in service-a", lint.stderr)
        self.assertIn("install-githooks.sh", lint.stderr)

        repaired = run(
            [
                "bash",
                str(
                    self.project
                    / ".agents"
                    / "guardrails"
                    / "hooks"
                    / "install-githooks.sh"
                ),
            ],
            cwd=self.project,
        )
        self.assertEqual(repaired.returncode, 0, repaired.stderr)
        self.assertEqual(self.lint().returncode, 0)

    def test_multi_repo_mode_refuses_to_replace_a_sibling_hooks_path(self) -> None:
        sibling = self.add_sibling("service-a")
        other = sibling / "other-hooks"
        other.mkdir()
        configured = run(
            ["git", "config", "core.hooksPath", str(other)], cwd=sibling
        )
        self.assertEqual(configured.returncode, 0, configured.stderr)

        rejected = self.install("--workspace-mode", "multi-repo")
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("sibling repo service-a already sets", rejected.stderr)
        self.assertEqual(self.hooks_path(sibling), str(other))

    def test_workspace_mode_is_carried_forward_not_reset(self) -> None:
        self.add_sibling("service-a")
        first = self.install("--workspace-mode", "multi-repo")
        self.assertEqual(first.returncode, 0, first.stderr)

        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertIn("Workspace: multi-repo", second.stdout)
        state = json.loads(
            (
                self.project / ".agents" / "guardrails" / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        self.assertEqual(state["workspaceMode"], "multi-repo")

    def test_single_repo_mode_only_nudges_about_siblings(self) -> None:
        sibling = self.add_sibling("service-a")
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("Workspace: single-repo", completed.stdout)
        self.assertEqual(self.hooks_path(sibling), "")

        lint = self.lint()
        self.assertEqual(lint.returncode, 0, lint.stderr)
        self.assertIn("workspaceMode is single-repo", lint.stderr)
        self.assertIn("service-a", lint.stderr)

    def test_narrow_codex_session_matcher_is_rejected(self) -> None:
        hooks = self.project / ".codex" / "hooks.json"
        hooks.parent.mkdir(parents=True, exist_ok=True)
        hooks.write_text(
            json.dumps(
                {
                    "hooks": {
                        "SessionStart": [
                            {
                                "matcher": "startup",
                                "hooks": [
                                    {
                                        "type": "command",
                                        "command": "python3 my-session-start.py",
                                    }
                                ],
                            }
                        ]
                    }
                }
            ),
            encoding="utf-8",
        )
        rejected = self.install()
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("misses some of startup/resume/clear/compact", rejected.stderr)

    def test_fat_claude_adapter_is_rejected(self) -> None:
        (self.project / "CLAUDE.md").write_text(
            "# Rules\n\n" + ("Follow every rule in this file. " * 20),
            encoding="utf-8",
        )
        rejected = self.install()
        self.assertEqual(rejected.returncode, 2)
        self.assertIn("keep this adapter thin", rejected.stderr)

    LEGACY_CLAUDE_ADAPTER = (
        "# Claude Code Adapter\n\n"
        "Read `AGENTS.md`; it is the canonical project instruction entrypoint.\n"
    )
    LEGACY_GEMINI_ADAPTER = (
        "# Antigravity Adapter\n\n"
        "Read `AGENTS.md`; it is the canonical project instruction entrypoint.\n"
    )

    def adapter_modes(self) -> dict[str, str]:
        state = json.loads(
            (
                self.project / ".agents" / "guardrails" / "managed-files.json"
            ).read_text(encoding="utf-8")
        )
        return state["adapterModes"]

    def test_fresh_adapters_import_agents_md(self) -> None:
        """Claude Code loads CLAUDE.md only; the adapter must import the rules."""
        first = self.install()
        self.assertEqual(first.returncode, 0, first.stderr)
        claude = self.project / "CLAUDE.md"
        gemini = self.project / "GEMINI.md"
        self.assertIn(
            "@AGENTS.md", claude.read_text(encoding="utf-8").splitlines()
        )
        self.assertLessEqual(claude.stat().st_size, 200)
        self.assertIn(
            "@./AGENTS.md", gemini.read_text(encoding="utf-8").splitlines()
        )
        self.assertLessEqual(gemini.stat().st_size, 500)
        self.assertEqual(
            self.adapter_modes(), {"CLAUDE.md": "managed", "GEMINI.md": "managed"}
        )
        before = self.snapshot()

        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(before, self.snapshot())
        lint = self.lint()
        self.assertEqual(lint.returncode, 0, lint.stderr)
        self.assertNotIn("does not import AGENTS.md", lint.stderr)

    def test_legacy_managed_adapter_is_rewritten_on_update(self) -> None:
        """The 0.2.x text is generator-owned, so replacing it loses nothing."""
        (self.project / "CLAUDE.md").write_text(
            self.LEGACY_CLAUDE_ADAPTER, encoding="utf-8"
        )
        (self.project / "GEMINI.md").write_text(
            self.LEGACY_GEMINI_ADAPTER, encoding="utf-8"
        )
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        claude = (self.project / "CLAUDE.md").read_text(encoding="utf-8")
        gemini = (self.project / "GEMINI.md").read_text(encoding="utf-8")
        self.assertNotIn("# Claude Code Adapter", claude)
        self.assertIn("@AGENTS.md", claude.splitlines())
        self.assertNotIn("# Antigravity Adapter", gemini)
        self.assertIn("@./AGENTS.md", gemini.splitlines())
        self.assertEqual(
            self.adapter_modes(), {"CLAUDE.md": "managed", "GEMINI.md": "managed"}
        )

    def test_custom_adapter_is_preserved_and_lint_warns(self) -> None:
        """A project-owned pointer stays, but lint says the rules will not load."""
        custom = "# Claude Project Entry\n\nRead `AGENTS.md` first.\n"
        (self.project / "CLAUDE.md").write_text(custom, encoding="utf-8")
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            (self.project / "CLAUDE.md").read_text(encoding="utf-8"), custom
        )
        self.assertEqual(self.adapter_modes()["CLAUDE.md"], "compatible-existing")
        self.assertEqual(self.adapter_modes()["GEMINI.md"], "managed")

        lint = self.lint()
        self.assertEqual(lint.returncode, 0, lint.stderr)
        self.assertIn("does not import AGENTS.md", lint.stderr)
        self.assertIn("@AGENTS.md", lint.stderr)

    def managed_state(self) -> dict:
        path = self.project / ".agents" / "guardrails" / "managed-files.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def test_checkout_caches_are_not_installed(self) -> None:
        """Running the scripts in a checkout leaves caches the user never sees."""
        with tempfile.TemporaryDirectory(prefix="guardrails-source-") as other:
            source = Path(other)
            for name in ("installer", "payload", "plugins", ".claude-plugin"):
                shutil.copytree(
                    REPO / name,
                    source / name,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
            shutil.copy2(REPO / "VERSION", source / "VERSION")
            plugin = source / "plugins" / "agent-workspace-guardrails"
            for planted in (
                source / "payload" / "managed" / "__pycache__" / "lint.pyc",
                source / "payload" / "managed" / "__pycache__" / "note.txt",
                source / "payload" / "skeleton" / ".agents" / "loose.pyc",
                plugin / "hooks" / "__pycache__" / "session-start.pyc",
            ):
                planted.parent.mkdir(exist_ok=True)
                planted.write_bytes(b"cache")
            completed = run(
                [
                    sys.executable,
                    str(source / "installer" / "guardrails.py"),
                    "install",
                    "--project",
                    str(self.project),
                    "--no-claude-native",
                ],
                cwd=source,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        installed = [*self.snapshot(), *self.managed_state()["files"]]
        self.assertEqual(
            [name for name in installed if "__pycache__" in name or ".pyc" in name], []
        )

    def test_update_drops_a_cache_an_earlier_release_recorded(self) -> None:
        self.assertEqual(self.install().returncode, 0)
        relative = ".agents/guardrails/__pycache__/lint.pyc"
        cache = self.project / relative
        cache.parent.mkdir()
        cache.write_bytes(b"rebuilt since")
        state = self.managed_state()
        state["files"][relative] = "0" * 64
        (self.project / ".agents" / "guardrails" / "managed-files.json").write_text(
            json.dumps(state), encoding="utf-8"
        )
        updated = self.install()
        self.assertEqual(updated.returncode, 0, updated.stderr)
        self.assertFalse(cache.exists())
        self.assertNotIn(relative, self.managed_state()["files"])

    def test_record_budget_files_are_managed_like_the_others(self) -> None:
        self.assertEqual(self.install().returncode, 0)
        guardrails = self.project / ".agents" / "guardrails"
        self.assertTrue((guardrails / "maintain.py").stat().st_mode & 0o111)
        preview = run(
            [
                sys.executable,
                str(INSTALLER),
                "uninstall-preview",
                "--project",
                str(self.project),
            ],
            cwd=REPO,
        ).stdout
        for name in ("maintain.py", "record_budget.py", "version_notice.py"):
            with self.subTest(name=name):
                self.assertIn(f"- .agents/guardrails/{name}\n", preview)
                path = guardrails / name
                original = path.read_bytes()
                path.write_bytes(original + b"# local edit\n")
                verified = run(
                    [
                        sys.executable,
                        str(INSTALLER),
                        "verify",
                        "--project",
                        str(self.project),
                    ],
                    cwd=REPO,
                )
                self.assertEqual(verified.returncode, 1)
                self.assertIn(
                    f"managed file drift: .agents/guardrails/{name}", verified.stderr
                )
                path.write_bytes(original)

    def test_update_keeps_an_existing_plans_index(self) -> None:
        custom = "# Plans Index\n\n| Plan | Status |\n|---|---|\n"
        index = self.project / ".agents" / "plans" / "INDEX.md"
        index.parent.mkdir(parents=True)
        index.write_text(custom, encoding="utf-8")
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(index.read_text(encoding="utf-8"), custom)

    def test_uninstall_preview_is_non_mutating(self) -> None:
        completed = self.install()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        before = self.snapshot()
        preview = run(
            [
                sys.executable,
                str(INSTALLER),
                "uninstall-preview",
                "--project",
                str(self.project),
            ],
            cwd=REPO,
        )
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn("no files were changed", preview.stdout)
        self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
    unittest.main()
