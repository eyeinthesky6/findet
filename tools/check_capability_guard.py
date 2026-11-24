#!/usr/bin/env python3
"""Block destructive capability changes and statutory calculation tampering without user approval.

Ported from ProfitPilot's capability change guard and customized for FinDet:
Protects FinDet's statutory calculations (CGST Rule 37, Section 43B(h), Section 269ST,
Section 40A(3), Section 194C, Benford Nigrini tests, pure-decimal arithmetic, and
forensic verification checks) from unintended agent modifications, deletions, false-gating,
or unmounting.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

try:
    import tomllib
except ModuleNotFoundError:
    try:
        import tomli as tomllib  # type: ignore[no-redef]
    except ModuleNotFoundError:
        tomllib = None  # type: ignore[assignment]

import yaml
from pydantic import BaseModel, Field, ValidationError, field_validator

REPO_ROOT = Path(__file__).resolve().parents[1]
APPROVAL_DIRECTORY = "docs/audit/capability-change-approvals/"
APPROVAL_SCHEMA_VERSION = 1
LARGE_REMOVAL_MINIMUM_LINES = 50
LARGE_REMOVAL_MINIMUM_RATIO = 0.60
NEAR_TOTAL_REPLACEMENT_MINIMUM_LINES = 1
NEAR_TOTAL_REPLACEMENT_RATIO = 0.90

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

STATUTORY_CHECK_FUNCTIONS = frozenset(
    {
        "check_gst_itc_reconciliation",
        "check_forensic_red_flags",
        "check_vendor_risk_and_splits",
        "check_amount_qty_rate",
        "check_duplicates",
        "check_invoice_payment_matching",
        "quantize_round_half_up",
        "nigirini_benford_z_score",
        "validate_gstin_checksum",
        "_check_non_accusatory",
        "review_case_deliverables",
    }
)

DEDICATED_PRESERVATION_GUARD_PATHS = frozenset(
    {
        "tools/check_capability_guard.py",
        "tools/check_code_safety.py",
        "scripts/security_guard.py",
    }
)

FALSE_GATING_ADDITION_PATTERNS = (
    re.compile(r"(?:\{\s*|\breturn\s+)false\s*&&", re.IGNORECASE),
    re.compile(r"(?:\bif\s*\([^)\n]*|&&)\s*false\b", re.IGNORECASE),
    re.compile(r"^\s*if\s+(?:False|0|None)\s*:\s*$", re.MULTILINE),
)

CONFIG_DISABLE_KEY_PATTERN = re.compile(
    r"(?:^|_)(?:ENABLED|ACTIVE|MOUNTED|REGISTERED|ALLOWED|SUPPORTED|STATUTORY|"
    r"CHECKS|CAPABILITIES|DISPATCH|STATUS|STATE|GUARD)(?:_|$)",
    re.IGNORECASE,
)

DISABLING_CONFIG_VALUES = frozenset(
    {
        "0",
        "0.0",
        "false",
        "[]",
        "{}",
        "null",
        "none",
        "off",
        '"off"',
        "'off'",
        "disabled",
        '"disabled"',
        "'disabled'",
        "retired",
        '"retired"',
        "'retired'",
        "removed",
        '"removed"',
        "'removed'",
        "archived",
        '"archived"',
        "'archived'",
    }
)


@dataclass(frozen=True)
class ChangeStatus:
    code: str
    path: str
    previous_path: str | None = None


@dataclass(frozen=True)
class PatchEvidence:
    added_count: int
    removed_count: int
    added_lines: tuple[str, ...]
    removed_lines: tuple[str, ...]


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


def parse_name_status_z(output: str) -> list[ChangeStatus]:
    tokens = output.split("\0")
    if tokens and tokens[-1] == "":
        tokens.pop()
    records: list[ChangeStatus] = []
    index = 0
    while index < len(tokens):
        status = tokens[index]
        index += 1
        if not status:
            continue
        code = status[0]
        if code in {"R", "C"}:
            if index + 1 >= len(tokens):
                raise ValueError("Malformed Git rename/copy status output")
            previous_path = tokens[index].replace("\\", "/")
            path = tokens[index + 1].replace("\\", "/")
            index += 2
            records.append(ChangeStatus(code=code, path=path, previous_path=previous_path))
            continue
        if index >= len(tokens):
            raise ValueError("Malformed Git name-status output")
        path = tokens[index].replace("\\", "/")
        index += 1
        records.append(ChangeStatus(code=code, path=path))
    return records


def _normalise_diff_path(raw_path: str) -> str | None:
    path = raw_path.strip()
    if path == "/dev/null":
        return None
    if path.startswith('"') and path.endswith('"'):
        path = path[1:-1]
    if path.startswith(("a/", "b/")):
        path = path[2:]
    return path.replace("\\", "/")


def parse_patch_evidence(output: str) -> dict[str, PatchEvidence]:
    mutable: dict[str, dict[str, Any]] = {}
    old_path: str | None = None
    current_path: str | None = None

    def bucket(path: str) -> dict[str, Any]:
        return mutable.setdefault(
            path,
            {"added_count": 0, "removed_count": 0, "added_lines": [], "removed_lines": []},
        )

    for line in output.splitlines():
        if line.startswith("diff --git "):
            old_path = None
            current_path = None
            continue
        if line.startswith("--- "):
            old_path = _normalise_diff_path(line[4:])
            continue
        if line.startswith("+++ "):
            current_path = _normalise_diff_path(line[4:]) or old_path
            continue
        path = current_path or old_path
        if path is None or line.startswith("@@") or line.startswith("\\ No newline"):
            continue
        if line.startswith("+"):
            target = bucket(path)
            cur_add = target.get("added_count")
            target["added_count"] = (cur_add if isinstance(cur_add, int) else 0) + 1
            added_lines = target.setdefault("added_lines", [])
            if isinstance(added_lines, list):
                added_lines.append(line[1:])
        elif line.startswith("-"):
            target = bucket(path)
            cur_rem = target.get("removed_count")
            target["removed_count"] = (cur_rem if isinstance(cur_rem, int) else 0) + 1
            removed_lines = target.setdefault("removed_lines", [])
            if isinstance(removed_lines, list):
                removed_lines.append(line[1:])

    evidence: dict[str, PatchEvidence] = {}
    for path, values in mutable.items():
        raw_added = values.get("added_lines")
        raw_removed = values.get("removed_lines")
        added_lines = [str(x) for x in raw_added] if isinstance(raw_added, list) else []
        removed_lines = [str(x) for x in raw_removed] if isinstance(raw_removed, list) else []
        cur_add = values.get("added_count")
        cur_rem = values.get("removed_count")
        evidence[path] = PatchEvidence(
            added_count=cur_add if isinstance(cur_add, int) else 0,
            removed_count=cur_rem if isinstance(cur_rem, int) else 0,
            added_lines=tuple(added_lines),
            removed_lines=tuple(removed_lines),
        )
    return evidence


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


def _python_structural_markers(content: str, path: str) -> tuple[set[str], set[str], set[str]]:
    try:
        tree = ast.parse(content, filename=path)
    except SyntaxError:
        return set(), set(), set()

    functions: set[str] = set()
    classes: set[str] = set()
    statutory_calls: set[str] = set()

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            functions.add(node.name)
            if node.name in STATUTORY_CHECK_FUNCTIONS:
                statutory_calls.add(node.name)
        elif isinstance(node, ast.ClassDef):
            classes.add(node.name)
            for item in node.body:
                if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    functions.add(f"{node.name}.{item.name}")

    return functions, classes, statutory_calls


def _has_false_gating(lines: Sequence[str]) -> bool:
    for line in lines:
        for pattern in FALSE_GATING_ADDITION_PATTERNS:
            if pattern.search(line):
                return True
    return False


def _has_disabling_config(lines: Sequence[str]) -> tuple[bool, str]:
    for line in lines:
        match = re.search(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*[:=]\s*(.*?)\s*,?\s*$", line)
        if not match:
            continue
        key, val = match.group(1), match.group(2).strip().lower()
        if CONFIG_DISABLE_KEY_PATTERN.search(key) and val in DISABLING_CONFIG_VALUES:
            return True, f"{key}: {val}"
    return False, ""


def _read_content_at_spec(root: Path, spec: str) -> str | None:
    try:
        return _run_git(["show", spec], root)
    except RuntimeError:
        return None


def collect_findings(root: Path, *, staged: bool) -> list[DestructiveFinding]:
    prefix = _diff_prefix(staged=staged)
    status_output = _run_git([*prefix, "--name-status", "-z", "--find-renames"], root)
    statuses = parse_name_status_z(status_output)
    if not statuses:
        return []

    patch_output = _run_git([*prefix, "--unified=0", "--no-ext-diff", "--no-color"], root)
    patches = parse_patch_evidence(patch_output)

    findings: list[DestructiveFinding] = []

    for status in statuses:
        path = status.path
        if not _is_capability_source(path) and path not in DEDICATED_PRESERVATION_GUARD_PATHS:
            continue

        prev_path = status.previous_path or path
        old_spec = f"HEAD:{prev_path}"
        old_content = _read_content_at_spec(root, old_spec)
        current_spec = f":{path}" if staged else path
        current_content = (
            _read_content_at_spec(root, current_spec)
            if staged
            else (root / path).read_text(encoding="utf-8", errors="replace")
            if (root / path).exists()
            else None
        )

        patch_ev = patches.get(path) or patches.get(prev_path)

        # 1. File deletion
        if status.code == "D" or (old_content is not None and current_content is None):
            is_statutory = path in STATUTORY_SOURCE_PATHS
            kind = "statutory_file_deletion" if is_statutory else "capability_file_deletion"
            findings.append(
                DestructiveFinding(
                    kind=kind,
                    path=path,
                    detail=f"Deleted capability source file ({len(old_content.splitlines()) if old_content else 0} lines).",
                    previous_path=status.previous_path,
                )
            )
            continue

        # 2. File emptied
        if old_content and current_content and len(current_content.strip()) == 0:
            findings.append(
                DestructiveFinding(
                    kind="emptied_capability_file",
                    path=path,
                    detail="File was emptied / hollowed out to 0 bytes.",
                    previous_path=status.previous_path,
                )
            )
            continue

        # 3. Patch metrics (large removals or near-total replacement)
        if old_content and patch_ev:
            old_lines = len(old_content.splitlines())
            if old_lines >= LARGE_REMOVAL_MINIMUM_LINES:
                removal_ratio = patch_ev.removed_count / max(1, old_lines)
                if (
                    patch_ev.removed_count >= LARGE_REMOVAL_MINIMUM_LINES
                    and removal_ratio >= LARGE_REMOVAL_MINIMUM_RATIO
                ):
                    findings.append(
                        DestructiveFinding(
                            kind="large_removal",
                            path=path,
                            detail=(
                                f"Removed {patch_ev.removed_count} lines ({removal_ratio:.1%} of {old_lines} lines)."
                            ),
                            previous_path=status.previous_path,
                        )
                    )

            if old_lines >= NEAR_TOTAL_REPLACEMENT_MINIMUM_LINES:
                net_rem = patch_ev.removed_count / max(1, old_lines)
                if net_rem >= NEAR_TOTAL_REPLACEMENT_RATIO:
                    findings.append(
                        DestructiveFinding(
                            kind="near_total_replacement",
                            path=path,
                            detail=f"Replaced {patch_ev.removed_count} of {old_lines} lines ({net_rem:.1%}).",
                            previous_path=status.previous_path,
                        )
                    )

        # 4. AST Structural Removals in Python files
        if path.endswith(".py") and old_content and current_content:
            old_funcs, old_classes, old_statutory = _python_structural_markers(old_content, prev_path)
            curr_funcs, curr_classes, curr_statutory = _python_structural_markers(current_content, path)

            del_funcs = old_funcs - curr_funcs
            del_classes = old_classes - curr_classes
            del_statutory = old_statutory - curr_statutory

            if del_statutory:
                findings.append(
                    DestructiveFinding(
                        kind="statutory_calculation_tampering",
                        path=path,
                        detail=f"Removed statutory audit check functions: {sorted(del_statutory)}.",
                        previous_path=status.previous_path,
                    )
                )

            for f_name in sorted(del_funcs):
                if f_name not in del_statutory:
                    findings.append(
                        DestructiveFinding(
                            kind="function_deletion",
                            path=path,
                            detail=f"Deleted top-level or method function '{f_name}'.",
                            previous_path=status.previous_path,
                        )
                    )

            for c_name in sorted(del_classes):
                findings.append(
                    DestructiveFinding(
                        kind="class_deletion",
                        path=path,
                        detail=f"Deleted class '{c_name}'.",
                        previous_path=status.previous_path,
                    )
                )

        # 5. False Gating Addition (in capability sources, excluding guard pattern definitions)
        if patch_ev and patch_ev.added_lines and path not in DEDICATED_PRESERVATION_GUARD_PATHS:
            if _has_false_gating(patch_ev.added_lines):
                findings.append(
                    DestructiveFinding(
                        kind="false_gating_addition",
                        path=path,
                        detail="Added false-gating pattern (e.g., 'if False:', '&& false', 'return False').",
                        previous_path=status.previous_path,
                    )
                )

            is_dis, conf_detail = _has_disabling_config(patch_ev.added_lines)
            if is_dis:
                findings.append(
                    DestructiveFinding(
                        kind="config_disable_addition",
                        path=path,
                        detail=f"Added disabling config value: {conf_detail}.",
                        previous_path=status.previous_path,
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
    except (RuntimeError, ValueError) as exc:
        print(f"FinDet capability guard could not inspect Git diff: {exc}", file=sys.stderr)
        return 1

    if not findings:
        print("FinDet Capability Guard: no destructive capability changes or statutory tampering detected.")
        return 0

    approval_path, diagnostics = find_valid_approval(root, findings)
    if approval_path is not None:
        print(
            f"FinDet Capability Guard: matching approval declaration found at {approval_path.relative_to(root)}."
        )
        return 0

    print("=" * 70, file=sys.stderr)
    print("FINANCIAL STATUTORY CAPABILITY CHANGE BLOCKED", file=sys.stderr)
    print("=" * 70, file=sys.stderr)
    print(
        "The Git diff deletes, empties, replaces, or tampers with core capability or statutory code.",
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
