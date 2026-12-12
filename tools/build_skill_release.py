"""Build a versioned FinDet Agent Skills archive from a Git revision."""

from __future__ import annotations

import argparse
import hashlib
import io
import os
import re
import stat
import subprocess
from pathlib import Path, PurePosixPath
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
RELEASE_FILES = (
    "LICENSE",
    "SKILL.md",
    "agents/openai.yaml",
    "requirements-optional.txt",
    "requirements-ocr-trial.txt",
    "requirements-scale.txt",
)
RELEASE_DOCS = (
    "docs/ARCHITECTURE.md",
    "docs/EVIDENCE-AND-CAPABILITY-MAP.md",
    "docs/FRAUD-STRESS-TEST-COVERAGE.md",
    "docs/EVALUATION-RESULTS.md",
    "docs/REAL-WORLD-PILOT-AND-LESSONS.md",
    "docs/CODEBASE-MATH-LOGIC-AUDIT.md",
    "docs/ROADMAP.md",
    "docs/V1.6-OPTIONAL-MODULES-ROADMAP.md",
)
_PACKAGED_README_SOURCE = "docs/INSTALL-SKILL-PACKAGE.md"
RUNTIME_PATTERNS = (
    "playbooks/*.md",
    "references/*.md",
    "references/*.json",
    "scripts/*.py",
    "scripts/checks/*.py",
)
VERSION = re.compile(r"(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:-rc\.[1-9]\d*)?", re.ASCII)


def git(*args: str) -> bytes:
    # Windows may drop native empty variables after a Python environment restore.
    # Git needs empty values in GIT_CONFIG_VALUE_* to keep its overrides valid.
    return subprocess.check_output(["git", *args], cwd=ROOT, env=os.environ.copy())


def release_files(commit: str, version: str) -> dict[str, bytes]:
    required = {*RELEASE_FILES, *RELEASE_DOCS, _PACKAGED_README_SOURCE}
    tracked = git("ls-tree", "-rz", "--name-only", commit).decode("utf-8").split("\0")
    if missing := required.difference(tracked):
        raise ValueError(f"Missing required release files: {', '.join(sorted(missing))}")
    paths = sorted(
        name
        for name in tracked
        if name in required
        or any(name.count("/") == pattern.count("/") and PurePosixPath(name).match(pattern) for pattern in RUNTIME_PATTERNS)
    )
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

    opening, frontmatter, body = files["SKILL.md"].decode("utf-8").split("---\n", 2)
    if opening or not re.search(r"^name: findet$", frontmatter, re.MULTILINE) or "metadata:" in frontmatter:
        raise ValueError("Expected FinDet skill frontmatter without release metadata.")
    files["SKILL.md"] = (
        f'---\n{frontmatter}metadata:\n  version: "{version}"\n  source-revision: "{commit}"\n---\n{body}'
    ).encode()
    files["README.md"] = files[_PACKAGED_README_SOURCE]
    return files


def build_release(version: str, ref: str) -> Path:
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

    dist = ROOT / "dist"
    if dist.resolve() != dist:
        raise ValueError("The release destination must be the repository's own dist directory.")
    dist.mkdir(exist_ok=True)
    archive_path = dist / f"findet-{version}.zip"
    checksum_path = dist / f"{archive_path.name}.sha256"
    archive_bytes = artifact.getvalue()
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
    args = parser.parse_args()
    try:
        archive = build_release(args.version, args.ref)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"Cannot build skill archive: {exc}\n")
    print(archive)
    print(archive.with_suffix(".zip.sha256"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
