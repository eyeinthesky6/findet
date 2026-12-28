#!/usr/bin/env python3
"""Shared stdlib runtime security guards and offline codebase self-audit for FinDet.

Python 3.9+ standard library only. Enforces pre-parse safety limits on untrusted
financial documents (size bounds, archive traversal/XXE/zip-bomb checks, PDF active
tokens, OLE2 VBA macro detection, HTML active content, ReDoS bounds, Trojan-Source
bidi controls) and provides `python scripts/security_guard.py --self-audit`.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import stat
import subprocess
import zipfile
from pathlib import Path
from typing import Any, NoReturn

# The pre-push hook runs this file alone from a trusted commit in a temporary folder.
INSTALL_RECEIPT = "INSTALLATION.json"

DEFAULT_MAX_FILE_BYTES = 100 * 1024 * 1024  # 100 MB for CSV/JSON/Excel/PDF
DEFAULT_MAX_DUCKDB_FILE_BYTES = 500 * 1024 * 1024  # 500 MB for DuckDB streaming
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 250 * 1024 * 1024  # 250 MB total archive payload
MAX_ZIP_MEMBER_XML_BYTES = 50 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100.0
MAX_REGEX_LENGTH = 512

_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)

_BIDI_CONTROL_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069\u061c]")
_XML_UNSAFE_DECL_RE = re.compile(rb"<!(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)
_PDF_ACTIVE_TOKEN_RE = re.compile(
    rb"/(?:JavaScript|JS|OpenAction|AA|Launch|RichMedia|EmbeddedFile|XFA|SubmitForm|GoToR|ImportData)(?![A-Za-z])"
)
_PDF_URI_TOKEN_RE = re.compile(rb"/URI(?![A-Za-z])")
_HTML_ACTIVE_TOKEN_RE = re.compile(
    rb"(?:<script\b|<iframe\b|<object\b|<embed\b|javascript:|on(?:error|load|click|mouseover)\s*=)",
    re.IGNORECASE,
)
_NESTED_QUANTIFIER_RE = re.compile(
    r"\((?:[^()\\]|\\.)*[+*?](?:[^()\\]|\\.)*\)\s*(?:[+*?]|\{\s*\d)"
)
_REPEATED_QUANTIFIER_RE = re.compile(r"(?:\+\+|\*\*)")


class SecurityGuardError(ValueError):
    """Raised when an untrusted input or pattern fails security validation."""


def _raise_err(message: str, error_cls: type[Exception] = SecurityGuardError) -> NoReturn:
    raise error_cls(message)


def has_bidi_controls(text: str) -> bool:
    """Return True if text contains Unicode bidirectional control characters (Trojan Source)."""
    return bool(_BIDI_CONTROL_RE.search(text or ""))


def strip_bidi_controls(text: str) -> str:
    """Remove Unicode bidirectional control characters from text."""
    return _BIDI_CONTROL_RE.sub("", text or "")


def validate_safe_input_file(
    path: Path,
    *,
    max_bytes: int = DEFAULT_MAX_FILE_BYTES,
    allow_nul: bool = True,
    error_cls: type[Exception] = SecurityGuardError,
) -> Path:
    """Verify path is a regular, non-device file within byte caps (and optional zero-NUL text check)."""
    src = Path(path)
    stem_upper = src.stem.upper()
    name_upper = src.name.upper()
    if stem_upper in _WINDOWS_RESERVED_NAMES or name_upper in _WINDOWS_RESERVED_NAMES:
        _raise_err(f"[UNSAFE_PATH] Refusing Windows reserved device filename '{src.name}'.", error_cls)

    if not src.exists():
        raise FileNotFoundError(f"Input file not found: {src}")

    st = src.stat()
    if not stat.S_ISREG(st.st_mode):
        _raise_err(f"[UNSAFE_PATH] Input '{src}' is not a regular file.", error_cls)
    if st.st_size > max_bytes:
        _raise_err(
            f"[FILE_SIZE_LIMIT] File '{src.name}' ({st.st_size} bytes) exceeds {max_bytes}-byte safety limit.",
            error_cls,
        )

    if not allow_nul and st.st_size > 0:
        with src.open("rb") as handle:
            head = handle.read(65536)
        has_utf16_bom = head.startswith((b"\xff\xfe", b"\xfe\xff"))
        if not has_utf16_bom and b"\x00" in head:
            _raise_err(
                f"[UNSAFE_BINARY_AS_TEXT] File '{src.name}' contains raw NUL bytes and cannot safely be read as text CSV/JSON.",
                error_cls,
            )
    return src


def reject_unsafe_xml_declarations(
    data: bytes, label: str, *, error_cls: type[Exception] = SecurityGuardError,
) -> None:
    """Reject declarations anywhere in bounded XML, including ASCII markup encoded as UTF-16 or UTF-32."""
    if _XML_UNSAFE_DECL_RE.search(data.replace(b"\x00", b"")):
        _raise_err(f"[UNSAFE_XML_XXE] Disallowed XML DOCTYPE/ENTITY declaration detected in '{label}'.", error_cls)


def scan_zip_archive_safety(
    path: Path,
    *,
    allow_macros_readonly: bool = True,
    error_cls: type[Exception] = SecurityGuardError,
) -> list[str]:
    """Screen OOXML (.xlsx/.xlsm) and ODS archives for traversal, zip bombs, XXE, and macros."""
    validate_safe_input_file(path, error_cls=error_cls)
    warnings: list[str] = []
    macro_entries: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ZIP_ENTRIES:
            _raise_err(
                f"[UNSAFE_ZIP_BOMB] Archive '{path.name}' has {len(infos)} entries (> {MAX_ZIP_ENTRIES} limit).",
                error_cls,
            )

        total_uncompressed = 0
        for info in infos:
            name = info.filename
            norm = name.replace("\\", "/")
            if (
                norm.startswith("/")
                or ":" in norm
                or ".." in [seg for seg in norm.split("/") if seg]
            ):
                _raise_err(
                    f"[UNSAFE_ZIP_TRAVERSAL] Archive '{path.name}' contains unsafe path entry '{name}'.",
                    error_cls,
                )

            total_uncompressed += info.file_size
            if total_uncompressed > MAX_ZIP_UNCOMPRESSED_BYTES:
                _raise_err(
                    f"[UNSAFE_ZIP_BOMB] Archive '{path.name}' uncompressed size ({total_uncompressed} bytes) "
                    f"exceeds {MAX_ZIP_UNCOMPRESSED_BYTES}-byte safety limit.",
                    error_cls,
                )

            if info.file_size > 1_048_576:
                if info.compress_size <= 0:
                    _raise_err(
                        f"[UNSAFE_ZIP_BOMB] Archive member '{name}' has invalid zero compressed size.",
                        error_cls,
                    )
                ratio = info.file_size / float(info.compress_size)
                if ratio > MAX_ZIP_COMPRESSION_RATIO:
                    _raise_err(
                        f"[UNSAFE_ZIP_BOMB] Archive member '{name}' compression ratio {ratio:.1f}x "
                        f"exceeds {MAX_ZIP_COMPRESSION_RATIO:.0f}x limit.",
                        error_cls,
                    )

            low = norm.lower()
            if (
                "vbaproject.bin" in low
                or "/activex/" in low
                or "oleobject" in low
                or "/embeddings/" in low
            ):
                macro_entries.append(name)

            if low.endswith((".xml", ".rels")):
                if info.file_size > MAX_ZIP_MEMBER_XML_BYTES:
                    _raise_err(
                        f"[UNSAFE_ZIP_BOMB] XML member '{name}' ({info.file_size} bytes) exceeds XML safety limit.",
                        error_cls,
                    )
                with zf.open(info, "r") as handle:
                    raw_xml = handle.read(MAX_ZIP_MEMBER_XML_BYTES + 1)
                if len(raw_xml) > MAX_ZIP_MEMBER_XML_BYTES:
                    _raise_err(
                        f"[UNSAFE_ZIP_BOMB] XML member '{name}' exceeded decompressed size limit.",
                        error_cls,
                    )
                reject_unsafe_xml_declarations(raw_xml, f"{path.name}:{name}", error_cls=error_cls)

    if macro_entries:
        joined = ", ".join(macro_entries[:5])
        if not allow_macros_readonly:
            _raise_err(
                f"[MACRO_DETECTED_OOXML] Workbook '{path.name}' contains macro/ActiveX/OLE entries ({joined}).",
                error_cls,
            )
        warnings.append(
            f"Workbook '{path.name}' contains macro/OLE entry ({joined}); FinDet ignored executable streams read-only."
        )
    return warnings


def scan_pdf_safety(
    path: Path,
    *,
    allow_active_content: bool = False,
    error_cls: type[Exception] = SecurityGuardError,
) -> list[str]:
    """Screen raw PDF bytes for /JavaScript, /OpenAction, /Launch, /EmbeddedFile, /XFA payloads."""
    src = validate_safe_input_file(path, error_cls=error_cls)
    raw = src.read_bytes()
    if not raw.startswith(b"%PDF-"):
        _raise_err(f"[UNSAFE_PDF_HEADER] File '{src.name}' does not start with a valid %PDF- header.", error_cls)

    hits = sorted({m.group(0).decode("ascii", errors="ignore") for m in _PDF_ACTIVE_TOKEN_RE.finditer(raw)})
    warnings: list[str] = []
    if hits:
        msg = (
            f"[UNSAFE_PDF_ACTIVE_CONTENT] PDF '{src.name}' contains active/embedded tokens ({', '.join(hits)}). "
            "Quarantine this file or convert to clean tabular CSV/XLSX before processing."
        )
        if not allow_active_content:
            _raise_err(msg, error_cls)
        warnings.append(msg)
    if _PDF_URI_TOKEN_RE.search(raw):
        warnings.append(f"PDF '{src.name}' contains /URI hyperlink entries (treated as non-executable text only).")
    return warnings


def scan_xls_ole2_safety(
    path: Path,
    *,
    allow_macro_readonly: bool = False,
    error_cls: type[Exception] = SecurityGuardError,
) -> list[str]:
    """Screen legacy binary OLE2 .xls workbooks for embedded VBA/MSForms macro streams."""
    src = validate_safe_input_file(path, error_cls=error_cls)
    raw = src.read_bytes()
    ascii_markers = (b"_VBA_PROJECT", b"VBA_PROJECT", b"Auto_Open", b"Workbook_Open", b"MSForms", b"\x00VBA\x00")
    utf16_words = ("_VBA_PROJECT", "VBA", "Macros", "Auto_Open", "Workbook_Open", "MSForms")
    hits: set[str] = set()
    for m in ascii_markers:
        if m in raw:
            hits.add(m.decode("ascii", errors="ignore").strip("\x00"))
    for w in utf16_words:
        if w.encode("utf-16-le") in raw:
            hits.add(w)
    if hits:
        found = ", ".join(sorted(hits))
        if not allow_macro_readonly:
            _raise_err(
                f"[MACRO_DETECTED_XLS] Binary .xls file '{src.name}' contains embedded VBA/macro markers ({found}). "
                "Quarantine or export clean CSV/XLSX, or pass --allow-macro-readonly to parse cell values read-only via xlrd.",
                error_cls,
            )
        return [
            f"Binary .xls '{src.name}' contains embedded VBA/macro markers ({found}); read-only xlrd cell extraction forced via --allow-macro-readonly."
        ]
    return []


def scan_html_safety(
    raw_bytes: bytes,
    filename: str,
    *,
    error_cls: type[Exception] = SecurityGuardError,
) -> None:
    """Reject HTML-disguised .xls exports containing embedded scripts or active event handlers."""
    m = _HTML_ACTIVE_TOKEN_RE.search(raw_bytes)
    if m:
        tok = m.group(0).decode("ascii", errors="replace")
        _raise_err(
            f"[UNSAFE_HTML_ACTIVE_CONTENT] HTML table export '{filename}' contains disallowed active token '{tok}'.",
            error_cls,
        )


def compile_safe_regex(
    pattern: str,
    label: str = "regex",
    *,
    error_cls: type[Exception] = SecurityGuardError,
) -> re.Pattern[str]:
    """Validate pattern length and reject nested-quantifier ReDoS patterns before re.compile."""
    text = str(pattern or "")
    if len(text) > MAX_REGEX_LENGTH:
        _raise_err(
            f"[UNSAFE_REGEX] Pattern for {label} exceeds {MAX_REGEX_LENGTH}-character safety limit ({len(text)} chars).",
            error_cls,
        )
    if _NESTED_QUANTIFIER_RE.search(text) or _REPEATED_QUANTIFIER_RE.search(text):
        _raise_err(
            f"[UNSAFE_REGEX] Disallowed nested or repeated quantifier in {label} (potential ReDoS).",
            error_cls,
        )
    try:
        return re.compile(text, re.IGNORECASE)
    except re.error as exc:
        _raise_err(f"[INVALID_REGEX] Invalid regex for {label}: {exc}", error_cls)


# Build secret detection patterns dynamically so this file does not trip its own self-audit scan.
_SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr" + r")_[A-Za-z0-9]{20,}\b")),
    ("github_fine_pat", re.compile(r"\b" + "github_" + "pat_[A-Za-z0-9_]{20,}\b")),
    ("aws_access_key", re.compile(r"\b" + "AKIA" + r"[0-9A-Z]{16}\b")),
    ("openai_or_api_key", re.compile(r"\bsk-" + r"[A-Za-z0-9_-]{24,}\b")),
    ("private_key_pem", re.compile(r"-----BEGIN " + r"(?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----")),
]

_FORBIDDEN_AST_CALLS = {"eval", "exec", "compile", "__import__"}
_FORBIDDEN_MODULE_CALLS = {
    ("pickle", "load"),
    ("pickle", "loads"),
    ("marshal", "loads"),
    ("yaml", "load"),
    ("yaml", "unsafe_load"),
    ("tempfile", "mktemp"),
    ("os", "system"),
    ("os", "popen"),
}
_FORBIDDEN_RUNTIME_IMPORTS = frozenset(
    {"urllib", "requests", "http", "socket", "ftplib", "smtplib", "aiohttp", "httpx"}
)
# Two installed modules may use the network, each through one caller. feedback_transport sends a validated report
# after maker_feedback has checked the user's current, destination-specific consent. update_transport downloads
# published release files after self_update has checked that the owner chose to look for updates.
_NETWORK_MODULES = {
    "feedback_transport": ("scripts/maker_feedback.py", "forbidden_feedback_transport_import",
                           "Only the consent-aware product feedback command may import the feedback transport."),
    "update_transport": ("scripts/self_update.py", "forbidden_update_transport_import",
                         "Only the updater, which follows the owner's choice, may import the update transport."),
}
_TRANSPORT_IMPORTS = {
    "urllib.error": frozenset({"URLError"}),
    "urllib.parse": frozenset({"urlsplit"}),
    "urllib.request": frozenset({"HTTPRedirectHandler", "Request", "build_opener"}),
}


def _iter_repo_files(repo_root: Path) -> list[Path]:
    git_dir = repo_root / ".git"
    if git_dir.exists():
        proc = subprocess.run(
            ["git", "ls-files"],
            cwd=str(repo_root),
            capture_output=True,
            text=True,
        )
        if proc.returncode == 0:
            files = [repo_root / line.strip() for line in proc.stdout.splitlines() if line.strip()]
            return [p for p in files if p.is_file()]
    out: list[Path] = []
    for p in repo_root.rglob("*"):
        if any(part in {".git", "__pycache__", ".venv", ".pytest_cache"} for part in p.parts):
            continue
        if p.is_file():
            out.append(p)
    return sorted(out)


def snapshot_files(root: Path) -> dict[str, str]:
    """Hash installed content, including local guides, without following redirected files."""
    files = {}
    base = root.resolve()
    for path in base.rglob("*"):
        rel = path.relative_to(base)
        if "__pycache__" in rel.parts or rel.as_posix() == INSTALL_RECEIPT:
            continue
        if path.resolve() != path:
            raise ValueError("A file in the installed package was redirected.")
        if path.is_file():
            with path.open("rb") as stream:
                files[rel.as_posix()] = hashlib.file_digest(stream, "sha256").hexdigest()
    return files


def verify_snapshot(root: Path) -> dict[str, object]:
    """A local comparison can detect drift but cannot authenticate its own publisher."""
    receipt = root.resolve() / INSTALL_RECEIPT
    if not receipt.exists():
        return {"status": "no_install_record"}
    try:
        if receipt.resolve() != receipt or receipt.stat().st_size > 1024 * 1024:
            raise ValueError
        saved = json.loads(receipt.read_text(encoding="utf8"))
        if not isinstance(saved, dict) or not isinstance(saved.get("files"), dict):
            raise ValueError
        actual = snapshot_files(root)
        expected = saved["files"]
        changed = sorted(k for k in set(expected) | set(actual) if actual.get(k) != expected.get(k))
        return {"status": "changed" if changed else "matches_install_record", "file_count": len(actual),
                "changed_count": len(changed), "changed_files": changed[:10],
                "source": saved.get("source"), "publisher_authenticated": False}
    except (OSError, ValueError, RuntimeError):
        return {"status": "unreadable_install_record"}


def _storage_status(path: Path) -> dict[str, Any]:
    """Report mount facts separately from permissions. Never probe by creating files."""
    try:
        mode = path.stat().st_mode
        query = getattr(os, "statvfs", None)
        readonly_flag = getattr(os, "ST_RDONLY", None)
        readonly = bool(query(path).f_flag & readonly_flag) if query and readonly_flag is not None else None
        return {"mount_read_only": readonly, "posix_other_write_bit": bool(mode & stat.S_IWOTH) if os.name == "posix" else None,
                "host_access_verified": False}
    except OSError:
        return {"status": "unavailable", "host_access_verified": False}


def run_self_audit(repo_root: Path) -> dict[str, Any]:
    """Audit runtime Python scripts via AST and repository files for Trojan Source / secrets."""
    root = repo_root.resolve()
    scripts_dir = root / "scripts"
    findings: list[dict[str, Any]] = []
    snapshot = verify_snapshot(root)
    if snapshot["status"] in {"changed", "unreadable_install_record"}:
        findings.append({"kind": "installation_drift", "file": "INSTALLATION.json", "line": 1,
                         "detail": "Compare with the trusted source before using this copy."})
    if not scripts_dir.is_dir() or not any(scripts_dir.rglob("*.py")):
        findings.append({"kind": "missing_skill", "file": "scripts", "line": 1,
                         "detail": "Select the installed FinDet folder or repository root."})
    scanned_scripts = 0
    scanned_files = 0

    for py_path in sorted(scripts_dir.rglob("*.py")):
        scanned_scripts += 1
        rel = str(py_path.relative_to(root)).replace("\\", "/")
        try:
            if py_path.resolve() != py_path:
                raise ValueError
            tree = ast.parse(py_path.read_text(encoding="utf-8"), filename=str(py_path))
        except (OSError, SyntaxError, ValueError, RuntimeError):
            findings.append({"kind": "unreadable_script", "file": rel, "line": 1,
                             "detail": "Check for redirected, damaged or invalid scripts."})
            continue
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".", 1)[0]
                    if top in _FORBIDDEN_RUNTIME_IMPORTS:
                        findings.append({
                            "kind": "forbidden_network_import",
                            "file": rel,
                            "line": getattr(node, "lineno", 1),
                            "detail": f"Runtime script imports network library '{alias.name}'.",
                        })
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".", 1)[0]
                transport_import = (
                    rel in {f"scripts/{name}.py" for name in _NETWORK_MODULES} and node.level == 0
                    and {alias.name for alias in node.names} <= _TRANSPORT_IMPORTS.get(node.module, frozenset())
                )
                if top in _FORBIDDEN_RUNTIME_IMPORTS and not transport_import:
                    findings.append({
                        "kind": "forbidden_network_import",
                        "file": rel,
                        "line": getattr(node, "lineno", 1),
                        "detail": f"Runtime script imports from network library '{node.module}'.",
                    })
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imported = {alias.name.split(".")[-1] for alias in node.names}
                if isinstance(node, ast.ImportFrom) and node.module:
                    imported.add(node.module.split(".")[-1])
                for transport, (caller, kind, detail) in _NETWORK_MODULES.items():
                    if transport in imported and rel != caller:
                        findings.append({"kind": kind, "file": rel, "line": node.lineno, "detail": detail})
            if isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name) and node.func.id in _FORBIDDEN_AST_CALLS:
                    findings.append({
                        "kind": "forbidden_dynamic_exec",
                        "file": rel,
                        "line": getattr(node, "lineno", 1),
                        "detail": f"Call to forbidden builtin '{node.func.id}()'.",
                    })
                elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
                    pair = (node.func.value.id, node.func.attr)
                    if pair in _FORBIDDEN_MODULE_CALLS:
                        findings.append({
                            "kind": "forbidden_unsafe_api",
                            "file": rel,
                            "line": getattr(node, "lineno", 1),
                            "detail": f"Call to unsafe API '{pair[0]}.{pair[1]}()'.",
                        })
                    if pair[0] == "subprocess":
                        for kw in node.keywords:
                            if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                                findings.append({
                                    "kind": "forbidden_shell_true",
                                    "file": rel,
                                    "line": getattr(node, "lineno", 1),
                                    "detail": "subprocess call with shell=True is forbidden.",
                                })

    text_exts = {".py", ".md", ".yml", ".yaml", ".json", ".txt", ".csv"}
    for fpath in _iter_repo_files(root):
        if fpath.suffix.lower() not in text_exts and fpath.name not in {"CODEOWNERS", ".gitignore"}:
            continue
        scanned_files += 1
        try:
            if fpath.resolve() != fpath:
                raise ValueError
            content = fpath.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        except (OSError, ValueError, RuntimeError):
            findings.append({"kind": "unreadable_file", "file": fpath.relative_to(root).as_posix(), "line": 1,
                             "detail": "Review inaccessible or redirected content."})
            continue
        rel = str(fpath.relative_to(root)).replace("\\", "/")
        if _BIDI_CONTROL_RE.search(content):
            findings.append({
                "kind": "trojan_source_bidi_control",
                "file": rel,
                "line": 1,
                "detail": "Literal Unicode bidirectional control character detected.",
            })
        for sname, spat in _SECRET_PATTERNS:
            m = spat.search(content)
            if m:
                findings.append({
                    "kind": "potential_committed_secret",
                    "file": rel,
                    "line": content[: m.start()].count("\n") + 1,
                    "detail": f"Potential secret pattern '{sname}' matched.",
                })

    passed = len(findings) == 0
    return {
        "status": "passed" if passed else "failed",
        "passed": passed,
        "repo_root": str(root),
        "installation": snapshot,
        "skill_storage": _storage_status(root),
        "workspace_storage": (_storage_status(Path(os.environ["FINDET_WORKSPACE"]))
                              if os.environ.get("FINDET_WORKSPACE") else {"status": "not_configured"}),
        "limits": "Local checks cannot attest the publisher or host access. Check host permissions for shared or mounted folders.",
        "scripts_audited": scanned_scripts,
        "repo_files_scanned": scanned_files,
        "finding_count": len(findings),
        "findings": findings,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="FinDet security guards and offline codebase self-audit.")
    parser.add_argument("--self-audit", action="store_true", help="Run AST & repo secret/bidi static self-audit.")
    parser.add_argument("--root", default="", help="Optional repository/skill root directory.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.self_audit:
        parser.print_help()
        return 0
    root = Path(args.root).expanduser().resolve() if args.root else Path(__file__).resolve().parent.parent
    result = run_self_audit(root)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
