#!/usr/bin/env python3
"""Publish release assets to the GitLab package registry and link a release.

Release-page uploads are only reachable from a browser session, so machine
downloads of them return 404. Assets go to the generic package registry
instead, and the release links to those URLs.

Runs from CI (`CI_JOB_TOKEN`) or from a maintainer's machine
(`AGENT_GUARDRAILS_TOKEN` / `GITLAB_TOKEN`, or an authenticated `glab`), so
publishing never depends on a runner being available.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request


ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "agent-workspace-guardrails"
# Maintainer-only script; the private host stays out of this public file and
# comes from CI variables or the environment instead.
DEFAULT_API = os.environ.get("AGENT_GUARDRAILS_GITLAB_API", "")
DEFAULT_PROJECT_ID = os.environ.get("AGENT_GUARDRAILS_GITLAB_PROJECT_ID", "")


class PublishError(RuntimeError):
    """User-actionable publishing failure."""


def token_header() -> dict[str, str]:
    """Resolve API credentials, or fall back to an authenticated `glab`.

    Returning an empty mapping selects the `glab api` transport, which reuses
    the maintainer's existing login instead of asking for a raw token.
    """
    job_token = os.environ.get("CI_JOB_TOKEN")
    if job_token:
        return {"JOB-TOKEN": job_token}
    for name in ("AGENT_GUARDRAILS_TOKEN", "GITLAB_TOKEN"):
        value = os.environ.get(name)
        if value:
            return {"PRIVATE-TOKEN": value}
    if shutil.which("glab"):
        print("no token in the environment; using the authenticated glab CLI")
        return {}
    raise PublishError(
        "set CI_JOB_TOKEN, AGENT_GUARDRAILS_TOKEN, or GITLAB_TOKEN, "
        "or authenticate the glab CLI, to publish"
    )


def glab_request(
    url: str,
    method: str,
    data: bytes | None,
    content_type: str | None = None,
) -> tuple[int, bytes]:
    endpoint = url.split("/api/v4/", 1)[-1]
    command = ["glab", "api", "--method", method, endpoint]
    body = None
    if data is not None:
        body = tempfile.NamedTemporaryFile(delete=False)
        body.write(data)
        body.close()
        command += ["--input", body.name]
        # glab sends --input bodies without a media type, and the releases API
        # answers 415 for that. Name it explicitly.
        command += ["--header", f"Content-Type: {content_type or 'application/json'}"]
    try:
        completed = subprocess.run(
            command, cwd=ROOT, check=False, capture_output=True
        )
    finally:
        if body is not None:
            os.unlink(body.name)
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", "replace").strip()
        # glab exits non-zero on any HTTP error and prints "HTTP <code>";
        # recover the status so callers can branch on it.
        found = re.search(r"HTTP (\d{3})", detail)
        return (int(found.group(1)) if found else 400), detail.encode("utf-8")
    return 200, completed.stdout


def request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    data: bytes | None = None,
    content_type: str | None = None,
) -> tuple[int, bytes]:
    if not headers:
        return glab_request(url, method, data, content_type)
    message = urllib.request.Request(url, method=method, data=data)
    for key, value in headers.items():
        message.add_header(key, value)
    if content_type:
        message.add_header("Content-Type", content_type)
    try:
        with urllib.request.urlopen(message) as response:
            return response.status, response.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except urllib.error.URLError as error:
        raise PublishError(f"{method} {url} failed: {error.reason}") from error


def changelog_section(version: str) -> str:
    lines = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").splitlines()
    heading = f"## {version} "
    collected: list[str] = []
    for line in lines:
        if collected and line.startswith("## "):
            break
        if line.startswith(heading) or line.strip() == f"## {version}":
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


def package_url(api: str, project_id: str, version: str, name: str) -> str:
    return (
        f"{api}/projects/{urllib.parse.quote(project_id, safe='')}"
        f"/packages/generic/{PACKAGE}/{version}/{urllib.parse.quote(name)}"
    )


def upload(api: str, project_id: str, version: str, path: Path, headers: dict) -> str:
    url = package_url(api, project_id, version, path.name)
    status, body = request(
        url,
        method="PUT",
        headers=headers,
        data=path.read_bytes(),
        content_type="application/octet-stream",
    )
    if status not in (200, 201):
        raise PublishError(
            f"upload of {path.name} failed with HTTP {status}: {body[:400]!r}"
        )
    print(f"uploaded {path.name} ({path.stat().st_size} bytes)")
    return url


def create_release(
    api: str,
    project_id: str,
    version: str,
    links: list[tuple[str, str]],
    headers: dict,
) -> None:
    encoded = urllib.parse.quote(project_id, safe="")
    payload = {
        "tag_name": f"v{version}",
        "name": f"Agent Workspace Guardrails v{version}",
        "description": changelog_section(version),
        "assets": {
            "links": [
                {"name": name, "url": url, "link_type": "package"}
                for name, url in links
            ]
        },
    }
    status, body = request(
        f"{api}/projects/{encoded}/releases",
        method="POST",
        headers=headers,
        data=json.dumps(payload).encode("utf-8"),
        content_type="application/json",
    )
    if status in (200, 201):
        print(f"created release v{version} with {len(links)} asset links")
        return
    if status != 409:
        raise PublishError(f"release creation failed with HTTP {status}: {body[:400]!r}")

    print(f"release v{version} exists; adding any missing asset links")
    tag = urllib.parse.quote(f"v{version}", safe="")
    status, body = request(
        f"{api}/projects/{encoded}/releases/{tag}", headers=headers
    )
    if status != 200:
        raise PublishError(f"cannot read release v{version}: HTTP {status}")
    existing = {
        link.get("name")
        for link in json.loads(body).get("assets", {}).get("links", [])
    }
    for name, url in links:
        if name in existing:
            continue
        status, body = request(
            f"{api}/projects/{encoded}/releases/{tag}/assets/links",
            method="POST",
            headers=headers,
            data=json.dumps(
                {"name": name, "url": url, "link_type": "package"}
            ).encode("utf-8"),
            content_type="application/json",
        )
        if status not in (200, 201):
            raise PublishError(
                f"cannot link {name}: HTTP {status}: {body[:200]!r}"
            )
        print(f"linked {name}")


def verify_downloads(
    api: str, project_id: str, version: str, paths: list[Path], headers: dict
) -> None:
    for path in paths:
        url = package_url(api, project_id, version, path.name)
        status, body = request(url, headers=headers)
        if status != 200:
            raise PublishError(
                f"published asset {path.name} is not downloadable: HTTP {status}"
            )
        if body != path.read_bytes():
            raise PublishError(f"published asset {path.name} differs from dist copy")
        print(f"download OK {path.name}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--version")
    parser.add_argument("--dist", default="dist")
    parser.add_argument(
        "--api-url", default=os.environ.get("CI_API_V4_URL") or DEFAULT_API
    )
    parser.add_argument(
        "--project-id",
        default=os.environ.get("CI_PROJECT_ID") or DEFAULT_PROJECT_ID,
    )
    parser.add_argument(
        "--skip-release",
        action="store_true",
        help="upload assets to the registry without touching the release",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="only check that already-published assets download intact",
    )
    args = parser.parse_args()

    try:
        version = args.version or (
            ROOT / "VERSION"
        ).read_text(encoding="utf-8").strip()
        version = version.lstrip("v")
        dist = (ROOT / args.dist).resolve() if not Path(args.dist).is_absolute() else Path(args.dist)
        if not args.api_url or not args.project_id:
            raise PublishError(
                "set AGENT_GUARDRAILS_GITLAB_API and "
                "AGENT_GUARDRAILS_GITLAB_PROJECT_ID (or pass --api-url and "
                "--project-id); this public file carries no private host"
            )
        paths = assets(dist, version)
        headers = token_header()
        api = args.api_url.rstrip("/")

        if args.verify_only:
            verify_downloads(api, args.project_id, version, paths, headers)
            return 0

        links = [
            (path.name, upload(api, args.project_id, version, path, headers))
            for path in paths
        ]
        if not args.skip_release:
            create_release(api, args.project_id, version, links, headers)
        verify_downloads(api, args.project_id, version, paths, headers)
        print(f"publish: OK (v{version})")
        return 0
    except PublishError as exc:
        print(f"publish: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
