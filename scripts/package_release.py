#!/usr/bin/env python3
"""Build deterministic release archives and checksums."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import io
from pathlib import Path
import subprocess
import tarfile
import zipfile


ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_PARTS = {".git", "dist", "__pycache__", ".pytest_cache"}
ZIPAPP_MAIN = ROOT / "installer" / "_zipapp_main.py"
ZIPAPP_SHEBANG = b"#!/usr/bin/env python3\n"
INSTALL_SCRIPTS = ("install.sh", "install.ps1")


def source_files(from_worktree: bool) -> list[Path]:
    if not from_worktree:
        status = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=ROOT,
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        if status.strip():
            raise SystemExit("release packaging requires a clean Git worktree")
        listed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=ROOT,
            check=True,
            capture_output=True,
        ).stdout.split(b"\0")
        return sorted(ROOT / item.decode() for item in listed if item)

    return sorted(
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and not any(part in EXCLUDED_PARTS for part in path.relative_to(ROOT).parts)
    )


def archive_bytes(files: list[Path], version: str) -> bytes:
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as archive:
        prefix = Path(f"agent-workspace-guardrails-{version}")
        for path in files:
            relative = path.relative_to(ROOT)
            info = tarfile.TarInfo((prefix / relative).as_posix())
            data = path.read_bytes()
            info.size = len(data)
            info.mode = path.stat().st_mode & 0o777
            info.uid = 0
            info.gid = 0
            info.uname = "root"
            info.gname = "root"
            info.mtime = 0
            archive.addfile(info, io.BytesIO(data))
    output = io.BytesIO()
    with gzip.GzipFile(fileobj=output, mode="wb", mtime=0) as compressed:
        compressed.write(raw.getvalue())
    return output.getvalue()


def pyz_bytes(files: list[Path]) -> bytes:
    """Build a self-extracting zipapp with no timestamp or ordering variance.

    Entries are stored rather than deflated so the bytes stay identical across
    zlib versions, which keeps a CI-built archive comparable to a local one.
    """
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, mode="w", compression=zipfile.ZIP_STORED) as bundle:
        members = [(path.relative_to(ROOT).as_posix(), path) for path in files]
        members.append(("__main__.py", ZIPAPP_MAIN))
        for name, path in sorted(members):
            info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            mode = path.stat().st_mode & 0o777
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_STORED
            bundle.writestr(info, path.read_bytes())
    return ZIPAPP_SHEBANG + raw.getvalue()


def validate_pyz(data: bytes) -> None:
    offset = len(ZIPAPP_SHEBANG)
    with zipfile.ZipFile(io.BytesIO(data[offset:])) as bundle:
        names = set(bundle.namelist())
        installer = bundle.getinfo("installer/guardrails.py")
    missing = {"__main__.py", "installer/guardrails.py", "VERSION"} - names
    if missing:
        raise SystemExit(f"zipapp missing required paths: {sorted(missing)}")
    if not (installer.external_attr >> 16) & 0o111:
        raise SystemExit("zipapp lost the installer executable bit")


def validate_archive(data: bytes, version: str) -> None:
    required = {
        f"agent-workspace-guardrails-{version}/VERSION",
        (
            f"agent-workspace-guardrails-{version}/"
            "installer/guardrails.py"
        ),
        (
            f"agent-workspace-guardrails-{version}/plugins/"
            "agent-workspace-guardrails/.codex-plugin/plugin.json"
        ),
        (
            f"agent-workspace-guardrails-{version}/plugins/"
            "agent-workspace-guardrails/.claude-plugin/plugin.json"
        ),
        (
            f"agent-workspace-guardrails-{version}/plugins/"
            "agent-workspace-guardrails/plugin.json"
        ),
    }
    with gzip.GzipFile(fileobj=io.BytesIO(data), mode="rb") as compressed:
        with tarfile.open(fileobj=io.BytesIO(compressed.read()), mode="r:") as archive:
            names = set(archive.getnames())
    missing = required - names
    if missing:
        raise SystemExit(f"archive missing required paths: {sorted(missing)}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--output-dir", default="dist")
    parser.add_argument(
        "--allow-dirty",
        action="store_true",
        help="package the working tree instead of the committed files (tests only)",
    )
    args = parser.parse_args()
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    files = source_files(args.check or args.allow_dirty)
    data = archive_bytes(files, version)
    validate_archive(data, version)
    zipapp = pyz_bytes(files)
    validate_pyz(zipapp)

    if args.check:
        if hashlib.sha256(data).digest() != hashlib.sha256(
            archive_bytes(files, version)
        ).digest():
            raise SystemExit("release archive is not deterministic")
        if hashlib.sha256(zipapp).digest() != hashlib.sha256(
            pyz_bytes(files)
        ).digest():
            raise SystemExit("release zipapp is not deterministic")
        print(f"package check: OK ({len(files)} files, version {version})")
        return 0

    output_dir = (ROOT / args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"agent-workspace-guardrails-{version}"
    written: list[Path] = []

    archive = output_dir / f"{stem}.tar.gz"
    archive.write_bytes(data)
    written.append(archive)

    pyz = output_dir / f"{stem}.pyz"
    pyz.write_bytes(zipapp)
    pyz.chmod(0o755)
    written.append(pyz)

    for name in INSTALL_SCRIPTS:
        source = ROOT / "scripts" / name
        target = output_dir / name
        target.write_bytes(source.read_bytes())
        target.chmod(source.stat().st_mode & 0o777)
        written.append(target)

    checksum = output_dir / f"{stem}.sha256"
    checksum.write_text(
        "".join(
            f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n"
            for path in written
        ),
        encoding="utf-8",
    )
    for path in (*written, checksum):
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
