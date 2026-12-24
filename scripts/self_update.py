#!/usr/bin/env python3
"""Keep an installed FinDet up to date with published, signed releases.

The owner chooses once: automatic, notify or off. Before a choice nothing is checked. An update is installed only when its
description carries a valid signature by a key in this copy, the archive matches that description, and the installed files
are unchanged. The package's own installer then tests the new copy, swaps it in and keeps the old one for `undo`.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import stat
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from hashlib import sha256
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple
from zipfile import BadZipFile, ZipFile

from case_manager import CaseError, dir_lock
from finmath import FinDataError, configured_workspace, workspace_write_path
from security_guard import _WINDOWS_RESERVED_NAMES, INSTALL_RECEIPT, verify_snapshot
from skill_package import parse_semver, read_skill_metadata
from update_transport import UpdateTransportError, download

Row = dict[str, Any]
Fetch = Callable[..., bytes]

SKILL_DIR = Path(__file__).resolve().parent.parent
# Public halves of the release signing keys, as 'ssh-ed25519 AAAA...'. A copy without a key never looks for updates.
# To change the key, publish one release signed with the old key that lists both.
RELEASE_KEYS: tuple[str, ...] = ()
SIGNATURE_NAME = "findet-release"
MANIFEST = "findet-release.json"
MODES = ("automatic", "notify", "off")
MANIFEST_LIMIT = 64 * 1024
ARCHIVE_LIMIT = 20 * 1024 * 1024
UNPACKED_LIMIT = 80 * 1024 * 1024
DAY = 24 * 3600
RETRY = 4 * 3600
# Another chat may still be using the files of the old version.
QUIET = 3 * 3600


class UpdateError(RuntimeError):
    """The update was refused. The installed version stays as it is."""


class Release(NamedTuple):
    version: str
    revision: str
    archive: str
    sha256: str
    size: int
    python: tuple[str, str]
    needs_approval: str
    changes: tuple[str, ...]


# ---- the owner's choice and the time of the last check ----

def settings_file() -> Path:
    return Path.home() / ".findet" / "updates.json"


def _load() -> Row:
    try:
        saved = json.loads(settings_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _save(saved: Row) -> None:
    path = settings_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(prefix=".updates-", dir=str(path.parent))
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(saved, stream, indent=1, sort_keys=True)
        os.replace(name, path)
    except OSError:
        Path(name).unlink(missing_ok=True)
        raise


def mode_chosen() -> str:
    mode = _load().get("mode")
    return mode if mode in MODES else ""


def _copy_state(saved: Row) -> Row:
    copies = saved.get("copies")
    state = copies.get(os.path.normcase(str(SKILL_DIR))) if isinstance(copies, dict) else None
    return dict(state) if isinstance(state, dict) else {}


def _remember(**changes: Any) -> None:
    saved = _load()
    listed = saved.get("copies")
    copies: Row = listed if isinstance(listed, dict) else {}
    state = {**_copy_state(saved), **changes}
    _save({**saved, "copies": {**copies, os.path.normcase(str(SKILL_DIR)): {k: v for k, v in state.items() if v is not None}}})


def _time(value: Any) -> float:
    # A clock that was once set wrong must not switch the checks off for years.
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value <= time.time() + 2 * DAY else 0.0


def choose(mode: str) -> Row:
    if mode not in MODES:
        raise UpdateError(f"Choose one of: {', '.join(MODES)}.")
    _save({**_load(), "mode": mode})
    return {"status": "saved", "mode": mode, "say": {
        "automatic": "FinDet will check once a day and install new versions by itself between reviews.",
        "notify": "FinDet will check once a day and tell you when there is a new version.",
        "off": "FinDet will stay on this version and will not check for new ones."}[mode]}


# ---- trust ----

def _ssh_keygen() -> Path:
    """The signature tool that comes with Windows, macOS and Linux. The places are fixed, because the search path or a changed setting can lead to another program."""
    windows = [Path(r"C:\Windows\System32\OpenSSH\ssh-keygen.exe"), Path(r"C:\Program Files\Git\usr\bin\ssh-keygen.exe")]
    for path in windows if os.name == "nt" else [Path("/usr/bin/ssh-keygen"), Path("/bin/ssh-keygen")]:
        if path.is_file():
            return path
    raise UpdateError("This computer has no ssh-keygen, which checks that an update really comes from FinDet.")


def check_signature(data: bytes, signature: bytes) -> None:
    if not RELEASE_KEYS:
        raise UpdateError("This copy has no release key, so it cannot check an update.")
    with tempfile.TemporaryDirectory(prefix="findet-sig-") as folder:
        signers, signed = Path(folder) / "signers", Path(folder) / "signature"
        signers.write_text("".join(f'{SIGNATURE_NAME} namespaces="{SIGNATURE_NAME}" {key}\n' for key in RELEASE_KEYS), encoding="ascii", newline="\n")
        signed.write_bytes(signature)
        done = subprocess.run([str(_ssh_keygen()), "-Y", "verify", "-f", str(signers), "-I", SIGNATURE_NAME, "-n", SIGNATURE_NAME, "-s", str(signed)],
                              input=data, capture_output=True, timeout=30, cwd=folder)
    if done.returncode != 0:
        raise UpdateError("The update is not signed by FinDet's publisher.")


def read_release(data: bytes, signature: bytes) -> Release:
    """The release description, once its signature has been checked."""
    check_signature(data, signature)
    try:
        doc = json.loads(data)
        low, high = doc["python"]
        release = Release(str(doc["version"]), str(doc["revision"]), str(doc["archive"]), str(doc["sha256"]), int(doc["size"]), (str(low), str(high)),
                          str(doc.get("needs_approval") or ""), tuple(str(c) for c in doc.get("changes") or ()))
        good = doc["schema"] == 1 and doc["name"] == "findet"
    except (KeyError, TypeError, ValueError) as exc:
        raise UpdateError("This copy cannot read the description of the new release. Install it by hand.") from exc
    if (not good or not re.fullmatch(r"\d{1,4}\.\d{1,4}\.\d{1,4}", release.version) or not re.fullmatch(r"[0-9a-f]{40}", release.revision)
            or release.archive != f"findet-{release.version}.zip" or not re.fullmatch(r"[0-9a-f]{64}", release.sha256)
            or not 0 < release.size <= ARCHIVE_LIMIT or not all(re.fullmatch(r"\d\.\d{1,2}", v) for v in release.python)):
        raise UpdateError("This copy cannot read the description of the new release. Install it by hand.")
    return release


def unpack(archive: bytes, release: Release, folder: Path) -> Path:
    """Write the checked archive to an empty folder and confirm that it holds the version it claims."""
    if len(archive) != release.size or sha256(archive).hexdigest() != release.sha256:
        raise UpdateError("The download does not match the signed release.")
    with ZipFile(io.BytesIO(archive)) as package:
        members = [m for m in package.infolist() if not m.is_dir()]
        names = [m.filename for m in members]
        if len(members) > 2000 or len({n.casefold() for n in names}) != len(names) or sum(m.file_size for m in members) > UNPACKED_LIMIT:
            raise UpdateError("The update has an unexpected size.")
        for member in members:
            path = PurePosixPath(member.filename)
            if (path.parts[0] != "findet" or len(path.parts) < 2 or not re.fullmatch(r"[A-Za-z0-9_.\-/]+", member.filename)
                    or any(part in ("", ".", "..") or part.endswith(".") or part.split(".")[0].upper() in _WINDOWS_RESERVED_NAMES for part in member.filename.split("/")) or stat.S_ISLNK(member.external_attr >> 16)):
                raise UpdateError("The update holds a file outside its own folder.")
        for member in members:
            target = folder.joinpath(*PurePosixPath(member.filename).parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(package.read(member))
    unpacked = folder / "findet"
    found = read_skill_metadata(unpacked)
    if found["version_basis"] != "package" or (found["version"], found["source_revision"]) != (release.version, release.revision):
        raise UpdateError("The update does not hold the version it claims.")
    return unpacked


# ---- check and install ----

def _not_ours() -> str:
    """Why another tool, or a person, looks after this copy."""
    if SKILL_DIR.name != "findet" or (SKILL_DIR / ".git").exists():
        return "This is a development copy."
    if not (SKILL_DIR / INSTALL_RECEIPT).is_file():
        return "This copy was not made by FinDet's installer. Update it with the tool that installed it."
    if not RELEASE_KEYS:
        return "This copy has no release key yet, so it cannot check an update."
    return ""


def _installed() -> str:
    return read_skill_metadata(SKILL_DIR)["version"]


def _newer(release: Release) -> bool:
    new, old = parse_semver(release.version), parse_semver(_installed())
    return bool(new and old and new > old)


def _asks_first(release: Release) -> str:
    if release.needs_approval:
        return release.needs_approval
    new, old = parse_semver(release.version), parse_semver(_installed())
    return "It is a major new version." if new and old and new[0] != old[0] else ""


def _cannot_install(release: Release) -> str:
    low, high = (tuple(map(int, v.split("."))) for v in release.python)
    if not low <= sys.version_info[:2] <= high:
        return f"It needs Python {release.python[0]} to {release.python[1]}, and this computer uses {sys.version_info[0]}.{sys.version_info[1]}."
    if configured_workspace() is not None:
        return "FINDET_WORKSPACE is set, and FinDet does not change itself during saved work. Run the install command in a terminal where it is not set."
    if verify_snapshot(SKILL_DIR)["status"] != "matches_install_record":
        return "Files in the installed copy were changed since it was installed, and an update would replace them."
    return ""


def _put_back() -> None:
    """If the installer was stopped after it moved the old copy away, move that copy back."""
    kept = SKILL_DIR.parent / ".findet-rollback" / SKILL_DIR.name
    if SKILL_DIR.exists() or not (kept / "scripts" / "self_update.py").is_file():
        return
    if (kept / "SKILL.md.saved").is_file():
        os.rename(kept / "SKILL.md.saved", kept / "SKILL.md")
    os.rename(kept, SKILL_DIR)


def _run_installer(package: Path, *options: str) -> None:
    try:
        _start_installer(package, *options)
    finally:
        _put_back()


def _start_installer(package: Path, *options: str) -> None:
    folder = SKILL_DIR.parent
    done = subprocess.run([sys.executable, "-B", str(package / "scripts" / "install_skill.py"), "--target", "claude", "--claude-dir", str(folder), *options],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300, cwd=str(package.parent),
                          env={**os.environ, "PYTHONUTF8": "1"})
    if done.returncode != 0:
        try:
            detail = str(json.loads(done.stderr)["error"])
        except (ValueError, KeyError, TypeError):
            detail = (done.stderr or done.stdout).strip()[-300:]
        raise UpdateError(detail or "The installer stopped without a message.")


def _install(release: Release, fetch: Fetch) -> Row:
    before = _installed()
    archive = fetch(f"download/v{release.version}/{release.archive}", release.size, timeout=60)
    with tempfile.TemporaryDirectory(prefix="fd-", ignore_cleanup_errors=True) as folder:
        _run_installer(unpack(archive, release, Path(folder).resolve()), "--copy")
    if _installed() != release.version or verify_snapshot(SKILL_DIR)["status"] != "matches_install_record":
        _go_back()
        raise UpdateError("The new copy did not pass its last check, so the old one was put back.")
    return {"status": "updated", "from": before, "to": release.version, "changes": list(release.changes),
            "say": f"FinDet updated itself from {before} to {release.version}.",
            "next": "Read SKILL.md again from the start and use the new guides. Before you rely on saved work, follow references/upgrade-impact.md.",
            "undo": _command("undo")}


def _command(name: str) -> str:
    return f'python -B "{SKILL_DIR / "scripts" / "self_update.py"}" {name}'


def _nothing(why: str) -> Row:
    return {"status": "nothing_to_do", "why": why}


def _latest(fetch: Fetch) -> Release:
    # The two files can come from different releases while a new one is being published. Then the signature fails and the next check succeeds.
    return read_release(fetch(f"latest/download/{MANIFEST}", MANIFEST_LIMIT), fetch(f"latest/download/{MANIFEST}.sig", MANIFEST_LIMIT))


def _reason(exc: Exception) -> str:
    if getattr(exc, "code", None) == 404:
        return "No release has been published."
    if isinstance(exc, (UpdateError, CaseError, FinDataError)):
        return str(exc)
    if isinstance(exc, (UpdateTransportError, TimeoutError, ConnectionError)):
        return "GitHub could not be reached or the download failed."
    return f"The update step could not finish ({type(exc).__name__})."


_FAILURES = (UpdateError, UpdateTransportError, CaseError, FinDataError, BadZipFile, OSError, ValueError, RuntimeError, subprocess.SubprocessError)


def at_start(fetch: Fetch = download) -> Row:
    """The step at the start of a session. It never raises, so a problem with an update cannot stop the owner's work."""
    try:
        if why := _not_ours():
            return _nothing(why)
        mode, saving = mode_chosen(), configured_workspace() is None
        if not mode:
            asked = _load().get("asked", 0)
            if not saving or not isinstance(asked, int) or asked >= 2:
                return _nothing("The owner has not chosen how to handle updates.")
            _save({**_load(), "asked": asked + 1})
            return {"status": "not_chosen", "ask": "After your first answer, ask once: shall FinDet install new versions by itself, only tell you about them, or stay on this version?",
                    "then": _command("choose automatic|notify|off")}
        if mode == "off":
            return _nothing("The owner keeps this version.")
        if not saving:
            return _during_saved_work(mode, fetch)
        with dir_lock(settings_file().parent, timeout_sec=0.2):
            state, now = _copy_state(_load()), time.time()
            earlier = _time(state.get("last_session"))
            _remember(last_session=now)
            if _time(state.get("next_check")) > now and not state.get("waiting"):
                return _nothing("Checked in the last day.")
            return _check(mode, earlier, fetch, saving=True)
    except _FAILURES as exc:
        return _nothing(_reason(exc))


def _during_saved_work(mode: str, fetch: Fetch) -> Row:
    """With FINDET_WORKSPACE set nothing is written outside that folder, so the time of the check is kept inside it."""
    path = workspace_write_path(Path(str(configured_workspace())) / ".findet-memory" / "update-check.json")
    try:
        checked = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        checked = None
    if max(_time(checked), _time(_copy_state(_load()).get("next_check"))) > time.time():
        return _nothing("Checked in the last day.")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(time.time() + DAY), encoding="utf-8")
    return _check(mode, 0.0, fetch, saving=False)


def _check(mode: str, earlier_session: float, fetch: Fetch, *, saving: bool) -> Row:
    def note(**changes: Any) -> None:
        if saving:
            _remember(**changes)

    note(next_check=time.time() + RETRY)
    release = _latest(fetch)
    note(next_check=time.time() + DAY, waiting=None)
    if not _newer(release):
        return _nothing("This is the newest version.")
    if _copy_state(_load()).get("skip") == release.version:
        return _nothing(f"The owner went back from {release.version}.")
    found = {"version": release.version, "installed": _installed(), "changes": list(release.changes), "install": _command(f"install --version {release.version}")}
    if why := _cannot_install(release):
        return {"status": "available", **found, "say": f"FinDet {release.version} is available but was not installed. {why}"}
    if why := _asks_first(release):
        return {"status": "needs_approval", **found, "say": f"FinDet {release.version} is available. {why} Ask the owner before you install it."}
    if mode == "notify":
        return {"status": "available", **found, "say": f"FinDet {release.version} is available. Ask the owner whether to install it."}
    if time.time() - earlier_session < QUIET:
        note(waiting=release.version)
        return _nothing(f"FinDet {release.version} waits until no other session has started in the last three hours.")
    try:
        return _install(release, fetch)
    except _FAILURES as exc:
        return {"status": "failed", **found, "say": f"FinDet could not update to {release.version} and still uses {_installed()}. {_reason(exc)}"}


def install_now(version: str, fetch: Fetch = download) -> Row:
    """Install the newest release because the owner asked for it."""
    if why := _not_ours():
        raise UpdateError(why)
    with dir_lock(settings_file().parent, timeout_sec=2):
        release = _latest(fetch)
        if version and version != release.version:
            raise UpdateError(f"The newest release is {release.version}, not {version}. Ask the owner again.")
        if not _newer(release):
            return _nothing("This is the newest version.")
        if not version and (why := _asks_first(release)):
            raise UpdateError(f"{why} Ask the owner, then add --version {release.version}.")
        if why := _cannot_install(release):
            raise UpdateError(why)
        result = _install(release, fetch)
        _remember(skip=None, waiting=None, next_check=time.time() + DAY)
        return result


def undo() -> Row:
    """Go back to the version before the last update, and do not install the newer one again by itself."""
    if configured_workspace() is not None:
        raise UpdateError("Run this in a terminal where FINDET_WORKSPACE is not set.")
    with dir_lock(settings_file().parent, timeout_sec=2):
        left = _installed()
        _go_back()
        now = _installed()
        older, newer = parse_semver(now), parse_semver(left)
        _remember(skip=left if older and newer and newer > older else None, waiting=None)
    return {"status": "went_back", "from": left, "to": now, "say": f"FinDet went back from {left} to {now}. It will not install {left} again by itself.",
            "next": "Read SKILL.md again from the start."}


def _go_back() -> None:
    with tempfile.TemporaryDirectory(prefix="fd-", ignore_cleanup_errors=True) as folder:
        # The installer refuses to replace the folder that it runs from.
        tool = Path(folder).resolve() / "findet"
        for source in SKILL_DIR.rglob("*"):
            if source.is_file() and "__pycache__" not in source.parts:
                target = tool / source.relative_to(SKILL_DIR)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(source.read_bytes())
        _run_installer(tool, "--rollback")


def status() -> Row:
    state = _copy_state(_load())
    return {"status": "ok", "installed": _installed(), "mode": mode_chosen() or "not chosen", "waiting": state.get("waiting"), "stays_away_from": state.get("skip"),
            "note": _not_ours() or "Updates come only from signed FinDet releases."}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Keep an installed FinDet up to date with published, signed releases.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("start", help="Run once when a session starts. Checks at most once a day and follows the owner's choice.")
    commands.add_parser("choose", help="Save the owner's choice.").add_argument("mode", choices=MODES)
    commands.add_parser("install", help="Install the newest release now, after the owner agreed.").add_argument("--version", default="", help="The version the owner agreed to.")
    commands.add_parser("undo", help="Go back to the version before the last update.")
    commands.add_parser("status", help="Show the installed version and the owner's choice.")
    args = parser.parse_args(argv)
    try:
        result = (at_start() if args.command == "start" else choose(args.mode) if args.command == "choose" else install_now(args.version) if args.command == "install"
                  else undo() if args.command == "undo" else status())
    except _FAILURES as exc:
        print(json.dumps({"status": "refused", "say": _reason(exc)}, ensure_ascii=False, indent=1))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
