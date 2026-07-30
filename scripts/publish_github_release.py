#!/usr/bin/env python3
"""Publish the release assets to the GitHub public mirror.

The GitLab mirror copies branches and tags but not releases, so the public
release is created separately. GitHub release assets are downloadable without
authentication, which is what makes the public one-liner install work with no
token at all.

Needs a token with `public_repo` scope in GH_TOKEN or GITHUB_TOKEN.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "agent-workspace-guardrails"
DEFAULT_REPO = "playlinks-corp/agent-workspace-guardrails"
API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"


class PublishError(RuntimeError):
    """User-actionable publishing failure."""


def token() -> str:
    for name in ("GH_TOKEN", "GITHUB_TOKEN"):
        value = os.environ.get(name)
        if value:
            return value
    raise PublishError(
        "set GH_TOKEN (or GITHUB_TOKEN) with public_repo scope to publish"
    )


def request(
    url: str,
    *,
    method: str = "GET",
    data: bytes | None = None,
    content_type: str | None = None,
) -> tuple[int, bytes]:
    message = urllib.request.Request(url, method=method, data=data)
    message.add_header("Authorization", f"Bearer {token()}")
    message.add_header("Accept", "application/vnd.github+json")
    message.add_header("X-GitHub-Api-Version", "2022-11-28")
    if content_type:
        message.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(message) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except urllib.error.URLError as error:
        raise PublishError(f"{method} {url} failed: {error.reason}") from error


def download(url: str) -> bytes:
    """Fetch an asset the way a user would: no credentials at all."""
    try:
        with urllib.request.urlopen(
            urllib.request.Request(url, headers={"Accept": "application/octet-stream"})
        ) as response:
            return response.read()
    except urllib.error.HTTPError as error:
        raise PublishError(
            f"anonymous download of {url} failed with HTTP {error.code}"
        ) from error


def changelog_section(version: str) -> str:
    lines = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    collected: list[str] = []
    for line in lines:
        if collected and line.startswith("## "):
            break
        if line.startswith(f"## {version} ") or line.strip() == f"## {version}":
            collected.append(line)
        elif collected:
            collected.append(line)
    if not collected:
        raise PublishError(f"CHANGELOG.md has no section for {version}")
    return "\n".join(collected).strip() + "\n"


def assets(dist: Path, version: str) -> list[Path]:
    stem = f"{PACKAGE}-{version}"
    names = (
        f"{stem}.tar.gz",
        f"{stem}.pyz",
        f"{stem}.sha256",
        "install.sh",
        "install.ps1",
    )
    found = []
    for name in names:
        path = dist / name
        if not path.is_file():
            raise PublishError(f"missing release asset: {path}")
        found.append(path)
    return found


def find_or_create_release(repo: str, version: str) -> dict:
    tag = f"v{version}"
    status, body = request(f"{API}/repos/{repo}/releases/tags/{tag}")
    if status == 200:
        print(f"release {tag} already exists")
        return json.loads(body)
    if status != 404:
        raise PublishError(f"cannot look up release {tag}: HTTP {status}")
    status, body = request(
        f"{API}/repos/{repo}/releases",
        method="POST",
        data=json.dumps(
            {
                "tag_name": tag,
                "name": f"Agent Workspace Guardrails {tag}",
                "body": changelog_section(version),
                "draft": False,
                "prerelease": False,
            }
        ).encode("utf-8"),
        content_type="application/json",
    )
    if status not in (200, 201):
        raise PublishError(f"release creation failed with HTTP {status}: {body[:400]!r}")
    print(f"created release {tag}")
    return json.loads(body)


def upload(release: dict, path: Path, replace: bool) -> str:
    existing = {
        asset["name"]: asset for asset in release.get("assets", [])
    }
    if path.name in existing:
        if not replace:
            print(f"kept existing asset {path.name}")
            return existing[path.name]["browser_download_url"]
        status, _ = request(
            existing[path.name]["url"].replace(
                f"{API}/repos", f"{API}/repos"
            ),
            method="DELETE",
        )
        if status not in (204, 200):
            raise PublishError(f"cannot replace {path.name}: HTTP {status}")

    upload_url = release["upload_url"].split("{", 1)[0]
    query = urllib.parse.urlencode({"name": path.name})
    status, body = request(
        f"{upload_url}?{query}",
        method="POST",
        data=path.read_bytes(),
        content_type=mimetypes.guess_type(path.name)[0]
        or "application/octet-stream",
    )
    if status not in (200, 201):
        raise PublishError(
            f"upload of {path.name} failed with HTTP {status}: {body[:400]!r}"
        )
    print(f"uploaded {path.name} ({path.stat().st_size} bytes)")
    return json.loads(body)["browser_download_url"]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version")
    parser.add_argument("--dist", default="dist")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPO") or DEFAULT_REPO)
    parser.add_argument(
        "--replace-assets",
        action="store_true",
        help="delete and re-upload an asset that already exists",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="only check that published assets download anonymously and intact",
    )
    args = parser.parse_args()

    try:
        version = (
            args.version
            or (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        ).lstrip("v")
        dist = Path(args.dist)
        if not dist.is_absolute():
            dist = (ROOT / dist).resolve()
        paths = assets(dist, version)
        release = find_or_create_release(args.repo, version)

        if not args.verify_only:
            for path in paths:
                upload(release, path, args.replace_assets)
            status, body = request(
                f"{API}/repos/{args.repo}/releases/tags/v{version}"
            )
            if status != 200:
                raise PublishError(f"cannot re-read release: HTTP {status}")
            release = json.loads(body)

        published = {asset["name"]: asset for asset in release.get("assets", [])}
        for path in paths:
            asset = published.get(path.name)
            if asset is None:
                raise PublishError(f"{path.name} is not attached to the release")
            data = download(asset["browser_download_url"])
            if data != path.read_bytes():
                raise PublishError(f"published {path.name} differs from dist copy")
            print(f"anonymous download OK {path.name}")

        print(f"github publish: OK (v{version} → {args.repo})")
        return 0
    except PublishError as exc:
        print(f"github publish: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
