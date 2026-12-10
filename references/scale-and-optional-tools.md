# High-Volume SMB Scale & Optional Acceleration Tools (`duckdb` + `rapidfuzz`)

**Small companies do not mean 100 transactions a month.** An Indian SMB, D2C brand, SaaS startup, clinic chain, or retail distributor routinely exports **25,000 to 500,000+ rows** across annual Tally ledgers, Razorpay/Paytm payout batches, UPI settlement sheets, bank statements, and GSTR-2B workbooks.

FinDet keeps its core **100% pure Python 3.11+ stdlib** (`Decimal`-only, zero mandatory third-party packages) and exposes an **optional MIT-licensed scale pack** (`requirements-scale.txt`: `duckdb>=1.1.0` + `rapidfuzz>=3.9.0`) that the executing agent should evaluate and install on explicit user approval whenever dataset volume warrants it.

---

## 1. When to Evaluate & Offer `--with-scale-libs`

Ask the user for permission to install the optional scale pack (`python "<SKILL_DIR>/scripts/install_skill.py" --with-scale-libs`) whenever any of these signals appear:
- `map_table.py inspect` reports `"total_rows" >= 25000` (`"scale_advisory"` is automatically populated on `cmd_inspect` output).
- Vendor master / ledger deduplication exceeds **~500 distinct vendors** or takes several seconds under `difflib.SequenceMatcher`.
- You need fast cross-file slicing, pre-aggregation, monthly rollups, or candidate narrowing across large `.csv`, `.jsonl`, or `.parquet` exports before passing anomalies to `verify_checks.py`.

If the user declines installing external packages, FinDet still works in pure stdlib Python (combining `python-calamine` when available for Excel or chunked CSV splits cleanly).

---

## 2. How Each Optional Tool Works

### A. `rapidfuzz` (MIT, C++/SIMD fuzzy string matching)
- **Active immediately once installed—no separate CLI flag needed.**
- `finmath.id_similarity()` and `finmath.name_similarity()` automatically switch from stdlib `difflib.SequenceMatcher` to `rapidfuzz.fuzz.ratio` and `rapidfuzz.fuzz.token_sort_ratio` (`fuzzy_backend()` reports `"rapidfuzz"` vs `"stdlib_difflib"`).
- Uses `max(ratio, token_sort_ratio)` (never `token_set_ratio`, avoiding false matches between short prefixes like `"Acme"` and `"Acme Hardware Supplies"`), accelerating `duplicates`, `forensics` vendor impersonation checks, and `triage`.

### B. `duckdb` (MIT, in-process columnar SQL via `extract_optional.py`)
- Never mutates source files (`:memory:` connection reading CSV/JSON/JSONL/Parquet directly via `read_csv_auto` / `read_json_auto` / `read_parquet`).
- **Two CLI commands in `scripts/extract_optional.py`:**
  1. **`duckdb-profile`** — fast schema, row count, min/max dates, monthly sums (`DECIMAL(18,2)`), top 10 vendors, and exact duplicate candidate count:
     ```powershell
     python "<SKILL_DIR>/scripts/extract_optional.py" duckdb-profile `
       --input "<bank_annual.csv>" `
       --date-col "Tran Date" --vendor-col "Particulars" --amount-col "Debit" --invoice-col "Ref No" `
       --out "<working/profile_summary.json>" --case-dir "<case-dir>"
     ```
  2. **`duckdb-query`** — strictly read-only (`SELECT`, `WITH`, `DESCRIBE`, `SUMMARIZE` only; stacked statements and DDL/DML/COPY/ATTACH/INSTALL/PRAGMA keywords are blocked) to extract targeted subsets or joins into CSV/JSON for exact `Decimal` verification:
     ```powershell
     python "<SKILL_DIR>/scripts/extract_optional.py" duckdb-query `
       --table bills="<working/bills_200k.csv>" `
       --table pay="<working/bank_200k.csv>" `
       --sql "SELECT b.* FROM bills b LEFT JOIN pay p ON b.invoice_no = p.invoice_ref WHERE p.payment_id IS NULL" `
       --limit 50000 --out "<working/unmatched_candidates.csv>" --case-dir "<case-dir>"
     ```

---

## 3. Verification Discipline on Large Ledgers
1. **Use DuckDB to profile, join, and narrow; use `verify_checks.py` for statutory & `Decimal` proof.** Whenever monetary sums matter, cast inside DuckDB with `DECIMAL(18, 2)` (never `DOUBLE`/`FLOAT`) and run `verify_checks.py` (`gst-itc`, `match`, `duplicates`, `vendors`, `forensics`, `cfo-cashflow`) on the targeted slices or mapped tables to preserve exact `file:row` citations and `lookalikes_filtered` protection.
2. **Surface tool usage transparently:** Tell the user when `duckdb` or `rapidfuzz` is missing vs active (`extract_optional.py check` / `install_skill.py --dry-run`), get explicit approval before `--with-scale-libs`, and keep all `--out` files inside the private `<case-dir>/working/` folder.
