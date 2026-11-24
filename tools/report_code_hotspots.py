#!/usr/bin/env python3
"""Report FinDet code hotspots from git commit churn plus non-blank LOC."""

from __future__ import annotations

import argparse
import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
CODE_EXTENSIONS = frozenset({".py", ".json", ".md", ".yml", ".yaml", ".toml"})


@dataclass(frozen=True)
class Hotspot:
    path: str
    commits: int
    lines_changed: int
    loc: int
    score: int
    area: str


def _classify_area(rel_posix: str) -> str:
    if rel_posix.startswith("scripts/checks/"):
        return "checks"
    if rel_posix in {"scripts/map_table.py", "scripts/extract_optional.py", "scripts/finmath.py"}:
        return "intake"
    if rel_posix in {"scripts/case_manager.py", "scripts/profile_manager.py"}:
        return "case-state"
    if rel_posix in {"scripts/export_excel.py", "scripts/review_report.py", "scripts/triage.py"}:
        return "reporting"
    if rel_posix in {"scripts/security_guard.py", "scripts/install_skill.py"}:
        return "security"
    if rel_posix.startswith("eval/"):
        return "eval"
    if rel_posix.startswith("tools/"):
        return "tools"
    if rel_posix.startswith("tests/"):
        return "tests"
    return "other"


def _run_git_log(root: Path, days: int) -> list[str]:
    if not (root / ".git").exists():
        return []
    proc = subprocess.run(
        ["git", "log", f"--since={days} days ago", "--format=commit:%H", "--numstat", "--no-renames"],
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if proc.returncode != 0:
        return []
    return proc.stdout.splitlines()


def _non_blank_loc(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        return sum(1 for ln in path.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip())
    except OSError:
        return 0


def build_report(root: Path, *, days: int = 90, limit: int = 15) -> dict[str, Any]:
    """Compute ranked code hotspots combining commit frequency, churn, and non-blank LOC."""
    resolved_root = root.resolve()
    commit_counts: dict[str, int] = {}
    line_counts: dict[str, int] = {}
    touched: set[str] = set()

    for line in _run_git_log(resolved_root, days):
        if line.startswith("commit:"):
            for p in touched:
                commit_counts[p] = commit_counts.get(p, 0) + 1
            touched = set()
            continue
        parts = line.split("\t")
        if len(parts) != 3:
            continue
        add_s, del_s, raw_path = parts
        rel = raw_path.replace("\\", "/")
        if Path(rel).suffix.lower() not in CODE_EXTENSIONS:
            continue
        added = int(add_s) if add_s.isdigit() else 0
        deleted = int(del_s) if del_s.isdigit() else 0
        line_counts[rel] = line_counts.get(rel, 0) + added + deleted
        touched.add(rel)

    for p in touched:
        commit_counts[p] = commit_counts.get(p, 0) + 1

    hotspots: list[Hotspot] = []
    for rel, commits in commit_counts.items():
        fpath = resolved_root / rel
        if not fpath.is_file():
            continue
        loc = _non_blank_loc(fpath)
        churn = line_counts.get(rel, 0)
        score = commits * 10 + churn + (loc // 25)
        hotspots.append(Hotspot(path=rel, commits=commits, lines_changed=churn, loc=loc, score=score, area=_classify_area(rel)))

    hotspots.sort(key=lambda h: (-h.score, -h.commits, h.path))
    return {
        "repo_root": str(resolved_root),
        "days": days,
        "total_files": len(hotspots),
        "hotspots": [asdict(h) for h in hotspots[: max(0, limit)]],
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Report git churn and LOC hotspots in FinDet.")
    parser.add_argument("--root", default=str(REPO_ROOT), help="Repository root directory.")
    parser.add_argument("--days", type=int, default=90, help="Git log lookback window in days.")
    parser.add_argument("--limit", type=int, default=15, help="Maximum hotspots to print.")
    parser.add_argument("--json", action="store_true", help="Emit JSON output.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    report = build_report(Path(args.root), days=args.days, limit=args.limit)
    if args.json:
        print(json.dumps(report, indent=2, ensure_ascii=False))
        return 0
    print(f"FinDet code hotspots (last {report['days']}d, {report['total_files']} active files):")
    for item in report["hotspots"]:
        print(
            f"  score={item['score']:5d}  commits={item['commits']:3d}  churn={item['lines_changed']:5d}  "
            f"loc={item['loc']:4d}  [{item['area']:10s}] {item['path']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
