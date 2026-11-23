# FinDet CLI Decision & Routing Guide

Always run scripts via `python "<SKILL_DIR>/scripts/..."` (never assume `cwd` is the FinDet repository). Inspect unknown files before mapping or running checks.

| User Task or File Format | Command / Tool & Key Flags | Playbook to Load |
| --- | --- | --- |
| **Inspect unknown CSV / TSV / XLSX / XLSM / ODS / XLS / PDF / JSON** | `map_table.py inspect --input "<file>" [--sheet Name] [--pdf-password PW]` -> check `detected_format`, `conversion_notice`, `encoding_detected`, `suggested_skip_rows`, `suggested_column_map`, `suggested_amount_options` (handles `Type=DR/CR`), `suggested_date_format` (including `%d/%m/%y`, `%d %b %Y`, `ambiguous_dmy_or_mdy*`), `suggested_currency_hint` | Smallest matching playbook |
| **Map messy CSV / XLSX / ODS / XLS / PDF or merge files** | `map_table.py map --input "<f1>" [--input "<f2>" ...] --out "<working/out.csv>" [--pdf-password PW]` (auto-converts `.ods`, HTML/XML/BIFF `.xls`, digital `.pdf`, `₹1,25,000/-`; always report `conversion_notices`!) | `monthly-founder-review.md` |
| **Check optional doc libs (binary `.xls` / digital `.pdf`)** | Check `install_skill.py --dry-run` or `extract_optional.py check`. If missing and binary `.xls`/`.pdf` is needed, ask user before installing via `install_skill.py --with-doc-libs` (or `requirements-optional.txt`) | Same as source type |
| **Load / save company memory & rule recipes** | `profile_manager.py init \| show \| save-mapping \| add-exception \| save-recipe` | `monthly-founder-review.md` |
| **Initialize / track anti-gap case state & save locations** | `case_manager.py init \| add-evidence \| record-input \| upsert-task \| add-hypothesis \| upsert-finding \| check-gaps --json \| resume --json` (always tell user the returned `locations`) | All multi-step tasks |
| **GSTR-2B JSON / multi-tab XLSX vs Purchase Register** | `verify_checks.py gst-itc --books "<working/books.csv>" --gstr2b "<gstr2b.json\|xlsx\|csv>" --tolerance 1.00 --default-currency INR --case-dir "<dir>"` | `gst-itc-reconciliation.md` |
| **Duplicates, bank/TDS/PG tie-out, vendor/PAN bank, burn/MSME ageing, custom rules** | `verify_checks.py duplicates \| match --deduction-rates 0.01,0.02,0.10,0.0236 \| vendors \| completeness \| discrepancies \| spend-summary --cash-daily-limit 10000 --overdue-alert-days 45 \| custom-rules` (use `--out "<file.json>" --max-stdout-findings 10` on large datasets) | `vendor-payments.md`, `revenue-receivables.md`, or `monthly-founder-review.md` |
| **2024–2026 forensic fraud red flags (with lookalike guards)** | `verify_checks.py forensics [--payments ...] [--vendors ...] [--employees ...] [--inflows ...] [--default-currency CUR]` | `references/fraud-patterns-and-false-positives.md` |
| **Rank, deduplicate & challenge leads** | `triage.py --input "<check1.json>" [--input ...] --playbook "<slug>" --case-dir "<dir>"` | Active playbook |
| **Generate Markdown + older-Office XLSX deliverables** | `case_manager.py check-gaps --case-dir "<dir>" --json` then `case_manager.py report --case-dir "<dir>" --xlsx` (emits Excel 2007+ compatible `.xlsx` with `xl/styles.xml` and reports output `locations`) | Checkpoint / Final report |
