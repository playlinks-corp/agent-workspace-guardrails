#!/usr/bin/env python3
"""Run the installer out of a self-extracting release archive.

The installer resolves its distribution root from its own location, so a
zipapp cannot import it in place. Extract the whole archive to a temporary
directory, restore the Unix modes the packager recorded, and hand the real
argument vector to the extracted `installer/guardrails.py`.
"""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import zipfile


def archive_path() -> Path:
    for candidate in (sys.path[0], Path(__file__).resolve().parent):
        path = Path(candidate)
        if path.is_file() and zipfile.is_zipfile(path):
            return path
    raise SystemExit("guardrails: cannot locate the release archive to extract")


def extract(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as bundle:
        for info in bundle.infolist():
            if info.is_dir():
                continue
            target = destination / info.filename
            if not target.resolve().is_relative_to(destination):
                raise SystemExit(f"guardrails: unsafe archive member {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(info) as source, target.open("wb") as sink:
                shutil.copyfileobj(source, sink)
            mode = (info.external_attr >> 16) & 0o777
            if mode:
                target.chmod(mode)


def main() -> int:
    archive = archive_path()
    temp = Path(tempfile.mkdtemp(prefix="agent-workspace-guardrails-")).resolve()
    try:
        extract(archive, temp)
        installer = temp / "installer" / "guardrails.py"
        if not installer.is_file():
            raise SystemExit(
                "guardrails: release archive is missing installer/guardrails.py"
            )
        return subprocess.run(
            [sys.executable, str(installer), *sys.argv[1:]],
            check=False,
        ).returncode
    finally:
        shutil.rmtree(temp, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
