#!/usr/bin/env python3
"""Install and verify project-scoped AI workspace guardrails."""

from __future__ import annotations

import argparse
import hashlib
import importlib
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from types import ModuleType
from typing import Iterable


PACKAGE = "agent-workspace-guardrails"
MARKETPLACE = "playlinks-agent-guardrails"
SKILL = "manage-workspace-guardrails"
# The public mirror, so a default install records a source anyone can reach.
# Internal users who want their own host in the lock pass --source explicitly;
# install.sh does that automatically for whichever source it fetched from.
DEFAULT_SOURCE = "https://github.com/playlinks-corp/agent-workspace-guardrails.git"
BEGIN_RULES = "<!-- BEGIN AGENT-WORKSPACE-GUARDRAILS MANAGED RULES -->"
END_RULES = "<!-- END AGENT-WORKSPACE-GUARDRAILS MANAGED RULES -->"
BEGIN_IGNORE = "# BEGIN AGENT-WORKSPACE-GUARDRAILS MANAGED IGNORE"
END_IGNORE = "# END AGENT-WORKSPACE-GUARDRAILS MANAGED IGNORE"
SOURCE_ROOT = Path(__file__).resolve().parents[1]


class GuardrailsError(RuntimeError):
    """User-actionable installation or validation failure."""


def version_notice() -> ModuleType:
    """Import the managed module, from a distribution or from a consumer.

    The installed copy of this file runs out of `.agents/guardrails/bin/`, so the
    import must not leave a __pycache__ in that tree.
    """
    sys.dont_write_bytecode = True
    managed = SOURCE_ROOT / "payload" / "managed"
    sys.path.insert(0, str(managed if managed.is_dir() else SOURCE_ROOT))
    try:
        return importlib.import_module("version_notice")
    except ImportError as exc:
        raise GuardrailsError(f"managed module is missing: {exc}") from exc


def read_version() -> str:
    path = SOURCE_ROOT / "VERSION"
    if not path.is_file():
        raise GuardrailsError(f"distribution VERSION is missing: {path}")
    return path.read_text(encoding="utf-8").strip()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def json_load(path: Path, default: object) -> object:
    if not path.is_file():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise GuardrailsError(f"invalid JSON in {path}: {exc}") from exc


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    rendered = json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)
    path.write_text(rendered + "\n", encoding="utf-8")


def git_root(project: str) -> Path:
    candidate = Path(project).expanduser().resolve()
    completed = subprocess.run(
        ["git", "-C", str(candidate), "rev-parse", "--show-toplevel"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        raise GuardrailsError(f"not a Git repository: {candidate}")
    root = Path(completed.stdout.strip()).resolve()
    if root != candidate:
        raise GuardrailsError(
            f"--project must be the repository root: expected {root}, got {candidate}"
        )
    return root


def is_bytecode(relative: Path) -> bool:
    return "__pycache__" in relative.parts or relative.suffix == ".pyc"


def iter_files(root: Path) -> Iterable[Path]:
    """Every file to distribute, without the caches a checkout may hold."""
    if not root.is_dir():
        return []
    return (
        path
        for path in sorted(root.rglob("*"))
        if path.is_file() and not is_bytecode(path.relative_to(root))
    )


def relative_files(root: Path, prefix: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    for source in iter_files(root):
        relative = source.relative_to(root)
        result[(prefix / relative).as_posix()] = source
    return result


def previous_state(project: Path) -> dict:
    path = project / ".agents" / "guardrails" / "managed-files.json"
    value = json_load(path, {})
    if not isinstance(value, dict):
        raise GuardrailsError(f"invalid managed state object: {path}")
    files = value.get("files", {})
    if files and not isinstance(files, dict):
        raise GuardrailsError(f"invalid managed file map: {path}")
    return value


def verify_previous_hashes(project: Path, state: dict) -> None:
    for relative, expected in state.get("files", {}).items():
        # Earlier releases recorded caches, which any Python run may replace.
        if is_bytecode(Path(relative)):
            continue
        path = project / relative
        if not path.is_file():
            raise GuardrailsError(
                f"managed file was removed: {relative}; restore it before updating"
            )
        actual = sha256(path)
        if actual != expected:
            raise GuardrailsError(
                f"managed file was edited: {relative}; "
                "move the customization to project-owned rules before updating"
            )


def compatible_git_hook(name: str, content: str) -> bool:
    if name == "commit-msg":
        return "Co-Authored-By:" in content and "codex-commit-trailer.sh" in content
    if name == "pre-commit":
        return "possible secret" in content and (
            "guardrails/lint.py" in content or "agents-lint" in content
        )
    return False


def copy_managed_files(
    project: Path,
    state: dict,
    adopt_compatible: bool,
) -> tuple[dict[str, str], str]:
    payload = SOURCE_ROOT / "payload"
    plugin = SOURCE_ROOT / "plugins" / PACKAGE
    if not payload.is_dir() or not plugin.is_dir():
        raise GuardrailsError(
            "install/update requires a full distribution checkout or release archive"
        )

    sources: dict[str, Path] = {}
    sources.update(
        relative_files(payload / "managed", Path(".agents/guardrails"))
    )
    sources.update(
        relative_files(plugin, Path(".agents/plugins") / PACKAGE)
    )
    sources.update(
        relative_files(
            plugin,
            Path(".agents/guardrails/claude-marketplace/plugins") / PACKAGE,
        )
    )
    sources[
        ".agents/guardrails/claude-marketplace/"
        ".claude-plugin/marketplace.json"
    ] = SOURCE_ROOT / ".claude-plugin" / "marketplace.json"
    skill_root = plugin / "skills" / SKILL
    sources.update(
        relative_files(skill_root, Path(".agents/skills") / SKILL)
    )
    sources[".agents/guardrails/VERSION"] = SOURCE_ROOT / "VERSION"
    sources[".agents/guardrails/bin/guardrails"] = Path(__file__).resolve()

    previous = state.get("files", {})
    copied: dict[str, str] = {}
    hook_mode = "managed"
    for relative, source in sources.items():
        destination = project / relative
        incoming = sha256(source)
        if destination.is_file() and relative not in previous:
            if sha256(destination) != incoming:
                raise GuardrailsError(
                    f"unmanaged file collision: {relative}; "
                    "move or review it before installing"
                )
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied[relative] = incoming

    for name in ("commit-msg", "pre-commit"):
        source = payload / "managed" / "git-hooks" / name
        relative = f".githooks/{name}"
        destination = project / relative
        incoming = sha256(source)
        if destination.is_file() and relative not in previous:
            current = destination.read_text(encoding="utf-8")
            if sha256(destination) == incoming:
                pass
            elif adopt_compatible and compatible_git_hook(name, current):
                hook_mode = "compatible-existing"
                continue
            else:
                raise GuardrailsError(
                    f"unmanaged Git hook collision: {relative}; "
                    "use --adopt-compatible only after reviewing compatibility"
                )
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        copied[relative] = incoming

    stale = set(previous) - set(copied)
    for relative in sorted(stale):
        if relative.startswith(".githooks/") and hook_mode == "compatible-existing":
            continue
        path = project / relative
        if path.is_file():
            path.unlink()

    executable_suffixes = {
        ".agents/guardrails/bin/guardrails",
        ".agents/guardrails/hooks/codex-commit-trailer.sh",
        ".agents/guardrails/hooks/install-githooks.sh",
        ".agents/guardrails/hooks/list-repos.sh",
        ".agents/guardrails/hooks/session-start.py",
        ".agents/guardrails/lint.py",
        ".agents/guardrails/maintain.py",
        ".agents/guardrails/tests/commit-trailer.py",
        ".githooks/commit-msg",
        ".githooks/pre-commit",
    }
    for relative in executable_suffixes:
        path = project / relative
        if path.is_file() and relative in copied:
            path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)

    return copied, hook_mode


def copy_skeleton(project: Path) -> list[str]:
    created: list[str] = []
    skeleton = SOURCE_ROOT / "payload" / "skeleton"
    for source in iter_files(skeleton):
        relative = source.relative_to(skeleton)
        destination = project / relative
        if destination.exists():
            continue
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)
        created.append(relative.as_posix())
    return created


def replace_block(
    path: Path,
    begin: str,
    end: str,
    body: str,
    compatible: bool,
) -> str:
    existing = path.read_text(encoding="utf-8") if path.is_file() else ""
    block = f"{begin}\n{body.rstrip()}\n{end}"
    if begin in existing or end in existing:
        if existing.count(begin) != 1 or existing.count(end) != 1:
            raise GuardrailsError(f"malformed managed block markers in {path}")
        start = existing.index(begin)
        finish = existing.index(end, start) + len(end)
        updated = existing[:start].rstrip() + "\n\n" + block
        tail = existing[finish:].strip()
        if tail:
            updated += "\n\n" + tail
        path.write_text(updated.rstrip() + "\n", encoding="utf-8")
        return "managed"
    if compatible:
        return "compatible-existing"
    if not existing:
        existing = "# Agent Instructions\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(existing.rstrip() + "\n\n" + block + "\n", encoding="utf-8")
    return "managed"


def install_policy_blocks(project: Path) -> tuple[str, str]:
    agents = project / "AGENTS.md"
    existing = agents.read_text(encoding="utf-8") if agents.is_file() else ""
    compatible = all(
        token in existing
        for token in (
            ".agents/memory/INDEX.md",
            ".agents/handoffs/LATEST.md",
            "Co-Authored-By:",
        )
    )
    agents_mode = replace_block(
        agents,
        BEGIN_RULES,
        END_RULES,
        (SOURCE_ROOT / "payload" / "agents-block.md").read_text(encoding="utf-8"),
        compatible,
    )

    ignore = project / ".gitignore"
    ignore_body = (SOURCE_ROOT / "payload" / "gitignore-block.txt").read_text(
        encoding="utf-8"
    )
    current_ignore = ignore.read_text(encoding="utf-8") if ignore.is_file() else ""
    meaningful = [
        line for line in ignore_body.splitlines() if line and not line.startswith("#")
    ]
    ignore_mode = replace_block(
        ignore,
        BEGIN_IGNORE,
        END_IGNORE,
        ignore_body,
        all(line in current_ignore for line in meaningful),
    )
    return agents_mode, ignore_mode


# Claude Code loads CLAUDE.md and never AGENTS.md; an `@path` line imports the
# target into context at launch, and the HTML comment is stripped from what the
# model sees. Gemini CLI expands `@./file.md` the same way. The trailing sentence
# is the fallback for a tool that does not expand imports.
ADAPTER_FALLBACK = (
    "If the line above did not expand into the AGENTS.md content, "
    "read `AGENTS.md` now.\n"
)
ADAPTERS = {
    "CLAUDE.md": (
        "<!-- managed adapter: rules live in AGENTS.md -->\n"
        "@AGENTS.md\n\n" + ADAPTER_FALLBACK
    ),
    "GEMINI.md": (
        "<!-- managed adapter: rules live in AGENTS.md -->\n"
        "@./AGENTS.md\n\n" + ADAPTER_FALLBACK
    ),
}
ADAPTER_LIMITS = {"CLAUDE.md": 200, "GEMINI.md": 500}
# Every adapter text an earlier release wrote. Generator-owned and free of
# project content, so rewriting one to the current text loses nothing.
LEGACY_ADAPTERS = (
    "# Claude Code Adapter\n\n"
    "Read `AGENTS.md`; it is the canonical project instruction entrypoint.\n",
    "# Antigravity Adapter\n\n"
    "Read `AGENTS.md`; it is the canonical project instruction entrypoint.\n",
)


def install_adapters(project: Path) -> dict[str, str]:
    modes: dict[str, str] = {}
    for name, content in ADAPTERS.items():
        path = project / name
        if not path.exists():
            path.write_text(content, encoding="utf-8")
            modes[name] = "managed"
            continue
        if not path.is_symlink():
            existing = path.read_text(encoding="utf-8", errors="replace")
            if existing == content:
                modes[name] = "managed"
                continue
            if existing in LEGACY_ADAPTERS:
                path.write_text(content, encoding="utf-8")
                modes[name] = "managed"
                continue
            if path.stat().st_size > ADAPTER_LIMITS[name]:
                raise GuardrailsError(
                    f"{name} is a full instruction copy; move canonical rules "
                    "to AGENTS.md and keep this adapter thin"
                )
        modes[name] = "compatible-existing"
    return modes


def covers_every_session_source(matcher: str) -> bool:
    if matcher in ("", "*"):
        return True
    try:
        return all(
            re.search(matcher, source)
            for source in ("startup", "resume", "clear", "compact")
        )
    except re.error:
        return False


def install_codex_hook(project: Path) -> str:
    path = project / ".codex" / "hooks.json"
    value = json_load(path, {})
    if not isinstance(value, dict):
        raise GuardrailsError(f"invalid Codex hooks object: {path}")
    hooks = value.setdefault("hooks", {})
    if not isinstance(hooks, dict):
        raise GuardrailsError(f"invalid Codex hooks map: {path}")
    session_start = hooks.setdefault("SessionStart", [])
    if not isinstance(session_start, list):
        raise GuardrailsError(f"invalid Codex SessionStart hooks: {path}")

    # An existing hook only counts when it fires for every session source. A
    # matcher narrowed to `startup` drops rules from resumed and compacted
    # sessions, and adding ours beside it would inject the index twice.
    narrow: list[str] = []
    for group in session_start:
        if not isinstance(group, dict):
            continue
        matcher = group.get("matcher", "")
        for hook in group.get("hooks", []):
            command = hook.get("command", "") if isinstance(hook, dict) else ""
            if "session-start" not in command:
                continue
            if covers_every_session_source(matcher):
                return "compatible-existing"
            narrow.append(f"{matcher!r}")
    if narrow:
        raise GuardrailsError(
            f"{path} already registers a session-start hook whose matcher "
            f"({', '.join(narrow)}) misses some of startup/resume/clear/compact; "
            "widen it or remove it before installing"
        )

    session_start.append(
        {
            "matcher": "startup|resume|clear|compact",
            "hooks": [
                {
                    "type": "command",
                    "command": (
                        'python3 "$(git rev-parse --show-toplevel)/'
                        '.agents/guardrails/hooks/session-start.py"'
                    ),
                    "timeout": 10,
                    "statusMessage": "Loading workspace guardrails",
                    "additionalContextLimit": 6000,
                }
            ],
        }
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, value)
    return "managed"


def install_git_config(project: Path, adopt_compatible: bool) -> str:
    completed = subprocess.run(
        ["git", "-C", str(project), "config", "core.hooksPath"],
        check=False,
        capture_output=True,
        text=True,
    )
    current = completed.stdout.strip()
    current_path = Path(current).expanduser() if current else None
    if current_path is not None and not current_path.is_absolute():
        current_path = project / current_path
    if (
        current
        and current != ".githooks"
        and current_path is not None
        and current_path.resolve() == (project / ".githooks").resolve()
    ):
        return "compatible-project-.githooks"
    if current and current != ".githooks":
        if not adopt_compatible:
            raise GuardrailsError(
                f"core.hooksPath already points to {current}; "
                "review it before using --adopt-compatible"
            )
        hooks_path = Path(current).expanduser()
        if not hooks_path.is_absolute():
            hooks_path = project / hooks_path
        compatible = True
        for name in ("commit-msg", "pre-commit"):
            hook = hooks_path / name
            if not hook.is_file() or not compatible_git_hook(
                name, hook.read_text(encoding="utf-8")
            ):
                compatible = False
                break
        if not compatible:
            raise GuardrailsError(
                f"core.hooksPath {current} does not contain compatible "
                "commit-msg and pre-commit hooks"
            )
        return f"compatible-existing:{current}"
    subprocess.run(
        ["git", "-C", str(project), "config", "core.hooksPath", ".githooks"],
        check=True,
    )
    return "project-.githooks"


def same_path(configured: str, base: Path, expected: Path) -> bool:
    """Compare hook paths by target, not spelling — a shell helper reports the
    logical path while Python resolves the physical one."""
    candidate = Path(configured).expanduser()
    if not candidate.is_absolute():
        candidate = base / candidate
    try:
        return candidate.resolve() == expected.resolve()
    except OSError:
        return False


def discover_repos(project: Path) -> list[Path]:
    """Mirror list-repos.sh: the project plus every direct child holding .git.

    Only direct children, so nested vendor checkouts are ignored; `.exists()`
    rather than a directory test because a worktree's `.git` is a file.
    """
    repos = []
    if (project / ".git").exists():
        repos.append(project)
    for child in sorted(project.iterdir()):
        if child.is_dir() and (child / ".git").exists():
            repos.append(child)
    return repos


def install_workspace_git_config(project: Path, repos: Iterable[Path]) -> list[str]:
    """Route every sibling repo through this project's hooks.

    A sibling already pointing somewhere else is an error rather than a silent
    replacement: that path may be another enforcement layer, and overwriting it
    is the maintainer's call via install-githooks.sh.
    """
    expected = project / ".githooks"
    governed: list[str] = []
    for repo in repos:
        if repo == project:
            continue
        current = subprocess.run(
            ["git", "-C", str(repo), "config", "core.hooksPath"],
            check=False,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if current and same_path(current, repo, expected):
            governed.append(repo.name)
            continue
        if current:
            raise GuardrailsError(
                f"sibling repo {repo.name} already sets core.hooksPath="
                f"{current!r}; review it, then run "
                "bash .agents/guardrails/hooks/install-githooks.sh to replace it"
            )
        subprocess.run(
            ["git", "-C", str(repo), "config", "core.hooksPath", str(expected)],
            check=True,
        )
        governed.append(repo.name)
    return governed


def run_native(command: list[str], cwd: Path, already_ok: bool = True) -> None:
    if shutil.which(command[0]) is None:
        raise GuardrailsError(f"required CLI is not installed: {command[0]}")
    completed = subprocess.run(
        command,
        cwd=cwd,
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode == 0:
        return
    combined = (completed.stdout + "\n" + completed.stderr).strip()
    if already_ok and "already" in combined.lower():
        return
    raise GuardrailsError(
        f"command failed ({' '.join(command)}):\n{combined or 'no output'}"
    )


def is_remote_source(source: str) -> bool:
    return source.startswith(("http://", "https://", "ssh://", "git@"))


def normalize_claude_project_settings(project: Path) -> None:
    path = project / ".claude" / "settings.json"
    value = json_load(path, {})
    if not isinstance(value, dict):
        raise GuardrailsError(f"invalid Claude settings object: {path}")
    enabled = value.setdefault("enabledPlugins", {})
    if not isinstance(enabled, dict):
        raise GuardrailsError(f"invalid Claude enabledPlugins object: {path}")
    enabled[f"{PACKAGE}@{MARKETPLACE}"] = True
    marketplaces = value.setdefault("extraKnownMarketplaces", {})
    if not isinstance(marketplaces, dict):
        raise GuardrailsError(
            f"invalid Claude extraKnownMarketplaces object: {path}"
        )
    marketplaces[MARKETPLACE] = {
        "source": {
            "source": "directory",
            "path": "./.agents/guardrails/claude-marketplace",
        }
    }
    write_json(path, value)


def install_claude(project: Path) -> str:
    run_native(
        [
            "claude",
            "plugin",
            "marketplace",
            "add",
            "./.agents/guardrails/claude-marketplace",
            "--scope",
            "project",
        ],
        project,
    )
    run_native(
        [
            "claude",
            "plugin",
            "install",
            f"{PACKAGE}@{MARKETPLACE}",
            "--scope",
            "project",
        ],
        project,
    )
    run_native(
        [
            "claude",
            "plugin",
            "update",
            f"{PACKAGE}@{MARKETPLACE}",
            "--scope",
            "project",
        ],
        project,
    )
    normalize_claude_project_settings(project)
    return "native-project-local-marketplace"


def install_codex_native(project: Path, source: str, version: str) -> str:
    marketplace_command = [
        "codex",
        "plugin",
        "marketplace",
        "add",
        source,
    ]
    if is_remote_source(source):
        marketplace_command.extend(["--ref", f"v{version}"])
    marketplace_command.append("--json")
    run_native(
        marketplace_command,
        project,
    )
    run_native(
        ["codex", "plugin", "add", f"{PACKAGE}@{MARKETPLACE}", "--json"],
        project,
    )
    return "project+native-user"


def carried_skip(lock_path: Path, version: str) -> dict[str, str]:
    """Keep a hand-written skipVersion while it is higher than what is installed."""
    module = version_notice()
    written = module.load(lock_path).get("skipVersion")
    skip, installed = module.parse(written), module.parse(version)
    return {"skipVersion": written} if skip and installed and skip > installed else {}


def write_lock(
    project: Path,
    version: str,
    source: str,
    claude_mode: str,
    codex_mode: str,
    workspace_mode: str,
) -> None:
    path = project / "agent-guardrails.lock.json"
    write_json(
        path,
        {
            **carried_skip(path, version),
            "package": PACKAGE,
            "profile": "strict",
            "ref": f"v{version}",
            "schemaVersion": 1,
            "source": source,
            "surfaces": {
                "antigravity": "workspace-plugin",
                "claude": claude_mode,
                "codex": codex_mode,
            },
            "version": version,
            "workspaceMode": workspace_mode,
        },
    )


def resolve_workspace_mode(requested: str | None, state: dict) -> str:
    """Carry the recorded mode forward; never switch a project on its own."""
    if requested:
        return requested
    previous = state.get("workspaceMode")
    return previous if previous in ("single-repo", "multi-repo") else "single-repo"


def install(args: argparse.Namespace) -> int:
    project = git_root(args.project)
    version = read_version()
    state = previous_state(project)
    verify_previous_hashes(project, state)

    files, hook_mode = copy_managed_files(
        project, state, args.adopt_compatible
    )
    skeleton_created = sorted(
        set(state.get("skeletonCreated", [])) | set(copy_skeleton(project))
    )
    agents_mode, ignore_mode = install_policy_blocks(project)
    adapter_modes = install_adapters(project)
    codex_hook_mode = install_codex_hook(project)
    for name, old_mode in state.get("adapterModes", {}).items():
        if old_mode == "managed" and adapter_modes.get(name) == "compatible-existing":
            adapter_modes[name] = "managed"
    if (
        state.get("codexHookMode") == "managed"
        and codex_hook_mode == "compatible-existing"
    ):
        codex_hook_mode = "managed"
    git_config_mode = install_git_config(project, args.adopt_compatible)
    workspace_mode = resolve_workspace_mode(args.workspace_mode, state)
    governed: list[str] = []
    if workspace_mode == "multi-repo":
        governed = install_workspace_git_config(
            project, discover_repos(project)
        )

    claude_mode = (
        "copied-only" if args.no_claude_native else "pending-native-project"
    )
    codex_mode = "pending-native-user" if args.codex_native else "project"
    write_lock(
        project, version, args.source, claude_mode, codex_mode, workspace_mode
    )
    state_value = {
        "adapterModes": adapter_modes,
        "agentsPolicyMode": agents_mode,
        "codexHookMode": codex_hook_mode,
        "files": files,
        "gitConfigMode": git_config_mode,
        "gitHookMode": hook_mode,
        "gitignoreMode": ignore_mode,
        "package": PACKAGE,
        "schemaVersion": 1,
        "skeletonCreated": skeleton_created,
        "version": version,
        "workspaceMode": workspace_mode,
    }
    write_json(
        project / ".agents" / "guardrails" / "managed-files.json",
        state_value,
    )

    if not args.no_claude_native:
        claude_mode = install_claude(project)
    if args.codex_native:
        codex_mode = install_codex_native(project, args.source, version)
    write_lock(
        project, version, args.source, claude_mode, codex_mode, workspace_mode
    )
    workspace_line = workspace_mode
    if workspace_mode == "multi-repo":
        workspace_line += f" ({len(governed)} sibling repo(s) governed)"
    print(
        f"{PACKAGE} {version}: installed in {project}\n"
        f"  Claude: {claude_mode}\n"
        f"  Codex: {codex_mode}\n"
        "  Antigravity: workspace-plugin\n"
        f"  Workspace: {workspace_line}"
    )
    result = verify_project(project, expected_version=version)
    if result == 0:
        version_notice().record_installed(version)
    return result


def enabled_plugin_in_settings(project: Path) -> bool:
    settings = project / ".claude" / "settings.json"
    if not settings.is_file():
        return False
    return f"{PACKAGE}@{MARKETPLACE}" in settings.read_text(encoding="utf-8")


def verify_project(project: Path, expected_version: str | None = None) -> int:
    errors: list[str] = []
    lock_path = project / "agent-guardrails.lock.json"
    state_path = project / ".agents" / "guardrails" / "managed-files.json"
    lock = json_load(lock_path, {})
    state = json_load(state_path, {})
    if not isinstance(lock, dict) or lock.get("package") != PACKAGE:
        errors.append("agent-guardrails.lock.json is missing or invalid")
        lock = {}
    if not isinstance(state, dict) or state.get("package") != PACKAGE:
        errors.append(".agents/guardrails/managed-files.json is missing or invalid")
        state = {}

    version = expected_version or state.get("version")
    if version and lock.get("version") != version:
        errors.append("lock version does not match installed managed state")
    installed_version = project / ".agents" / "guardrails" / "VERSION"
    if not installed_version.is_file():
        errors.append("installed VERSION is missing")
    elif version and installed_version.read_text(encoding="utf-8").strip() != version:
        errors.append("installed VERSION content does not match the lock")

    for relative, expected in state.get("files", {}).items():
        path = project / relative
        if not path.is_file():
            errors.append(f"managed file missing: {relative}")
        elif sha256(path) != expected:
            errors.append(f"managed file drift: {relative}")

    required = (
        ".agents/memory/INDEX.md",
        ".agents/memory/constraints.md",
        ".agents/plans/INDEX.md",
        ".agents/handoffs/LATEST.md",
        f".agents/plugins/{PACKAGE}/plugin.json",
        f".agents/skills/{SKILL}/SKILL.md",
        ".codex/hooks.json",
        "AGENTS.md",
        "CLAUDE.md",
        "agent-guardrails.lock.json",
    )
    for relative in required:
        if not (project / relative).exists():
            errors.append(f"required project artifact missing: {relative}")

    completed = subprocess.run(
        ["git", "-C", str(project), "config", "core.hooksPath"],
        check=False,
        capture_output=True,
        text=True,
    )
    current_hooks_path = completed.stdout.strip()
    git_config_mode = state.get("gitConfigMode", "project-.githooks")
    if git_config_mode == "compatible-project-.githooks":
        configured_path = Path(current_hooks_path).expanduser()
        if not configured_path.is_absolute():
            configured_path = project / configured_path
        if configured_path.resolve() != (project / ".githooks").resolve():
            errors.append(
                "core.hooksPath changed from the adopted project .githooks"
            )
    elif isinstance(git_config_mode, str) and git_config_mode.startswith(
        "compatible-existing:"
    ):
        expected_hooks_path = git_config_mode.partition(":")[2]
        if current_hooks_path != expected_hooks_path:
            errors.append(
                "core.hooksPath changed from the adopted compatible path"
            )
    elif current_hooks_path not in {".githooks", str(project / ".githooks")}:
        errors.append("core.hooksPath is not project .githooks")

    surfaces = lock.get("surfaces", {}) if isinstance(lock, dict) else {}
    if (
        surfaces.get("claude") == "native-project-local-marketplace"
        and not enabled_plugin_in_settings(project)
    ):
        errors.append("Claude project plugin is not enabled in .claude/settings.json")

    lint = project / ".agents" / "guardrails" / "lint.py"
    if lint.is_file():
        completed = subprocess.run(
            [sys.executable, str(lint), "--project", str(project)],
            check=False,
            text=True,
        )
        if completed.returncode != 0:
            errors.append("guardrails structural lint failed")

    if errors:
        for error in errors:
            print(f"guardrails verify ERROR: {error}", file=sys.stderr)
        print("guardrails verify: FAILED", file=sys.stderr)
        return 1
    print(f"guardrails verify: OK ({lock.get('version')})")
    return 0


def verify(args: argparse.Namespace) -> int:
    project = git_root(args.project)
    if args.latest:
        # First, so that the lint run by verify_project knows the outcome.
        report = version_notice().latest_report(project)
        print(f"guardrails verify: {report}", flush=True)
    return verify_project(project)


def uninstall_preview(args: argparse.Namespace) -> int:
    project = git_root(args.project)
    state = previous_state(project)
    if not state:
        raise GuardrailsError("no managed guardrails state found")
    print("Uninstall preview only; no files were changed.")
    print("\nManaged files that would be removed:")
    for relative in sorted(state.get("files", {})):
        print(f"- {relative}")
    print("- .agents/guardrails/managed-files.json")
    print("- agent-guardrails.lock.json")
    print("\nManaged blocks/settings that require a merge:")
    print(f"- {BEGIN_RULES} … {END_RULES} in AGENTS.md")
    print(f"- {BEGIN_IGNORE} … {END_IGNORE} in .gitignore")
    print("- the guardrails SessionStart entry in .codex/hooks.json")
    print("- core.hooksPath if it still points to .githooks")
    print("\nNative cleanup, when installed:")
    print(f"- claude plugin uninstall {PACKAGE}@{MARKETPLACE} --scope project")
    print(f"- claude plugin marketplace remove {MARKETPLACE} --scope project")
    if (
        json_load(project / "agent-guardrails.lock.json", {})
        .get("surfaces", {})
        .get("codex")
        == "project+native-user"
    ):
        print(f"- codex plugin remove {PACKAGE}@{MARKETPLACE}")
        print(f"- codex plugin marketplace remove {MARKETPLACE}")
    return 0


def add_install_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--project", default=".")
    parser.add_argument("--source", default=DEFAULT_SOURCE)
    parser.add_argument(
        "--no-claude-native",
        action="store_true",
        help="copy project artifacts without running Claude's project install",
    )
    parser.add_argument(
        "--codex-native",
        action="store_true",
        help="also install the user-scoped native Codex plugin",
    )
    parser.add_argument(
        "--adopt-compatible",
        action="store_true",
        help="preserve reviewed compatible hooks and settings",
    )
    parser.add_argument(
        "--workspace-mode",
        choices=("single-repo", "multi-repo"),
        default=None,
        help=(
            "multi-repo also governs sibling checkouts beside the project; "
            "defaults to whatever the project already recorded"
        ),
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Install and maintain Agent Workspace Guardrails."
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("install", "update"):
        subparser = subparsers.add_parser(name)
        add_install_arguments(subparser)
        subparser.set_defaults(func=install)
    verify_parser = subparsers.add_parser("verify")
    verify_parser.add_argument("--project", default=".")
    verify_parser.add_argument(
        "--latest",
        action="store_true",
        help=(
            "also look up the newest release of the lock's https source; being "
            "behind does not change the exit code"
        ),
    )
    verify_parser.set_defaults(func=verify)
    preview = subparsers.add_parser("uninstall-preview")
    preview.add_argument("--project", default=".")
    preview.set_defaults(func=uninstall_preview)
    return parser.parse_args()


def main() -> int:
    try:
        args = parse_args()
        return args.func(args)
    except GuardrailsError as exc:
        print(f"guardrails: {exc}", file=sys.stderr)
        return 2
    except subprocess.CalledProcessError as exc:
        print(f"guardrails: command failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
