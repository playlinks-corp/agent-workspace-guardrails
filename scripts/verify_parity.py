#!/usr/bin/env python3
"""Compare this bundle against the native .agents guardrails it came from.

Tier 1 (`tests/test_parity.py`) asserts the bundle behaves correctly on its own.
This is Tier 2: run the same drift past both layers and report where their
verdicts differ, so an adopting project can see what it gains and loses rather
than take a claim of equivalence on faith.

Requires a native layer to compare against; without one every differential row
is reported as SKIPPED instead of silently passing.

    python3 scripts/verify_parity.py --native-root ..
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "installer" / "guardrails.py"
ROLLOUT = (
    '{"type":"turn_context","payload":{"model":"gpt-5.6-terra","effort":"medium"}}\n'
    '{"type":"turn_context","payload":{"model":"gpt-5.6-sol","effort":"xhigh"}}\n'
)
ACTIVE_IDENTITY = "Co-Authored-By: Codex GPT-5.6-Sol(Extra High)"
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
AGENT_ENV = {"CLAUDECODE": "1"}
CLEAN_KEYS = (
    "CLAUDECODE",
    "CLAUDE_CODE_ENTRYPOINT",
    "CODEX_SANDBOX",
    "CODEX_THREAD_ID",
    "CODEX_TRANSCRIPT_PATH",
    "GEMINI_CLI",
    "AGENT_COMMIT",
    "HUMAN_COMMIT",
)


def run(
    command: list[str],
    cwd: Path,
    env: dict[str, str] | None = None,
    stdin: str | None = None,
) -> subprocess.CompletedProcess[str]:
    merged = os.environ.copy()
    merged["PYTHONDONTWRITEBYTECODE"] = "1"
    # The scratch consumer must not reach the network or the user's cache.
    merged["AGENT_GUARDRAILS_NO_UPDATE_CHECK"] = "1"
    for key in CLEAN_KEYS:
        merged.pop(key, None)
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


class Rows:
    def __init__(self) -> None:
        self.rows: list[dict] = []

    def add(
        self,
        section: str,
        case: str,
        native: str,
        bundled: str,
        note: str = "",
        informational: bool = False,
    ) -> None:
        if native == "SKIPPED" or bundled == "SKIPPED":
            verdict = "SKIPPED"
        elif informational:
            verdict = "INFO"
        elif native == bundled:
            verdict = "MATCH"
        else:
            verdict = "DIFFERS"
        self.rows.append(
            {
                "section": section,
                "case": case,
                "native": native,
                "bundled": bundled,
                "verdict": verdict,
                "note": note,
            }
        )

    def counts(self) -> dict[str, int]:
        tally = {"MATCH": 0, "DIFFERS": 0, "SKIPPED": 0, "INFO": 0}
        for row in self.rows:
            tally[row["verdict"]] += 1
        return tally


def make_repo(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    for command in (
        ["git", "init", "-b", "main"],
        ["git", "config", "user.email", "parity@example.com"],
        ["git", "config", "user.name", "Parity"],
        ["git", "config", "commit.gpgsign", "false"],
    ):
        run(command, path)


def seed_sibling(sibling: Path) -> None:
    """The compliant sibling both sandboxes start from."""
    (sibling / "AGENTS.md").write_text(
        f"# Agent Instructions — {sibling.name}\n\n"
        "Read the workspace root `../AGENTS.md` first.\n",
        encoding="utf-8",
    )
    (sibling / "CLAUDE.md").write_text(
        "# Claude Project Entry\n\nRead `AGENTS.md` first.\n", encoding="utf-8"
    )


def build_bundled_consumer(base: Path) -> Path:
    project = base / "bundled"
    make_repo(project)
    sibling = project / "good-repo"
    make_repo(sibling)
    seed_sibling(sibling)
    installed = run(
        [
            sys.executable,
            str(INSTALLER),
            "install",
            "--project",
            str(project),
            "--no-claude-native",
            "--workspace-mode",
            "multi-repo",
        ],
        ROOT,
    )
    if installed.returncode != 0:
        raise SystemExit(f"bundled install failed: {installed.stderr}")
    agents = project / ".agents"
    (agents / "handoffs" / "2026-01-02-first.md").write_text(
        "# First handoff\n", encoding="utf-8"
    )
    (agents / "handoffs" / "LATEST.md").write_text(
        "# Latest handoff\n\nFile: 2026-01-02-first.md\nSummary: baseline.\n",
        encoding="utf-8",
    )
    return project


def build_native_sandbox(base: Path, native_root: Path) -> Path | None:
    """Copy the native rules layer into a sandbox, as its own suite does."""
    required = [
        native_root / ".agents",
        native_root / ".githooks",
        native_root / "AGENTS.md",
    ]
    if not all(path.exists() for path in required):
        return None
    project = base / "native"
    project.mkdir(parents=True)
    shutil.copytree(native_root / ".agents", project / ".agents", symlinks=True)
    shutil.copytree(native_root / ".githooks", project / ".githooks", symlinks=True)
    shutil.copy2(native_root / "AGENTS.md", project / "AGENTS.md")
    if (native_root / ".codex" / "hooks.json").is_file():
        (project / ".codex").mkdir(parents=True, exist_ok=True)
        shutil.copy2(
            native_root / ".codex" / "hooks.json", project / ".codex" / "hooks.json"
        )
    (project / "CLAUDE.md").symlink_to("AGENTS.md")
    shutil.rmtree(project / ".agents" / "local", ignore_errors=True)
    shutil.rmtree(project / ".agents" / "sessions" / "active", ignore_errors=True)
    (project / ".agents" / "sessions" / "active").mkdir(parents=True)
    make_repo(project)
    # Unresolved on purpose: the native lint compares core.hooksPath as a
    # string against the logical path its shell helpers report, so a resolved
    # path would fail its own coverage check under a symlinked temp dir.
    run(["git", "config", "core.hooksPath", str(project / ".githooks")], project)
    sibling = project / "good-repo"
    make_repo(sibling)
    seed_sibling(sibling)
    run(["git", "config", "core.hooksPath", str(project / ".githooks")], sibling)
    return project


def lint_verdict(project: Path, native: bool) -> str:
    if native:
        script = project / ".agents" / "tests" / "agents-lint.sh"
        command = ["bash", str(script)]
    else:
        script = project / ".agents" / "guardrails" / "lint.py"
        command = [sys.executable, str(script), "--project", str(project)]
    if not script.is_file():
        return "SKIPPED"
    completed = run(command, project)
    return "BLOCKS" if completed.returncode != 0 else "ALLOWS"


def mutate_and_measure(project: Path | None, native: bool, mutation) -> str:
    """Apply a mutation, read the lint verdict, then undo it."""
    if project is None:
        return "SKIPPED"
    undo = mutation(project, native)
    try:
        return lint_verdict(project, native)
    finally:
        if undo is not None:
            undo()


# ---- mutations: each returns an undo callable ---------------------------


def mutate_unindexed_memory(project: Path, native: bool):
    path = project / ".agents" / "memory" / "2026-01-01-unindexed.md"
    path.write_text("- placeholder\n", encoding="utf-8")
    return lambda: path.unlink(missing_ok=True)


def mutate_dangling_index(project: Path, native: bool):
    path = project / ".agents" / "memory" / "INDEX.md"
    original = path.read_bytes()
    path.write_text(
        original.decode("utf-8") + "\n- ghost: memory/ghost-note.md\n",
        encoding="utf-8",
    )
    return lambda: path.write_bytes(original)


def mutate_statusless_plan(project: Path, native: bool):
    path = project / ".agents" / "plans" / "2026-01-01-statusless.md"
    path.write_text("# Plan without status\n", encoding="utf-8")
    return lambda: path.unlink(missing_ok=True)


def mutate_stale_latest(project: Path, native: bool):
    path = project / ".agents" / "handoffs" / "2099-01-01-newer.md"
    path.write_text("# Handoff newer than LATEST\n", encoding="utf-8")
    return lambda: path.unlink(missing_ok=True)


def mutate_fat_root_adapter(project: Path, native: bool):
    path = project / "CLAUDE.md"
    was_symlink = path.is_symlink()
    target = os.readlink(path) if was_symlink else None
    original = None if was_symlink else path.read_bytes()
    path.unlink()
    path.write_text("root adapter must not carry rules\n" * 20, encoding="utf-8")

    def undo() -> None:
        path.unlink()
        if was_symlink:
            path.symlink_to(target)
        elif original is not None:
            path.write_bytes(original)

    return undo


def mutate_unprotected_sibling(project: Path, native: bool):
    sibling = project / "good-repo"
    previous = run(["git", "config", "core.hooksPath"], sibling).stdout.strip()
    run(["git", "config", "--unset", "core.hooksPath"], sibling)
    return lambda: run(
        ["git", "config", "core.hooksPath", previous], sibling
    ) if previous else None


def mutate_sibling_elsewhere(project: Path, native: bool):
    sibling = project / "good-repo"
    previous = run(["git", "config", "core.hooksPath"], sibling).stdout.strip()
    run(["git", "config", "core.hooksPath", "/elsewhere/hooks"], sibling)
    return lambda: run(["git", "config", "core.hooksPath", previous], sibling)


def mutate_sibling_missing_agents(project: Path, native: bool):
    path = project / "good-repo" / "AGENTS.md"
    original = path.read_bytes()
    path.unlink()
    return lambda: path.write_bytes(original)


def mutate_sibling_adapter_drift(project: Path, native: bool):
    path = project / "good-repo" / "CLAUDE.md"
    original = path.read_bytes()
    path.write_text("padding to exceed the adapter cap\n" * 20, encoding="utf-8")
    return lambda: path.write_bytes(original)


def mutate_narrow_codex_matcher(project: Path, native: bool):
    path = project / ".codex" / "hooks.json"
    if not path.is_file():
        return None
    original = path.read_bytes()
    config = json.loads(original)
    groups = config.get("hooks", {}).get("SessionStart", [])
    for group in groups:
        group["matcher"] = "startup"
    path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    return lambda: path.write_bytes(original)


def mutate_trailer_reference_removed(project: Path, native: bool):
    path = project / ".githooks" / "commit-msg"
    original = path.read_bytes()
    path.write_text(
        original.decode("utf-8").replace(
            "codex-commit-trailer.sh", "some-other-helper.sh"
        ),
        encoding="utf-8",
    )
    return lambda: path.write_bytes(original)


def mutate_trailer_suite_deleted(project: Path, native: bool):
    path = (
        project / ".agents" / "tests" / "commit-trailer.sh"
        if native
        else project / ".agents" / "guardrails" / "tests" / "commit-trailer.py"
    )
    if not path.is_file():
        return None
    original = path.read_bytes()
    mode = path.stat().st_mode
    path.unlink()

    def undo() -> None:
        path.write_bytes(original)
        path.chmod(mode)

    return undo


def mutate_plain_directory_beside(project: Path, native: bool):
    path = project / "not-a-repo" / "nested"
    path.mkdir(parents=True, exist_ok=True)
    return lambda: shutil.rmtree(project / "not-a-repo", ignore_errors=True)


def mutate_same_day_handoff(project: Path, native: bool):
    handoffs = project / ".agents" / "handoffs"
    target = ""
    latest = handoffs / "LATEST.md"
    for line in latest.read_text(encoding="utf-8").splitlines():
        if line.startswith("File: "):
            target = line[len("File: ") :].strip()
            break
    day = target[:10] if target else "2026-01-02"
    path = handoffs / f"{day}-aaa-same-day.md"
    path.write_text("# Same-day sibling handoff\n", encoding="utf-8")
    return lambda: path.unlink(missing_ok=True)


MUTATIONS = (
    ("unindexed memory file", mutate_unindexed_memory, "BLOCKS"),
    ("index entry with no file", mutate_dangling_index, "BLOCKS"),
    ("plan without ## Status", mutate_statusless_plan, "BLOCKS"),
    ("handoff newer than LATEST", mutate_stale_latest, "BLOCKS"),
    ("root adapter carrying rules", mutate_fat_root_adapter, "BLOCKS"),
    ("sibling repo with no hooks", mutate_unprotected_sibling, "BLOCKS"),
    ("sibling hooks pointing elsewhere", mutate_sibling_elsewhere, "BLOCKS"),
    ("sibling with no AGENTS.md", mutate_sibling_missing_agents, "ALLOWS"),
    ("sibling adapter drift", mutate_sibling_adapter_drift, "ALLOWS"),
    ("plain directory beside project", mutate_plain_directory_beside, "ALLOWS"),
    ("same-day handoff before pointer", mutate_same_day_handoff, "ALLOWS"),
    ("narrowed Codex matcher", mutate_narrow_codex_matcher, "BLOCKS"),
    ("commit-msg not calling the helper", mutate_trailer_reference_removed, "BLOCKS"),
    ("trailer regression suite deleted", mutate_trailer_suite_deleted, "BLOCKS"),
)


def compare_secret_patterns(native_root: Path, rows: Rows) -> None:
    bundled = ROOT / "payload" / "managed" / "git-hooks" / "pre-commit"
    native = native_root / ".githooks" / "pre-commit"

    def patterns(path: Path) -> list[str]:
        if not path.is_file():
            return []
        collected: list[str] = []
        inside = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("patterns=("):
                inside = True
                continue
            if inside:
                if line.strip() == ")":
                    break
                collected.append(line.strip())
        return collected

    native_patterns = patterns(native)
    bundled_patterns = patterns(bundled)
    for index, (label, _) in enumerate(SECRET_FIXTURES):
        native_value = (
            native_patterns[index] if index < len(native_patterns) else "SKIPPED"
        )
        bundled_value = (
            bundled_patterns[index] if index < len(bundled_patterns) else "MISSING"
        )
        if not native_patterns:
            native_value = "SKIPPED"
        rows.add("secret patterns", label, native_value, bundled_value)


def measure_secret_enforcement(project: Path, rows: Rows) -> None:
    hook = project / ".githooks" / "pre-commit"
    for label, secret in SECRET_FIXTURES:
        fixture = project / "parity-fixture.txt"
        fixture.write_text(secret + "\n", encoding="utf-8")
        run(["git", "add", "parity-fixture.txt"], project)
        blocked = run([str(hook)], project).returncode != 0

        fixture.write_text(
            f"{secret}  # pragma: allowlist secret\n", encoding="utf-8"
        )
        run(["git", "add", "parity-fixture.txt"], project)
        allowed = run([str(hook)], project).returncode == 0
        rows.add(
            "secret enforcement",
            label,
            "BLOCKS + pragma allows",
            ("BLOCKS" if blocked else "MISSES")
            + " + pragma "
            + ("allows" if allowed else "REJECTS"),
        )
    run(["git", "rm", "-q", "--cached", "parity-fixture.txt"], project)
    (project / "parity-fixture.txt").unlink(missing_ok=True)


def measure_injection(hook_home: Path | None, native: bool, against: Path) -> str:
    """Measure a hook's payload for one project, whichever layer owns the hook.

    Both hooks honour CLAUDE_PROJECT_DIR, so pointing them at the same project
    is what makes the two byte counts comparable at all.
    """
    if hook_home is None:
        return "SKIPPED"
    hook = (
        hook_home / ".agents" / "hooks" / "session-start.sh"
        if native
        else hook_home / ".agents" / "guardrails" / "hooks" / "session-start.py"
    )
    if not hook.is_file():
        return "SKIPPED"
    command = ["bash", str(hook)] if native else [sys.executable, str(hook)]
    completed = run(command, against, env={"CLAUDE_PROJECT_DIR": str(against)})
    if completed.returncode != 0:
        return "ERROR"
    try:
        payload = json.loads(completed.stdout or "{}")
    except ValueError:
        return "ERROR"
    context = payload.get("hookSpecificOutput", {}).get("additionalContext", "")
    return f"{len(context)} B"


def measure_trailer(project: Path, native: bool, workdir: Path) -> str:
    helper = (
        project / ".agents" / "hooks" / "codex-commit-trailer.sh"
        if native
        else project / ".agents" / "guardrails" / "hooks" / "codex-commit-trailer.sh"
    )
    if not helper.is_file():
        return "SKIPPED"
    rollout = workdir / "rollout-fixture.jsonl"
    rollout.write_text(ROLLOUT, encoding="utf-8")
    completed = run(
        [str(helper)],
        project,
        env={
            "CODEX_THREAD_ID": "fixture",
            "CODEX_TRANSCRIPT_PATH": str(rollout),
            "CODEX_SANDBOX": "workspace-write",
        },
    )
    return completed.stdout.strip() if completed.returncode == 0 else "ERROR"


def render_markdown(rows: Rows, native_root: Path | None, version: str) -> str:
    tally = rows.counts()
    lines = [
        "# Guardrails parity report",
        "",
        f"- bundle version: {version}",
        f"- native layer: {native_root if native_root else 'not available (differential rows SKIPPED)'}",
        f"- match: {tally['MATCH']}, differs: {tally['DIFFERS']}, "
        f"informational: {tally['INFO']}, skipped: {tally['SKIPPED']}",
        "",
    ]
    for section in dict.fromkeys(row["section"] for row in rows.rows):
        lines += [
            f"## {section}",
            "",
            "| case | native | bundled | verdict |",
            "| --- | --- | --- | --- |",
        ]
        for row in rows.rows:
            if row["section"] != section:
                continue
            note = f" {row['note']}" if row["note"] else ""
            lines.append(
                f"| {row['case']} | `{row['native']}` | `{row['bundled']}` "
                f"| {row['verdict']}{note} |"
            )
        lines.append("")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--native-root",
        help="path to a checkout carrying the native .agents layer",
    )
    parser.add_argument("--markdown", help="write the report here")
    parser.add_argument("--json", dest="json_path", help="write the raw rows here")
    args = parser.parse_args()

    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    native_root = Path(args.native_root).resolve() if args.native_root else None
    rows = Rows()

    with tempfile.TemporaryDirectory(prefix="guardrails-parity-tier2-") as workdir:
        base = Path(workdir)
        bundled = build_bundled_consumer(base)
        native = (
            build_native_sandbox(base, native_root) if native_root else None
        )
        if native_root and native is None:
            print(
                f"verify_parity: {native_root} has no .agents/.githooks layer; "
                "differential rows will be SKIPPED",
                file=sys.stderr,
            )

        rows.add(
            "baseline",
            "clean tree lints clean",
            lint_verdict(native, True) if native else "SKIPPED",
            lint_verdict(bundled, False),
        )
        for label, mutation, expected in MUTATIONS:
            rows.add(
                "mutation verdicts",
                label,
                mutate_and_measure(native, True, mutation),
                mutate_and_measure(bundled, False, mutation),
                note=f"(expected {expected})",
            )

        if native_root:
            compare_secret_patterns(native_root, rows)
        measure_secret_enforcement(bundled, rows)

        rows.add(
            "session injection",
            "additionalContext size for the same project",
            measure_injection(native, True, bundled),
            measure_injection(bundled, False, bundled),
            note="— wording differs by design; Tier 1 asserts non-empty and "
            "within the 6000 B limit",
            informational=True,
        )
        rows.add(
            "commit trailer",
            "derived identity for one rollout",
            measure_trailer(native, True, base) if native else "SKIPPED",
            measure_trailer(bundled, False, base),
        )

    report = render_markdown(rows, native_root, version)
    if args.markdown:
        Path(args.markdown).write_text(report, encoding="utf-8")
        print(f"wrote {args.markdown}")
    else:
        print(report)
    if args.json_path:
        Path(args.json_path).write_text(
            json.dumps(
                {"version": version, "counts": rows.counts(), "rows": rows.rows},
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        print(f"wrote {args.json_path}")

    tally = rows.counts()
    print(
        f"verify_parity: match {tally['MATCH']}, differs {tally['DIFFERS']}, "
        f"informational {tally['INFO']}, skipped {tally['SKIPPED']}"
    )
    return 1 if tally["DIFFERS"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
