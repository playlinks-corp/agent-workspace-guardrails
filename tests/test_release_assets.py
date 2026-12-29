from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import isolation  # noqa: E402, F401  (no network, no real user cache)


REPO = Path(__file__).resolve().parents[1]
PACKAGER = REPO / "scripts" / "package_release.py"
INSTALL_SH = REPO / "scripts" / "install.sh"
VERSION = (REPO / "VERSION").read_text(encoding="utf-8").strip()
PACKAGE = "agent-workspace-guardrails"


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


class ReleaseAssetTests(unittest.TestCase):
    """Build the release assets once, then assert what consumers rely on."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.temp = tempfile.TemporaryDirectory(prefix="guardrails-assets-")
        cls.dist = Path(cls.temp.name) / "dist"
        built = run(
            [
                sys.executable,
                str(PACKAGER),
                "--allow-dirty",
                "--output-dir",
                str(cls.dist),
            ],
            cwd=REPO,
        )
        if built.returncode != 0:
            raise AssertionError("release packaging failed: " + built.stderr.strip())
        cls.tarball = cls.dist / f"{PACKAGE}-{VERSION}.tar.gz"
        cls.pyz = cls.dist / f"{PACKAGE}-{VERSION}.pyz"
        cls.checksums = cls.dist / f"{PACKAGE}-{VERSION}.sha256"

    @classmethod
    def tearDownClass(cls) -> None:
        cls.temp.cleanup()

    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory(prefix="guardrails-consumer-")
        self.project = Path(self.scratch.name)
        created = run(["git", "init", "-b", "main", str(self.project)], cwd=REPO)
        self.assertEqual(created.returncode, 0, created.stderr)

    def tearDown(self) -> None:
        self.scratch.cleanup()

    def snapshot(self) -> dict[str, tuple[str, int]]:
        result: dict[str, tuple[str, int]] = {}
        for path in sorted(self.project.rglob("*")):
            relative = path.relative_to(self.project)
            if not path.is_file() or ".git" in relative.parts:
                continue
            result[relative.as_posix()] = (
                hashlib.sha256(path.read_bytes()).hexdigest(),
                path.stat().st_mode & 0o777,
            )
        return result

    def test_checksum_manifest_covers_every_asset(self) -> None:
        entries = {
            line.split()[1]: line.split()[0]
            for line in self.checksums.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
        self.assertEqual(
            set(entries),
            {
                f"{PACKAGE}-{VERSION}.tar.gz",
                f"{PACKAGE}-{VERSION}.pyz",
                "install.sh",
                "install.ps1",
            },
        )
        for name, digest in entries.items():
            data = (self.dist / name).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), digest, name)

    def test_zipapp_is_deterministic_and_executable(self) -> None:
        first = self.pyz.read_bytes()
        rebuilt = Path(self.temp.name) / "again"
        again = run(
            [
                sys.executable,
                str(PACKAGER),
                "--allow-dirty",
                "--output-dir",
                str(rebuilt),
            ],
            cwd=REPO,
        )
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(first, (rebuilt / self.pyz.name).read_bytes())

        self.assertTrue(first.startswith(b"#!"))
        self.assertTrue(self.pyz.stat().st_mode & 0o111)
        with zipfile.ZipFile(self.pyz) as bundle:
            names = bundle.namelist()
            self.assertEqual(names, sorted(names))
            self.assertIn("__main__.py", names)
            installer = bundle.getinfo("installer/guardrails.py")
        self.assertEqual(installer.date_time, (1980, 1, 1, 0, 0, 0))
        self.assertTrue((installer.external_attr >> 16) & 0o111)

    def test_zipapp_install_matches_a_checkout_install(self) -> None:
        from_pyz = run(
            [
                sys.executable,
                str(self.pyz),
                "install",
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(from_pyz.returncode, 0, from_pyz.stderr)
        pyz_state = self.snapshot()
        self.assertIn("agent-guardrails.lock.json", pyz_state)

        again = run(
            [
                sys.executable,
                str(self.pyz),
                "install",
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(pyz_state, self.snapshot(), "second pyz install was not a no-op")

        with tempfile.TemporaryDirectory(prefix="guardrails-checkout-") as other:
            reference = Path(other)
            created = run(["git", "init", "-b", "main", str(reference)], cwd=REPO)
            self.assertEqual(created.returncode, 0, created.stderr)
            from_checkout = run(
                [
                    sys.executable,
                    str(REPO / "installer" / "guardrails.py"),
                    "install",
                    "--project",
                    str(reference),
                    "--no-claude-native",
                ],
                cwd=REPO,
            )
            self.assertEqual(from_checkout.returncode, 0, from_checkout.stderr)
            reference_state = {
                path.relative_to(reference).as_posix(): (
                    hashlib.sha256(path.read_bytes()).hexdigest(),
                    path.stat().st_mode & 0o777,
                )
                for path in sorted(reference.rglob("*"))
                if path.is_file()
                and ".git" not in path.relative_to(reference).parts
            }
        self.assertEqual(pyz_state, reference_state)

    def test_install_sh_from_local_tarball_is_idempotent(self) -> None:
        first = run(
            [
                "bash",
                str(INSTALL_SH),
                "--from",
                str(self.tarball),
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("checksum OK", first.stdout)
        self.assertIn("guardrails verify: OK", first.stdout)
        before = self.snapshot()

        second = run(
            [
                "bash",
                str(INSTALL_SH),
                "--from",
                str(self.tarball),
                "--project",
                str(self.project),
                "--no-claude-native",
            ],
            cwd=self.project,
        )
        self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
        self.assertEqual(before, self.snapshot())

        lock = self.project / "agent-guardrails.lock.json"
        self.assertIn(
            "github.com/playlinks-corp/agent-workspace-guardrails",
            lock.read_text(encoding="utf-8"),
        )

    def test_install_sh_rejects_a_corrupted_tarball(self) -> None:
        with tempfile.TemporaryDirectory(prefix="guardrails-tamper-") as other:
            staging = Path(other)
            tampered = staging / self.tarball.name
            tampered.write_bytes(self.tarball.read_bytes() + b"tampered")
            (staging / self.checksums.name).write_bytes(self.checksums.read_bytes())
            blocked = run(
                [
                    "bash",
                    str(INSTALL_SH),
                    "--from",
                    str(tampered),
                    "--project",
                    str(self.project),
                    "--no-claude-native",
                ],
                cwd=self.project,
            )
        self.assertEqual(blocked.returncode, 1)
        self.assertIn("checksum mismatch", blocked.stderr)
        self.assertFalse((self.project / "agent-guardrails.lock.json").exists())


if __name__ == "__main__":
    unittest.main()
