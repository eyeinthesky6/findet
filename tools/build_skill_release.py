"""Build a versioned FinDet Agent Skills archive from a Git revision."""

from __future__ import annotations

import argparse
import ast
import hashlib
import io
import os
import re
import stat
import subprocess
import sys
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from skill_package import (  # noqa: E402
    PACKAGED_README_SOURCE as _PACKAGED_README_SOURCE,
    RELEASE_DOCS as RELEASE_DOCS,
    RELEASE_FILES as RELEASE_FILES,
    RUNTIME_PATTERNS as RUNTIME_PATTERNS,
    link_development_notes,
    runtime_names,
)

VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-rc\.[1-9]\d*)?", re.ASCII)

UPGRADE_IMPACT = "references/upgrade-impact.md"


def changelog_releases(text: str) -> set[str]:
    """Release versions named in the upgrade-impact JSON entries."""
    import json as _json

    match = re.search(r"```json\n(.*?)```", text, re.S)
    if not match:
        raise ValueError(f"{UPGRADE_IMPACT} has no machine-readable JSON block.")
    entries = _json.loads(match.group(1))
    if not isinstance(entries, list):
        raise ValueError(f"{UPGRADE_IMPACT} JSON block must be a list of entries.")
    return {str(e.get("release")) for e in entries if isinstance(e, dict) and e.get("release")}


def _version_key(version: str) -> tuple[int, int, int, int]:
    m = re.fullmatch(r"(\d+)\.(\d+)\.(\d+)(?:-rc\.(\d+))?", version)
    if not m:
        return (0, 0, 0, 0)
    major, minor, patch, rc = m.groups()
    return (int(major), int(minor), int(patch), int(rc) if rc else 999)


# First release built under the changelog gate. Earlier versions (including
# historical rebuilds and test fixtures) predate references/upgrade-impact.md.
_CHANGELOG_GATE_MIN = (1, 6, 0, 6)


def require_changelog_entry(files: dict[str, bytes], version: str) -> None:
    """Fail the release build unless the changelog was updated for this version.

    Set FINDET_SKIP_CHANGELOG_GATE=1 only for an emergency rebuild of an
    already-released version; the gap must be recorded afterwards.
    """
    if os.environ.get("FINDET_SKIP_CHANGELOG_GATE") == "1":
        return
    if _version_key(version) < _CHANGELOG_GATE_MIN:
        return
    raw = files.get(UPGRADE_IMPACT)
    if raw is None:
        raise ValueError(f"Release is missing {UPGRADE_IMPACT}; agents would have no upgrade instructions.")
    if version not in changelog_releases(raw.decode("utf-8")):
        raise ValueError(
            f"No {UPGRADE_IMPACT} entry for release {version}. "
            "Append entries describing this release's changes (redo/verify, in order) before building.")


def git(*args: str) -> bytes:
    # Windows may drop native empty variables after a Python environment restore.
    # Git needs empty values in GIT_CONFIG_VALUE_* to keep its overrides valid.
    return subprocess.check_output(["git", *args], cwd=ROOT, env=os.environ.copy())




def _revision_docs(source: bytes) -> set[str]:
    """Older installers require their own guides. Read literals without importing the revision."""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "RELEASE_DOCS" for t in node.targets):
            if not isinstance(node.value, (ast.Tuple, ast.List)):
                break
            names = set()
            for entry in node.value.elts:
                if (not isinstance(entry, ast.Constant) or not isinstance(entry.value, str)
                        or not re.fullmatch(r"docs/[A-Za-z0-9][A-Za-z0-9_.-]*\.md", entry.value)):
                    raise ValueError("Invalid release guide path.")
                names.add(entry.value)
            return names
    raise ValueError("Expected a literal list of required release guides.")


def release_files(commit: str, version: str) -> dict[str, bytes]:
    commit = git("rev-parse", "--verify", "--end-of-options", f"{commit}^{{commit}}").decode("ascii").strip()
    tracked = git("ls-tree", "-rz", "--name-only", commit).decode("utf-8").split("\0")
    paths = runtime_names(tracked)
    if "scripts/skill_package.py" in tracked:
        required = _revision_docs(git("show", f"{commit}:scripts/skill_package.py"))
        if not required.issubset(tracked):
            raise ValueError("Missing guides required by the selected installer.")
        paths = sorted(set(paths) | required)
    files: dict[str, bytes] = {}
    # Archive on Windows without applying the checkout's line-ending conversion.
    archive_bytes = git("-c", "core.autocrlf=false", "-c", "core.eol=lf", "archive", "--format=zip", commit, "--", *paths)
    with ZipFile(io.BytesIO(archive_bytes)) as source:
        for member in source.infolist():
            if member.is_dir():
                continue
            if member.filename not in paths or stat.S_ISLNK(member.external_attr >> 16):
                raise ValueError(f"Invalid release entry: {member.filename}")
            files[member.filename] = source.read(member)
    if set(files) != set(paths):
        raise ValueError("Git archive omitted one or more release files.")

    link_development_notes(files, tracked, commit)
    require_changelog_entry(files, version)

    opening, frontmatter, body = files["SKILL.md"].decode("utf-8").split("---\n", 2)
    if opening or not re.search(r"^name: findet$", frontmatter, re.MULTILINE) or "metadata:" in frontmatter:
        raise ValueError("Expected FinDet skill frontmatter without release metadata.")
    files["SKILL.md"] = (
        f'---\n{frontmatter}metadata:\n  version: "{version}"\n  source-revision: "{commit}"\n---\n{body}'
    ).encode()
    files["README.md"] = files[_PACKAGED_README_SOURCE]
    return files


def release_manifest(version: str, commit: str, archive_name: str, archive: bytes, needs_approval: str = "") -> bytes:
    """What an installed copy reads to decide on an update."""
    import json as _json

    notes = _json.loads(re.search(r"```json\n(.*?)```", git("show", f"{commit}:{UPGRADE_IMPACT}").decode("utf-8"), re.S)[1])  # type: ignore[index]
    changes = [str(e["change"]) for e in notes if e.get("release") == version]
    return (_json.dumps({
        "schema": 1, "name": "findet", "version": version, "revision": commit, "archive": archive_name,
        "sha256": hashlib.sha256(archive).hexdigest(), "size": len(archive), "python": ["3.11", "3.13"],
        "needs_approval": needs_approval, "changes": changes[:10],
    }, ensure_ascii=False, indent=1, sort_keys=True) + "\n").encode()


def skill_archive(version: str, ref: str) -> bytes:
    if not VERSION.fullmatch(version):
        raise ValueError("Use a version like 1.0.0 or 1.0.0-rc.1.")
    commit = git("rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").decode("ascii").strip()
    files = release_files(commit, version)
    artifact = io.BytesIO()
    with ZipFile(artifact, "w", compression=ZIP_DEFLATED) as release:
        for name, data in sorted(files.items()):
            entry = ZipInfo(f"findet/{name}")
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            release.writestr(entry, data, compress_type=ZIP_DEFLATED)

    return artifact.getvalue()


def build_release(version: str, ref: str) -> Path:
    archive_bytes = skill_archive(version, ref)
    dist = ROOT / "dist"
    if dist.resolve() != dist:
        raise ValueError("The release destination must be the repository's own dist directory.")
    dist.mkdir(exist_ok=True)
    archive_path = dist / f"findet-{version}.zip"
    checksum_path = dist / f"{archive_path.name}.sha256"
    checksum = f"{hashlib.sha256(archive_bytes).hexdigest()}  {archive_path.name}\n".encode("ascii")
    for path, expected in ((archive_path, archive_bytes), (checksum_path, checksum)):
        if path.is_symlink() or (path.exists() and path.read_bytes() != expected):
            raise ValueError(f"Release path already contains different content: {path}. Use a new version.")
    for path, data in ((archive_path, archive_bytes), (checksum_path, checksum)):
        if not path.exists():
            with path.open("xb") as output:
                output.write(data)
    return archive_path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Release version such as 1.0.0-rc.1")
    parser.add_argument("--ref", default="HEAD", help="Git revision for the skill runtime (default: HEAD)")
    parser.add_argument("--manifest", type=Path, help="Also write the description that installed copies read, such as dist/findet-release.json.")
    parser.add_argument("--needs-approval", default="",
                        help="Why the owner must agree before this version is installed: new outside access, new dependencies or changed saved data.")
    args = parser.parse_args()
    try:
        archive = build_release(args.version, args.ref)
        if args.manifest:
            commit = git("rev-parse", "--verify", "--end-of-options", f"{args.ref}^{{commit}}").decode("ascii").strip()
            args.manifest.write_bytes(release_manifest(args.version, commit, archive.name, archive.read_bytes(), args.needs_approval))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot build skill archive: {exc}\n")
    print(archive)
    print(archive.with_suffix(".zip.sha256"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
