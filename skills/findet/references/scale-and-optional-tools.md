# High-Volume SMB Scale & Optional Acceleration Tools (`duckdb` + `rapidfuzz`)

**Small companies do not mean 100 transactions a month.** An Indian SMB, D2C brand, SaaS startup, clinic chain, or retail distributor routinely exports **25,000 to 500,000+ rows** across annual Tally ledgers, Razorpay/Paytm payout batches, UPI settlement sheets, bank statements, and GSTR-2B workbooks.

FinDet's core uses the Python standard library. For a large export, first check the [available options](../playbooks/analysis-options.md) and [current package requirements](../requirements-scale.txt). Use an existing tool where it fits. Install only with approval.

---

## 1. When to Evaluate & Offer `--with-scale-libs`

Treat these as reasons to check whether a tool would help. Avoid setup when a smaller export or an existing system can already answer the question.
- `map_table.py inspect` reports `"total_rows" >= 25000` (`"scale_advisory"` is automatically populated on `cmd_inspect` output).
- Vendor master / ledger deduplication exceeds **~500 distinct vendors** or takes several seconds under `difflib.SequenceMatcher`.
- You need fast cross-file slicing, pre-aggregation, monthly rollups, or candidate narrowing across large `.csv`, `.jsonl`, or `.parquet` exports before passing anomalies to `verify_checks.py`.

If the user declines installing external packages, FinDet still works in pure stdlib Python (combining `python-calamine` when available for Excel or chunked CSV splits cleanly).

---

Run `extract_optional.py capacity --input <file> --case-dir <case>` with each input. A hold means narrow the scope, avoid loading the full file or seek a different authorized machine. A pass is an estimate. The local DuckDB runner sets at most two threads, a 512 MiB engine memory budget, 1 GiB of scratch space within the authorized workspace and a two-minute interruption timer. Without a workspace it disables spill space. Output size is checked during query retrieval. These are conservative product defaults. A [DuckDB memory limit](https://duckdb.org/docs/stable/guides/performance/oom) does not cap every allocation. Use a resource-limited container for uncertain expansion. Do not treat a truncated slice as proof of completeness.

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
2. Check available tools with `extract_optional.py check`. Tell the user if a missing tool changes the result or requires a decision. Follow the [analysis options](../playbooks/analysis-options.md) for capacity and approval. Run installer options such as `--dependencies-only --with-scale-libs` only with approval in a maintenance session outside the investigation. Keep outputs under the private case’s `working/` folder.
