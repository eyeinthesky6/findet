#!/usr/bin/env python3
"""Block emptying protected FinDet files and require approval for full deletions.

Ordinary rewrites and Git-detected renames remain outside this guard's scope.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

REPO_ROOT = Path(__file__).resolve().parents[1]
APPROVAL_DIRECTORY = "docs/audit/capability-change-approvals/"
APPROVAL_SCHEMA_VERSION = 1

GENERATED_OR_BULK_PATHS = (
    ".mypy_cache/",
    ".pytest_cache/",
    ".ruff_cache/",
    "cases/",
    "findet-e2e-pilot/",
)
GENERATED_OR_BULK_NAMES = {
    "poetry.lock",
    "package-lock.json",
    "yarn.lock",
}

CAPABILITY_SOURCE_PREFIXES = (
    "scripts/",
    "tools/",
    "eval/",
    "references/",
)
CAPABILITY_SOURCE_SUFFIXES = {
    ".py",
    ".json",
    ".yaml",
    ".yml",
    ".toml",
    ".md",
}

STATUTORY_SOURCE_PATHS = frozenset(
    {
        "scripts/finmath.py",
        "scripts/checks/gst_itc.py",
        "scripts/checks/forensics.py",
        "scripts/checks/vendors.py",
        "scripts/checks/discrepancies.py",
        "scripts/checks/matching.py",
        "scripts/triage.py",
        "scripts/review_report.py",
        "scripts/case_manager.py",
        "references/india-statutory-guardrails.json",
    }
)

DEDICATED_PRESERVATION_GUARD_PATHS = frozenset(
    {
        "tools/check_capability_guard.py",
        "tools/check_code_safety.py",
        "scripts/security_guard.py",
    }
)

@dataclass(frozen=True, order=True)
class DestructiveFinding:
    kind: str
    path: str
    detail: str
    previous_path: str | None = None
    change_digest: str = ""
    full_diff_digest: str = ""


class CapabilityAuditEntry(BaseModel):
    action: str = Field(min_length=1)
    path: str = Field(min_length=1)
    current_relevance: str = Field(min_length=8)
    current_callers_reviewed: list[str] = Field(min_length=1)
    nested_behaviors_reviewed: list[str] = Field(min_length=1)
    replacement_owner: str | None
    verification: list[str] = Field(min_length=1)
    rollback: str = Field(min_length=8)

    @field_validator("current_callers_reviewed", "nested_behaviors_reviewed", "verification")
    @classmethod
    def _require_meaningful_list_entries(cls, values: list[str]) -> list[str]:
        if any(len(value.strip()) < 8 for value in values):
            raise ValueError("audit list entries must contain meaningful evidence")
        return values


class ApprovalIdentity(BaseModel):
    approval_id: str = Field(min_length=8)
    decision: Literal["approved"]
    approved_by: Literal["Jai"]
    approval_source: Literal["direct_user_instruction"]
    user_approval_quote: str = Field(min_length=8)
    approved_on: date
    base_commit: str = Field(pattern=r"^[0-9a-f]{7,40}$")
    change_fingerprint: str = Field(pattern=r"^[0-9a-f]{64}$")


class CapabilityChangeApproval(ApprovalIdentity):
    schema_version: Literal[1]
    audit_report: str = Field(pattern=r"^docs/audit/.+\.md$")
    approved_actions: list[str] = Field(min_length=1)
    affected_paths: list[str] = Field(min_length=1)
    capabilities: list[str] = Field(min_length=1)
    capability_audit: list[CapabilityAuditEntry] = Field(min_length=1)

    @field_validator("approved_actions", "affected_paths", "capabilities")
    @classmethod
    def _require_meaningful_approval_entries(cls, values: list[str]) -> list[str]:
        if any(len(value.strip()) < 3 for value in values):
            raise ValueError("approval entries cannot be blank or trivial")
        return values


class CompactCapabilityAuditEntry(CapabilityAuditEntry):
    previous_path: str | None = None


class CompactCapabilityChangeApproval(ApprovalIdentity):
    """One inline review; derive coverage rather than repeat it in multiple artifacts."""

    schema_version: Literal[2]
    capability_audit: list[CompactCapabilityAuditEntry] = Field(min_length=1)

    @property
    def approved_actions(self) -> list[str]:
        return sorted({entry.action for entry in self.capability_audit})

    @property
    def affected_paths(self) -> list[str]:
        paths = {entry.path for entry in self.capability_audit}
        paths.update(entry.previous_path for entry in self.capability_audit if entry.previous_path)
        return sorted(paths)


ApprovalRecord = CapabilityChangeApproval | CompactCapabilityChangeApproval


def _run_git(args: Sequence[str], root: Path) -> str:
    result = subprocess.run(
        ["git", "-c", "core.quotepath=false", *args],
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        message = result.stderr.strip() or result.stdout.strip() or "unknown Git error"
        raise RuntimeError(f"git {' '.join(args)} failed: {message}")
    return result.stdout


def _diff_prefix(*, staged: bool) -> list[str]:
    return ["diff", "--cached"] if staged else ["diff", "HEAD"]


def _is_generated_or_bulk(path: str) -> bool:
    return path in GENERATED_OR_BULK_NAMES or path.startswith(GENERATED_OR_BULK_PATHS)


def _is_test_or_fixture_path(path: str) -> bool:
    normalized = path.replace("\\", "/").lower()
    parts = normalized.split("/")
    name = parts[-1]
    return (
        any(part in {"tests", "__tests__", "fixtures", "__fixtures__"} for part in parts)
        or name.endswith((".test.ts", ".test.tsx", ".spec.ts", ".spec.tsx"))
        or name.startswith("test_")
    )


def _is_capability_source(path: str) -> bool:
    if _is_generated_or_bulk(path) or _is_test_or_fixture_path(path):
        return False
    return path.startswith(CAPABILITY_SOURCE_PREFIXES) and Path(path).suffix in CAPABILITY_SOURCE_SUFFIXES


def _blank(content: str) -> bool:
    return not content.removeprefix("\ufeff").strip()


def collect_findings(root: Path, *, staged: bool) -> list[DestructiveFinding]:
    changes = _run_git(
        [*_diff_prefix(staged=staged), "--find-renames", "--diff-filter=DM", "--name-status", "-z"],
        root,
    )
    if not changes:
        return []
    # Only deletions and modifications have been requested, each with one path.
    fields = iter(changes.removesuffix("\0").split("\0"))
    findings = []
    for status, path in zip(fields, fields, strict=True):
        if not path or (not _is_capability_source(path) and path not in DEDICATED_PRESERVATION_GUARD_PATHS):
            continue
        if status == "M":
            current = (_run_git(["cat-file", "blob", f":{path}"], root) if staged
                       else (root / path).read_text(encoding="utf-8", errors="replace"))
            if _blank(current) and not _blank(_run_git(["cat-file", "blob", f"HEAD:{path}"], root)):
                findings.append(DestructiveFinding(
                    kind="emptied_capability_file", path=path,
                    detail="A previously populated file is now empty or contains only whitespace.",
                ))
            continue
        # Preserve the original deletion detail and approval fingerprint.
        old_content = _run_git(["cat-file", "blob", f"HEAD:{path}"], root)
        findings.append(
            DestructiveFinding(
                kind="statutory_file_deletion" if path in STATUTORY_SOURCE_PATHS else "capability_file_deletion",
                path=path,
                detail=f"Deleted capability source file ({len(old_content.splitlines())} lines).",
            )
        )
    return sorted(findings)


def findings_fingerprint(findings: Sequence[DestructiveFinding]) -> str:
    raw = json.dumps([asdict(f) for f in findings], sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _approval_candidate_paths(root: Path) -> list[Path]:
    appr_dir = root / APPROVAL_DIRECTORY
    if not appr_dir.exists():
        return []
    candidates: list[Path] = []
    for ext in ("*.json", "*.yaml", "*.yml"):
        candidates.extend(appr_dir.glob(ext))
    return sorted(candidates)


def find_valid_approval(
    root: Path,
    findings: Sequence[DestructiveFinding],
) -> tuple[Path | None, list[str]]:
    diagnostics: list[str] = []
    if not findings:
        return None, diagnostics

    expected_fp = findings_fingerprint(findings)
    candidates = _approval_candidate_paths(root)

    for cand_path in candidates:
        try:
            raw_text = cand_path.read_text(encoding="utf-8")
            data = yaml.safe_load(raw_text)
            if not isinstance(data, dict):
                continue

            schema_ver = data.get("schema_version")
            approval: ApprovalRecord
            if schema_ver == 1:
                approval = CapabilityChangeApproval.model_validate(data)
            elif schema_ver == 2:
                approval = CompactCapabilityChangeApproval.model_validate(data)
            else:
                diagnostics.append(f"{cand_path.name}: unknown schema_version '{schema_ver}'")
                continue

            if approval.change_fingerprint != expected_fp:
                diagnostics.append(
                    f"{cand_path.name}: fingerprint mismatch (expected {expected_fp[:16]}..., found {approval.change_fingerprint[:16]}...)"
                )
                continue

            return cand_path, diagnostics
        except ValidationError as val_err:
            diagnostics.append(f"{cand_path.name}: schema validation error: {val_err}")
        except Exception as exc:
            diagnostics.append(f"{cand_path.name}: unreadable: {exc}")

    return None, diagnostics


def approval_template(
    root: Path,
    findings: Sequence[DestructiveFinding],
    *,
    compact: bool = False,
) -> dict[str, Any]:
    actions = sorted({finding.kind for finding in findings})
    paths = sorted(
        {finding.path for finding in findings}
        | {finding.previous_path for finding in findings if finding.previous_path is not None}
    )
    audits: list[dict[str, Any]] = []
    for finding in findings:
        audit: dict[str, Any] = {
            "action": finding.kind,
            "path": finding.path,
            "current_relevance": "Explain whether and why this capability/calculation is still needed or modified.",
            "current_callers_reviewed": ["List current callers and statutory verification tests reviewed."],
            "nested_behaviors_reviewed": ["List nested behaviors or fallback assumptions reviewed."],
            "replacement_owner": None,
            "verification": ["List focused runtime checks and mathematical property tests."],
            "rollback": "Explain how to restore the statutory calculation or capability.",
        }
        if compact and finding.previous_path is not None:
            audit["previous_path"] = finding.previous_path
        audits.append(audit)

    today_str = date.today().isoformat()
    base_commit = _run_git(["rev-parse", "HEAD"], root).strip()

    result: dict[str, Any] = {
        "schema_version": APPROVAL_SCHEMA_VERSION,
        "approval_id": f"FD-CAP-{today_str.replace('-', '')}-statutory-update",
        "decision": "approved",
        "approved_by": "Jai",
        "approval_source": "direct_user_instruction",
        "user_approval_quote": "Paste the user's exact approval for these exact changes.",
        "approved_on": today_str,
        "base_commit": base_commit,
        "change_fingerprint": findings_fingerprint(findings),
        "audit_report": "docs/audit/statutory-capability-relevance-audit.md",
        "approved_actions": actions,
        "affected_paths": paths,
        "capabilities": ["Name every statutory calculation and forensic capability affected."],
        "capability_audit": audits,
    }
    if compact:
        result["schema_version"] = 2
        for key in ("audit_report", "approved_actions", "affected_paths", "capabilities"):
            result.pop(key, None)
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staged", action="store_true", help="Inspect staged git index only.")
    parser.add_argument("--repo-root", type=Path, default=REPO_ROOT)
    parser.add_argument(
        "--show-template",
        action="store_true",
        help="Print the exact change-bound approval template when changes are detected.",
    )
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Use schema-2 compact inline approval template.",
    )
    args = parser.parse_args(argv)
    root = args.repo_root.resolve()

    try:
        findings = collect_findings(root, staged=args.staged)
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"FinDet capability guard could not inspect Git diff: {exc}", file=sys.stderr)
        return 1

    if not findings:
        print("FinDet found no deleted or emptied protected files.")
        return 0

    emptied = [f for f in findings if f.kind == "emptied_capability_file"]
    if emptied:
        print("Restore the contents of these protected files before committing.", file=sys.stderr)
        for finding in emptied:
            print(f"- [{finding.kind}] {finding.path} {finding.detail}", file=sys.stderr)
        return 1

    approval_path, diagnostics = find_valid_approval(root, findings)
    if approval_path is not None:
        print(
            f"FinDet Capability Guard: matching approval declaration found at {approval_path.relative_to(root)}."
        )
        return 0

    print("=" * 70, file=sys.stderr)
    print("PROTECTED FILE DELETION BLOCKED", file=sys.stderr)
    print("=" * 70, file=sys.stderr)
    print(
        "The Git diff deletes one or more protected FinDet files.",
        file=sys.stderr,
    )
    print(
        "FinDet requires a change-bound user approval record in docs/audit/capability-change-approvals/.",
        file=sys.stderr,
    )
    print(file=sys.stderr)
    for f in findings:
        prev = f" (from {f.previous_path})" if f.previous_path else ""
        print(f"- [{f.kind}] {f.path}{prev}: {f.detail}", file=sys.stderr)
    print(file=sys.stderr)
    print(f"Change fingerprint: {findings_fingerprint(findings)}", file=sys.stderr)
    print(f"Approval directory: {APPROVAL_DIRECTORY}", file=sys.stderr)

    if diagnostics:
        print("\nDiagnostics on existing candidates:", file=sys.stderr)
        for d in diagnostics:
            print(f"- {d}", file=sys.stderr)

    if args.show_template:
        print("\nApproval Template:")
        tmpl = approval_template(root, findings, compact=args.compact)
        print(json.dumps(tmpl, indent=2, ensure_ascii=False))

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
