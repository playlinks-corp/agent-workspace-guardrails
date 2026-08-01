#!/usr/bin/env python3
"""Validate repository structure without vendor CLI dependencies."""

from __future__ import annotations

import json
from pathlib import Path
import re
import stat
import subprocess
import sys


sys.path.insert(0, str(Path(__file__).resolve().parent))
import release_pointers  # noqa: E402  (same directory, not an installed package)

ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT / "plugins" / "agent-workspace-guardrails"
SKILL = PLUGIN / "skills" / "manage-workspace-guardrails"


def load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise AssertionError(f"invalid JSON {path.relative_to(ROOT)}: {exc}") from exc
    if not isinstance(value, dict):
        raise AssertionError(f"expected JSON object: {path.relative_to(ROOT)}")
    return value


def install_script_errors() -> list[str]:
    """Check the one-shot installers without a Windows or network dependency."""
    errors: list[str] = []
    shell = ROOT / "scripts" / "install.sh"
    powershell = ROOT / "scripts" / "install.ps1"
    zipapp_main = ROOT / "installer" / "_zipapp_main.py"

    for path in (shell, powershell, zipapp_main):
        if not path.is_file():
            errors.append(f"missing release asset script: {path.relative_to(ROOT)}")
            return errors

    shell_text = shell.read_text(encoding="utf-8")
    powershell_text = powershell.read_text(encoding="utf-8")
    for option in ("--version", "--project", "--source", "--from"):
        if option not in shell_text:
            errors.append(f"install.sh does not accept {option}")
    for parameter in ("$Version", "$Project", "$Source", "$From"):
        if parameter not in powershell_text:
            errors.append(f"install.ps1 does not accept {parameter}")
    if "\r\n" in powershell_text:
        errors.append("install.ps1 must use LF endings so Git for Windows keeps it intact")
    if "\r\n" in shell_text:
        errors.append("install.sh must use LF endings")
    if "Get-FileHash" not in powershell_text:
        errors.append("install.ps1 must verify the archive checksum")
    if "sh.exe" not in powershell_text:
        errors.append("install.ps1 must probe for the bash the Git hooks need")

    if "installer/guardrails.py" not in zipapp_main.read_text(encoding="utf-8"):
        errors.append("_zipapp_main.py must run the extracted installer")

    attributes = ROOT / ".gitattributes"
    if not attributes.is_file() or "eol=lf" not in attributes.read_text(
        encoding="utf-8"
    ):
        errors.append(".gitattributes must pin LF endings")

    # Public track: a marketplace consumer reads these before installing.
    license_file = ROOT / "LICENSE"
    if not license_file.is_file():
        errors.append("LICENSE is missing")
    elif "Apache License" not in license_file.read_text(encoding="utf-8"):
        errors.append("LICENSE must be the Apache-2.0 text")
    if not (ROOT / "docs" / "marketplaces.md").is_file():
        errors.append("docs/marketplaces.md is missing")

    github_repo = "playlinks-corp/agent-workspace-guardrails"
    for name in ("install.sh", "install.ps1"):
        if github_repo not in (ROOT / "scripts" / name).read_text(encoding="utf-8"):
            errors.append(f"{name} does not name the public GitHub mirror")
    for manifest in (
        ROOT / ".claude-plugin" / "marketplace.json",
        PLUGIN / ".claude-plugin" / "plugin.json",
        PLUGIN / ".codex-plugin" / "plugin.json",
    ):
        if f"github.com/{github_repo}" not in manifest.read_text(encoding="utf-8"):
            errors.append(
                f"{manifest.relative_to(ROOT)} still points away from the public mirror"
            )
    errors.extend(private_coordinate_errors())
    return errors


def private_coordinate_errors() -> list[str]:
    """Keep a private mirror's coordinates out of this public repository.

    The host is not a credential, but it lands in public git history forever,
    so the private mirror is addressed through the environment instead. This
    check is what stops it from creeping back in.
    """
    # Assembled so this file does not itself contain a matching literal.
    patterns = (
        ("private GitLab host", re.compile(r"gitlab\." + r"playlinks\.co")),
        ("private project path", re.compile(r"platform/" + r"ai-things")),
    )
    errors: list[str] = []
    tracked = subprocess.run(
        ["git", "-C", str(ROOT), "ls-files", "-z"],
        check=False,
        capture_output=True,
    )
    if tracked.returncode != 0:
        return errors
    for raw in tracked.stdout.split(b"\0"):
        if not raw:
            continue
        path = ROOT / raw.decode()
        try:
            content = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for label, pattern in patterns:
            if pattern.search(content):
                errors.append(
                    f"{raw.decode()} names a {label}; address a private mirror "
                    "through AGENT_GUARDRAILS_GITLAB_* instead"
                )
    return errors


def main() -> int:
    errors: list[str] = []
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    codex_manifest = load(PLUGIN / ".codex-plugin" / "plugin.json")
    claude_manifest = load(PLUGIN / ".claude-plugin" / "plugin.json")
    claude_marketplace = load(ROOT / ".claude-plugin" / "marketplace.json")
    codex_marketplace = load(ROOT / ".agents" / "plugins" / "marketplace.json")
    antigravity_manifest = load(PLUGIN / "plugin.json")
    claude_hooks = load(PLUGIN / "hooks" / "hooks.json")
    antigravity_hooks = load(PLUGIN / "hooks.json")

    for label, value in (
        ("Codex manifest", codex_manifest.get("version")),
        ("Claude manifest", claude_manifest.get("version")),
        ("Claude marketplace", claude_marketplace.get("version")),
    ):
        if value != version:
            errors.append(f"{label} version {value!r} != {version!r}")
    for plugin in claude_marketplace.get("plugins", []):
        if plugin.get("name") == "agent-workspace-guardrails":
            if plugin.get("version") != version:
                errors.append("Claude marketplace plugin version is out of sync")

    # The manifests above are only half of "version sync". A release pointer left
    # behind in the docs sends readers to the wrong tag or a nonexistent asset,
    # which is worse than a stale manifest because it silently succeeds against
    # the previous release.
    for relative, number, found in release_pointers.find_stale(version, ROOT):
        errors.append(
            f"{relative}:{number} release pointer {found!r} != {version} "
            "(fix: python3 scripts/set_version.py $(cat VERSION))"
        )

    for manifest in (codex_manifest, claude_manifest, antigravity_manifest):
        if manifest.get("name") != "agent-workspace-guardrails":
            errors.append("plugin manifest name mismatch")
    if codex_marketplace.get("name") != "playlinks-agent-guardrails":
        errors.append("Codex marketplace name mismatch")
    if claude_marketplace.get("name") != "playlinks-agent-guardrails":
        errors.append("Claude marketplace name mismatch")
    if "SessionStart" not in claude_hooks.get("hooks", {}):
        errors.append("Claude/Codex plugin SessionStart hook is missing")
    antigravity_definition = antigravity_hooks.get(
        "workspace-guardrails-context", {}
    )
    if "PreInvocation" not in antigravity_definition:
        errors.append("Antigravity PreInvocation hook is missing")

    skill_text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    if not skill_text.startswith("---\nname: manage-workspace-guardrails\n"):
        errors.append("skill frontmatter/name is invalid")
    if "TODO" in skill_text:
        errors.append("skill still contains TODO placeholders")
    if len(skill_text.splitlines()) >= 500:
        errors.append("skill exceeds the 500-line progressive-disclosure limit")
    openai_yaml = (SKILL / "agents" / "openai.yaml").read_text(encoding="utf-8")
    if "$manage-workspace-guardrails" not in openai_yaml:
        errors.append("skill default prompt must name $manage-workspace-guardrails")

    executable = (
        ROOT / "bin" / "guardrails",
        ROOT / "installer" / "guardrails.py",
        ROOT / "installer" / "_zipapp_main.py",
        ROOT / "payload" / "managed" / "hooks" / "codex-commit-trailer.sh",
        ROOT / "payload" / "managed" / "hooks" / "install-githooks.sh",
        ROOT / "payload" / "managed" / "hooks" / "list-repos.sh",
        ROOT / "payload" / "managed" / "tests" / "commit-trailer.py",
        ROOT / "payload" / "managed" / "git-hooks" / "commit-msg",
        ROOT / "payload" / "managed" / "git-hooks" / "pre-commit",
        PLUGIN / "hooks" / "session-start.sh",
        ROOT / "scripts" / "install.sh",
        ROOT / "scripts" / "publish_release.py",
        ROOT / "scripts" / "publish_github_release.py",
    )
    for path in executable:
        if not path.is_file() or not (path.stat().st_mode & stat.S_IXUSR):
            errors.append(f"missing executable bit: {path.relative_to(ROOT)}")

    errors.extend(install_script_errors())

    forbidden = ("[TO" + "DO:",)
    for path in ROOT.rglob("*"):
        if (
            not path.is_file()
            or ".git" in path.relative_to(ROOT).parts
            or "dist" in path.relative_to(ROOT).parts
        ):
            continue
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for token in forbidden:
            if token in content:
                errors.append(f"placeholder {token!r} in {path.relative_to(ROOT)}")

    completed = subprocess.run(
        [sys.executable, str(ROOT / "installer" / "guardrails.py"), "--help"],
        check=False,
        capture_output=True,
        text=True,
    )
    if completed.returncode != 0:
        errors.append("installer --help failed")

    if errors:
        for error in errors:
            print(f"validate ERROR: {error}", file=sys.stderr)
        print("validate: FAILED", file=sys.stderr)
        return 1
    print(f"validate: OK ({version})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
