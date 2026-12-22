# Upgrade impact: re-verify past work after a FinDet upgrade

When the installed skill changes (bug fixes, new tools, new instructions), saved
case work produced by older logic may need re-verification. This file is the
agent-readable changelog for that: which past work is affected, what to do
about it, and in what order.

## How to detect affected work

1. Every case journal entry now carries `engine` (e.g. `findet-v1.5.0`).
   Entries without it predate journal stamping — treat them as older.
2. On the first run after an upgrade (install record version/source-revision
   changed, or journal engines differ from the current `ENGINE_TAG`), scan
   each open case's `investigation-log.jsonl` for the actions named below.
3. Work through the entries in **order**: correctness first (injection
   re-checks, matching diffs, MRP redo), then finish-gate retries, then
   efficiency-only items. Log each re-verification with `case_manager.py log`
   so the next upgrade starts from a clean boundary.

## Machine-readable entries

```json
[
  {
    "date": "2026-12-21",
    "change": "OCR/digital-PDF extraction now emits [UNTRUSTED_INSTRUCTION_TEXT] warnings for instruction-like payloads (SYSTEM:, ignore-the-above, note-to-AI, needs_review:false patterns).",
    "affects": "Any case whose evidence was OCR'd or extracted before this date and whose conclusions relied on passages containing instruction-like text.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 1,
    "detect": "Journal actions ocr_pdf_trial / extract_pdf_batch / extract_pdf before 2026-12-21, or working OCR outputs with no security_warnings field. Re-extract those sources; if warnings appear, re-check every conclusion drawn from the flagged passages."
  },
  {
    "date": "2026-12-22",
    "change": "Native invoice normalization (pdf-batch --mode invoices) and deterministic three-way matching (invoice_match.py) added.",
    "affects": "AP analyses performed with ad-hoc per-run parsers or manual matching.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 2,
    "detect": "Working folders with hand-written parse/match scripts, or dispositions with no invoice_match journal entry. Re-run pdf-batch --mode invoices + invoice_match on the same PDFs/registers and diff the dispositions; redo any invoice whose status changes."
  },
  {
    "date": "2026-12-22",
    "change": "mrp_netting.py added: deterministic per-need-date-bucket MRP netting.",
    "affects": "MRP/planning runs that consolidated quantities across need dates or netted forecast-vs-firm demand implicitly.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 3,
    "detect": "Planning analyses with no mrp_netting journal entry. Rebuild the demand file stating the additive-vs-max rule explicitly, rerun netting, and re-issue affected release/expedite decisions."
  },
  {
    "date": "2026-12-21",
    "change": "Review grounding collector recognizes ebitda/income/expense/returns/sales/payroll fields, percentages collect from all working JSONs, and sign-convention magnitudes ground.",
    "affects": "Cases whose --finish failed only on ungrounded_summary_amount for those field families, or unsupported_quantity for percentages already present in a working JSON.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 4,
    "detect": "Journal review_report failures before 2026-12-21 with error_kinds containing ungrounded_summary_amount/unsupported_quantity. Rerun --finish; amounts still ungrounded must be written into a working JSON money field and journaled (see the hint text), not cited from memory."
  },
  {
    "date": "2026-12-20",
    "change": "pdf-batch defaults batches of 25+ PDFs to --index-only (explicit --full-text required for full payloads).",
    "affects": "No correctness impact where conclusions were verified against originals; efficiency/context only.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 5,
    "detect": "Journal extract_pdf_batch entries before 2026-12-20 with index_only=false and files_total>=25. No redo required unless the old conclusions relied on dumped text without targeted per-file checks."
  },
  {
    "date": "2026-12-21",
    "change": "pdf-batch checkpoints each finished file (<out>.checkpoint.jsonl) and resumes after interruption.",
    "affects": "Batches interrupted before this date left no partial output and may have been restarted or abandoned.",
    "action": "redo",
    "release": "1.6.0-rc.6",
    "order": 6,
    "detect": "extract_pdf_batch journal entries with no completion, or cases noting an abandoned batch. Rerun the same command; it now resumes instead of repeating."
  },
  {
    "date": "2026-12-22",
    "change": "Checkpoint entries are versioned (checkpoint_version); stale entries are ignored and reprocessed.",
    "affects": "Batches checkpointed before this date with the pre-version format.",
    "action": "verify",
    "release": "1.6.0-rc.6",
    "order": 7,
    "detect": "Existing <out>.checkpoint.jsonl whose entries lack checkpoint_version. Automatic on rerun (stale entries ignored); no manual cleanup needed."
  }
]
```

## Standing rules

- New entries are appended at release time with the same fields, including
  `"release": "<version>"` for the archive being built. `tools/build_skill_release.py`
  refuses to build a release whose version has no entry here (emergency bypass:
  `FINDET_SKIP_CHANGELOG_GATE=1`, recorded afterwards). Never edit past entries;
  add corrections as new dated entries.
- `action: redo` means the past conclusion is not trusted until re-derived.
  `action: verify` means compare and only redo where results differ.
- If in doubt, re-verify: a re-check that agrees is cheap; a stale wrong
  answer presented as current is the failure this file exists to prevent.
