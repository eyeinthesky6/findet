"""File selection shared by the release builder and a copied installation."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path, PurePosixPath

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
PACKAGED_README_SOURCE = "docs/INSTALL-SKILL-PACKAGE.md"
RUNTIME_PATTERNS = (
    "playbooks/*.md",
    "references/*.md",
    "references/*.json",
    "scripts/*.py",
    "scripts/checks/*.py",
)


def dependency_command(option: str) -> str:
    """Installing an approved reader must not replace any host skill."""
    installer = Path(__file__).resolve().with_name("install_skill.py")
    return f'python "{installer}" --dependencies-only {option}'


def runtime_names(names: Iterable[str]) -> list[str]:
    available = set(names)
    required = {*RELEASE_FILES, *RELEASE_DOCS, PACKAGED_README_SOURCE}
    if missing := required - available:
        raise ValueError(f"Missing required release files: {', '.join(sorted(missing))}")
    return sorted(name for name in available if name in required or any(
        name.count("/") == pattern.count("/") and PurePosixPath(name).match(pattern)
        for pattern in RUNTIME_PATTERNS
    ))


def local_names(root: Path) -> list[str]:
    names = [name for name in (*RELEASE_FILES, *RELEASE_DOCS, PACKAGED_README_SOURCE) if (root / name).is_file()]
    names.extend(path.relative_to(root).as_posix() for pattern in RUNTIME_PATTERNS
                 for path in root.glob(pattern) if path.is_file())
    return runtime_names(names)


def runtime_fingerprint(root: Path) -> str:
    """Compare active guides and executable content, including local builds without a version."""
    digest = hashlib.sha256()
    for name in local_names(root):
        if name.startswith("docs/"):
            continue
        path = root / name
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError(f"Runtime path leaves the skill directory: {name}")
        digest.update(name.encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).digest())
    return digest.hexdigest()


def link_development_notes(files: dict[str, bytes], tracked: list[str], revision: str) -> None:
    """Keep test records outside the skill while retaining links to the selected source revision."""
    for name in ("DEPARTMENT-REPLAY.md", "FOUNDER-ACTION-TRIALS.md", "FOUNDER-WORKFLOWS.md"):
        source = "docs/" + name
        if source in tracked and source not in files:
            url = f"https://github.com/eyeinthesky6/findet/blob/{revision}/{source}"
            for document in ("docs/ROADMAP.md", "docs/ARCHITECTURE.md"):
                files[document] = files[document].replace(f"]({name}".encode(), f"]({url}".encode())
