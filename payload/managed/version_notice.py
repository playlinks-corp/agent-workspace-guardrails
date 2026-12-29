"""Tell a project that a newer version of this bundle exists.

One place on purpose: the session-start hook, the lint, `maintain.py`, and the
installer all ask here, so they never disagree about what is newer.

What is known lives in one small cache in the user's cache folder, never in the
project: the highest version an installer on this machine installed, and per
source the newest released version. A cache that is missing or broken means
"nothing known". Only version numbers parsed by `parse` reach any printed text.

Run as a script with a source URL, it looks that source up if a lookup is due.
The session-start hook starts it that way and does not wait for it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import time

from record_budget import OK, SKIPPED, WARNING, Check


LOCK = "agent-guardrails.lock.json"
OFF_SWITCH = "AGENT_GUARDRAILS_NO_UPDATE_CHECK"
CHECK_SECONDS = 24 * 60 * 60
RETRY_SECONDS = 60 * 60
LOOKUP_SECONDS = 20

LABEL = "guardrails version"
OFF_REASON = f"{OFF_SWITCH} or CI is set"

Version = tuple[int, int, int]
# ASCII digits, and few of them: the text of a notice has to stay short.
VERSION = re.compile(r"v?([0-9]{1,6})\.([0-9]{1,6})\.([0-9]{1,6})")


@dataclass(frozen=True)
class Pin:
    """What a project's lock says about the bundle."""

    version: Version
    source: str
    skip: Version | None


def is_off() -> bool:
    return os.environ.get(OFF_SWITCH, "") not in ("", "0") or bool(
        os.environ.get("CI")
    )


def parse(text: object) -> Version | None:
    match = VERSION.fullmatch(text) if isinstance(text, str) else None
    if match is None:
        return None
    major, minor, patch = match.groups()
    return int(major), int(minor), int(patch)


def show(version: Version) -> str:
    return ".".join(str(part) for part in version)


def is_https(source: str) -> bool:
    return source.startswith("https://") and re.search(r"[\s\x00-\x1f]", source) is None


def load(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return value if isinstance(value, dict) else {}


def read_pin(project: Path) -> Pin | None:
    lock = load(project / LOCK)
    version, source = parse(lock.get("version")), lock.get("source")
    if version is None or not isinstance(source, str):
        return None
    return Pin(version, source, parse(lock.get("skipVersion")))


# ---- the cache ---------------------------------------------------------------


def cache_path() -> Path | None:
    variable = "LOCALAPPDATA" if os.name == "nt" else "XDG_CACHE_HOME"
    folder = Path(os.environ.get(variable, ""))
    # The XDG specification ignores a relative path, and following one could
    # put the cache inside the project.
    if not folder.is_absolute():
        try:
            home = Path.home()
        except RuntimeError:
            return None
        folder = home / ("AppData/Local" if os.name == "nt" else ".cache")
        if not folder.is_absolute():
            return None
    return folder / "agent-workspace-guardrails" / "versions.json"


def load_cache() -> dict:
    path = cache_path()
    return load(path) if path else {}


def source_entry(cache: dict, source: str) -> dict:
    sources = cache.get("sources")
    entry = sources.get(source) if isinstance(sources, dict) else None
    return entry if isinstance(entry, dict) else {}


def update_cache(change: Callable[[dict], None]) -> bool:
    """Apply a change to the cache as it is now, and say whether that worked.

    Projects on different bundle versions share the file, so keys this version
    does not know are kept.
    """
    path = cache_path()
    if path is None:
        return False
    cache = load(path)
    change(cache)
    temporary = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(dir=path.parent, prefix=".versions-")
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(cache, indent=2, sort_keys=True) + "\n")
        os.replace(temporary, path)
    except OSError:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        return False
    return True


def update_source(source: str, **values: object) -> bool:
    """Set values in one source's entry; None removes a key."""

    def change(cache: dict) -> None:
        entry = {**source_entry(cache, source), **values}
        if not isinstance(cache.get("sources"), dict):
            cache["sources"] = {}
        cache["sources"][source] = {
            key: value for key, value in entry.items() if value is not None
        }

    return update_cache(change)


def record_installed(text: str) -> None:
    """Raise the highest version installed on this machine, never lower it."""
    version = parse(text)
    if version is None or is_off():
        return
    known = parse(load_cache().get("highestInstalled"))
    if known is None or version > known:
        update_cache(lambda cache: cache.update(highestInstalled=show(version)))


# ---- the lookup ----------------------------------------------------------------


def newest_release(listing: str) -> Version | None:
    """Return the highest vX.Y.Z tag in the output of `git ls-remote`."""
    prefix = "refs/tags/"
    names = [line.partition("\t")[2] for line in listing.split("\n")]
    versions = [
        parse(name.removeprefix(prefix))
        for name in names
        if name.startswith(prefix + "v")
    ]
    return max((version for version in versions if version), default=None)


def stop(process: subprocess.Popen) -> None:
    """Kill git together with the transport helper it started."""
    if os.name == "nt":
        process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait()


def list_tags(source: str) -> str | None:
    """Ask an https source for its tags; None when that fails.

    Nothing here may ask the user for anything: no prompt, no askpass window,
    no SSH. A user's git configuration may rewrite https URLs to SSH, which
    could want a hardware key touch. Mapping the source onto itself outranks
    such a rule, and the allowed protocol stops whatever still gets past it.
    """
    environment = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_ASKPASS": "",
        "GCM_INTERACTIVE": "never",
        "GIT_ALLOW_PROTOCOL": "https",
    }
    command = ["git", "-c", f"url.{source}.insteadOf={source}"]
    command += ["ls-remote", "--tags", "--refs", "--", source]
    # A file rather than a pipe: a helper that outlives git cannot keep it open.
    with tempfile.TemporaryFile() as output:
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.DEVNULL,
                env=environment,
                # Outside every repository, so no project's git config applies.
                cwd=Path(__file__).resolve().anchor,
                start_new_session=os.name != "nt",
            )
        except OSError:
            return None
        try:
            code = process.wait(LOOKUP_SECONDS)
        except subprocess.TimeoutExpired:
            stop(process)
            return None
        except BaseException:
            stop(process)
            raise
        output.seek(0)
        return output.read().decode("utf-8", "replace") if code == 0 else None


def look_up(source: str) -> tuple[bool, Version | None]:
    """Look an https source up now and cache what it answers.

    Returns whether it answered, and its newest release.
    """
    listing = list_tags(source)
    if listing is None:
        return False, None
    newest = newest_release(listing)
    update_source(
        source,
        checkedAt=int(time.time()),
        latest=show(newest) if newest else None,
    )
    return True, newest


def is_recent(moment: object, seconds: int) -> bool:
    """A moment in the future means a changed clock, so it does not count."""
    return type(moment) is int and 0 <= int(time.time()) - moment < seconds


def lookup_due(source: str, cache: dict) -> bool:
    entry = source_entry(cache, source)
    return (
        is_https(source)
        and not is_recent(entry.get("checkedAt"), CHECK_SECONDS)
        and not is_recent(entry.get("attemptedAt"), RETRY_SECONDS)
    )


def look_up_if_due(source: str) -> None:
    """The detached process: other sessions may have started one as well."""
    if is_off() or not lookup_due(source, load_cache()):
        return
    # Without a cache to write to, every session would look the source up.
    if update_source(source, attemptedAt=int(time.time())):
        look_up(source)


def start_lookup(source: str) -> None:
    """Look the source up in a process that outlives this one."""
    options: dict = {"start_new_session": True}
    if os.name == "nt":
        # A hidden console rather than none, or git would open a visible one.
        options = {
            "creationflags": subprocess.CREATE_NO_WINDOW
            | subprocess.CREATE_NEW_PROCESS_GROUP
        }
    here = Path(__file__).resolve()
    subprocess.Popen(
        # -B: no __pycache__ in the consumer's tracked tree.
        [sys.executable, "-B", str(here), source],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        cwd=here.anchor,
        **options,
    )


# ---- what a project is told ------------------------------------------------------


def newest_known(pin: Pin, cache: dict) -> Version | None:
    known = (
        parse(cache.get("highestInstalled")),
        parse(source_entry(cache, pin.source).get("latest")),
    )
    return max((version for version in known if version), default=None)


def notice(pin: Pin, newest: Version | None) -> str:
    """Return the notice, or "" when the project is up to date or skips it."""
    if newest is None or newest <= pin.version or (pin.skip and newest <= pin.skip):
        return ""
    return (
        f"Guardrails {show(newest)} is available; this project pins "
        f"{show(pin.version)}. Review its CHANGELOG entry and update when it fits "
        f"this repository, or record skipVersion in {LOCK} to dismiss it. Leave it "
        "while another session's uncommitted records are in the tree."
    )


def session_notice(project: Path, source: str, room: int) -> str:
    """Return the line the session-start hook appends, or "".

    `source` is the session source. The line is left out, never cut, when it is
    longer than `room`. A stale cache starts a lookup for the next session.
    """
    if source not in ("startup", "clear") or is_off():
        return ""
    pin = read_pin(project)
    if pin is None:
        return ""
    cache = load_cache()
    if lookup_due(pin.source, cache):
        try:
            start_lookup(pin.source)
        except OSError:
            pass
    text = notice(pin, newest_known(pin, cache))
    line = f"\n- {text}" if text else ""
    return line if len(line) <= room else ""


def version_check(project: Path) -> Check:
    """The pinned version against the newest one known, without a lookup."""
    if is_off():
        return Check(LABEL, f"not checked: {OFF_REASON}", "-", SKIPPED)
    pin = read_pin(project)
    if pin is None:
        return Check(LABEL, f"no version and source in {LOCK}", "-", SKIPPED)
    pinned = show(pin.version)
    newest = newest_known(pin, load_cache())
    if newest is None:
        return Check(LABEL, f"{pinned}, no newer one looked up yet", "-", SKIPPED)
    limit = f"newest known {show(newest)}"
    text = notice(pin, newest)
    if text:
        return Check(LABEL, pinned, limit, WARNING, (text,))
    skipped = newest > pin.version
    return Check(LABEL, f"{pinned}, newer one skipped" if skipped else pinned, limit, OK)


def latest_report(project: Path) -> str:
    """Look the project's source up now, and say what it has."""
    if is_off():
        return f"nothing looked up: {OFF_REASON}"
    pin = read_pin(project)
    if pin is None:
        return f"nothing looked up: no version and source in {LOCK}"
    pinned = f"this project pins {show(pin.version)}"
    if not is_https(pin.source):
        return (
            "nothing looked up: the source in the lock is not an https:// URL, and "
            f"SSH is not used for this; {pinned}"
        )
    update_source(pin.source, attemptedAt=int(time.time()))
    answered, newest = look_up(pin.source)
    if not answered:
        return f"the source could not be looked up; {pinned}"
    if newest is None:
        return f"the source has no vX.Y.Z release tag; {pinned}"
    return f"newest release {show(newest)}; {pinned}"


if __name__ == "__main__":
    look_up_if_due(sys.argv[1])
