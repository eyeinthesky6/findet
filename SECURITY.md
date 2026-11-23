# Security Policy

## Supported Versions

FinDet currently supports the active `main` branch and the `v1.5.x` skill release line.

| Version / Branch | Supported |
| :--- | :--- |
| `main` / `v1.5.x` | Yes |
| Earlier `v0` / `v1.0`–`v1.4` snapshots | No (upgrade to `main`) |

## Local-First Security Model

FinDet runs offline on your machine with **zero network calls** in all runtime analysis scripts (`scripts/`). Because accounting exports, vendor spreadsheets, bank PDFs, and `.xlsx`/`.xls` files can originate from external or untrusted parties, FinDet enforces layered defenses before parsing or querying data:

- **No macro or script execution:** Excel `.xlsx`/`.xlsm`/`.ods` readers parse XML data only (`zipfile` + `xml.etree.ElementTree`) with XXE (`<!DOCTYPE`/`<!ENTITY`), ZIP path-traversal, entry-count, and decompression-ratio/size caps (`scripts/security_guard.py`). Legacy binary `.xls` files with embedded VBA/MSForms macro streams fail closed with `[MACRO_DETECTED_XLS]` unless explicitly overridden read-only via `--allow-macro-readonly`. HTML-disguised `.xls` exports reject `<script>` and active event handlers.
- **PDF active-content screening:** Digital PDF extraction screens raw bytes for `/JavaScript`, `/JS`, `/OpenAction`, `/AA`, `/Launch`, `/RichMedia`, `/EmbeddedFile`, `/XFA`, `/SubmitForm`, `/GoToR`, and `/ImportData` before `pdfplumber` or OCR opens the file. Scanned image-only PDFs fail closed unless `--ocr-trial` is explicitly chosen.
- **Sandboxed local DuckDB analytics:** `extract_optional.py duckdb-query` and `duckdb-profile` block write/DDL/IO SQL keywords and external-access functions, disable community/unsigned extension autoloading, materialize authorized inputs into in-memory `TEMP TABLE`s, and lock DuckDB with `SET enable_external_access = false` and `SET lock_configuration = true` before running user SQL.
- **Adversarial text & formula defenses:** Tabular checks surface prompt-injection phrases and Trojan-Source Unicode bidirectional controls (`U+202A`–`U+202E`, `U+2066`–`U+2069`, `U+061C`) as untrusted-text warnings, and Excel export (`export_excel.py`) strips bidi controls and neutralizes formula prefixes (`=`, `+`, `-`, `@`, `\t`, `\r`, `|`).
- **Evidence immutability & pre-presentation review gate:** Registered case evidence is verified by SHA-256 hash (`case_manager.py resume` / `review_report.py`), private case/profile directories default outside Git and cloud sync, and `Atomic` POSIX writes use `0600` permissions.

## Reporting a Vulnerability

Please **do not open public GitHub issues** with exploit details or proof-of-concept payloads for unpatched vulnerabilities.

1. Use **GitHub Private Vulnerability Reporting** (`Security` tab -> `Advisories` -> `Report a vulnerability`) on `eyeinthesky6/findet`, **or** send an encrypted/direct note to the repository maintainer listed in `.github/CODEOWNERS`.
2. Include the affected script/function, reproduction steps using synthetic sample inputs (never share real confidential company ledgers or credentials), and expected vs. actual behavior.
3. Initial acknowledgment target: **within 72 hours**, with triage and fix coordination prior to any public advisory or release note.
