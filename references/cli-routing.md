# FinDet CLI Decision & Routing Guide

Always run scripts via `python "<SKILL_DIR>/scripts/..."` (never assume `cwd` is the FinDet repository). Inspect unknown files before mapping or running checks.

| User Task or File Format | Command / Tool & Key Flags | Playbook to Load |
| --- | --- | --- |
| **Inspect unknown CSV / TSV / XLSX / JSON** | `map_table.py inspect --input "<file>" [--sheet Name]` -> check `encoding_detected`, `suggested_skip_rows`, `suggested_column_map`, `suggested_amount_options`, `suggested_date_format` (`ambiguous_dmy_or_mdy` -> ask user!), `suggested_currency_hint` | Smallest matching playbook |
| **Map messy CSV / XLSX or merge monthly CSVs** | `map_table.py map --input "<f1>" [--input "<f2>" ...] --out "<working/out.csv>"` using `--profile-dir` + `--preset` OR `--skip-rows`, `--columns-json`, `--date-col`, `--date-format`, `--debit-col`/`--credit-col` OR `--amount-col`/`--dr-cr-col`, `--require-cols`, `--drop-row-regex`, `--case-dir` | `monthly-founder-review.md` |
| **Legacy binary `.xls` or digital `.pdf` export** | Check first via `extract_optional.py check`. Ask user before installing `requirements-optional.txt`, then run `extract_optional.py xls-to-csv` or `pdf-extract` into `<case-dir>/working/` | Same as source type |
| **Load / save company memory & rule recipes** | `profile_manager.py init \| show \| save-mapping \| add-exception \| save-recipe` | `monthly-founder-review.md` |
| **Initialize / track anti-gap case state** | `case_manager.py init \| add-evidence \| record-input \| upsert-task \| add-hypothesis \| upsert-finding \| check-gaps --json \| resume --json` | All multi-step tasks |
| **GSTR-2B JSON/XLSX vs Purchase Register** | `verify_checks.py gst-itc --books "<working/books.csv>" --gstr2b "<gstr2b.json\|csv>" --tolerance 1.00 --default-currency INR --case-dir "<dir>"` | `gst-itc-reconciliation.md` |
| **Duplicates, bank/TDS/PG tie-out, vendor bank, burn/ageing, custom rules** | `verify_checks.py duplicates \| match --deduction-rates 0.01,0.02,0.10,0.0236 \| vendors \| completeness \| discrepancies \| spend-summary --cash-daily-limit 10000 \| custom-rules` (use `--out "<file.json>" --max-stdout-findings 10` on large datasets) | `vendor-payments.md`, `revenue-receivables.md`, or `monthly-founder-review.md` |
| **Rank, deduplicate & challenge leads** | `triage.py --input "<check1.json>" [--input ...] --playbook "<slug>" --case-dir "<dir>"` | Active playbook |
| **Generate Markdown + Excel audit deliverables** | `case_manager.py check-gaps --case-dir "<dir>" --json` then `case_manager.py report --case-dir "<dir>" --xlsx` (uses `export_excel.py`, including `Vendor_Followup` sheet for GST runs) | Checkpoint / Final report |
