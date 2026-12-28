# OCR, `.xlsb`, & Document Extraction Strategy (Tiered Architecture)

For a digital PDF, `extract_optional.py pdf-extract --input <file> --out <rows.json>` chooses tables or text lines using the inspection rules, preserving multi-column layout spacing and splitting stacked multi-row cells when aligned columns share row boundaries (`pdfplumber`, falling back cleanly to `pypdfium2` when installed). For folders with multiple PDFs, run `extract_optional.py pdf-batch --input "<folder>" --out "<case>/working/pdf_batch.jsonl" --case-dir "<case>"` in one pass; batches of 25+ PDFs default to index-only screening (pass `--full-text` only for a deliberate bounded subset, then pull targeted text per file). Read the returned mode and check pages without rows. For a fixed schema specify `--mode tables` or `--mode lines`. An empty table result means that extraction method did not recover rows. Try lines before considering OCR. Match the original page, column, scale and sign before relying on any number.

FinDet keeps its core pure Python 3.11+ standard library (`~250 KB`) so small-team installs stay fast and portable. Heavy multi-GB vision models are **never bundled**. Instead, FinDet uses a four-tier extraction escalation ladder and asks explicit user permission before installing optional libraries or sending files to external tools.

---

### If a reader fails

Use an available page-aware reader or view the original pages. For an authorized private output folder, use `python -B "<SKILL_DIR>/scripts/extract_optional.py" pdf-extract --input "<original.pdf>" --out "<private>/statement-rows.json"` with the approved folder as `FINDET_WORKSPACE`. Pick a distinct output for each source and revision. Read the returned page count, gaps and rows. A missing command is a reader problem. Raw PDF strings may include hidden, superseded or unrelated amounts. Never use them to establish a transaction. If page access fails, identify the unread scope, request the smallest usable export and continue independent checks. In a read-only session use a permitted in-memory reader or page view without creating files.

### Check what was actually read

Compare expected files, pages, sheets and rows with the results. For a batch, read `coverage_status`, `pages_needing_visual_review`, skipped counts and the per-file errors. For a single PDF inspect `pages_without_rows`. A reader can return successfully with an unread page. An index is for screening, a subset covers only selected records, and even a page with text may contain an unread image. Check the original or an independent control total. List unresolved locations and affected amounts in the same review.

After interruption use the same private checkpoint and requested mode. A changed file, path, extraction mode, table option or output depth requires a fresh read. Failed reads are retried. To recheck a partially read original with a different reader, use `--no-checkpoint` and a separate output. Keep earlier versions private. A changed-since run omits earlier successes, so consult those results before making a full-period claim. Continue unaffected checks and avoid treating unread entries as zero.

## 1. The Four Extraction Tiers

| Tier | Formats Covered | Package / Tool | Install Path | Default Status |
| --- | --- | --- | --- | --- |
| **Tier 1: Built-in Stdlib Core** | `.csv`, `.tsv`, `.json`, `.jsonl`, `.xlsx`, `.xlsm`, `.ods`, HTML `.xls`, Excel 2003 XML `.xls`, `.docx`, `.docm`, legacy `.doc` (Word documents; `.doc` covers Word 97-2003; macros and embedded objects are never opened; password-protected Word files are refused) | Python stdlib (`csv`, `json`, `zipfile`, `xml.etree.ElementTree`, `html.parser`) | Included (`install_skill.py`) | **Always Active** |
| **Tier 2: Standard Document Pack** | Binary BIFF `.xls`, digital/password `.pdf`, binary `.xlsb`, fast `>= 2 MB` Excel streaming | `xlrd>=2.0.1`, `pdfplumber>=0.11.0`, `python-calamine>=0.2.0` (MIT) | `install_skill.py --dependencies-only --with-doc-libs` (`requirements-optional.txt`) | **Optional (Ask User)** |
| **Tier 3: Opt-In Trial Local CPU OCR** | Simple scanned image PDFs (printed invoices/statements without a text layer); photographs or scans of printed invoices, receipts, cheques or statements (`.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.tiff`, `.tif`; multi-page TIFF; HEIC photos need export as JPEG); straight printed pages read best, skewed/handwriting/bilingual layouts need Tier 4 | `pypdfium2>=4.25.0`, `rapidocr-onnxruntime>=1.3.0`, `pillow>=13.0.0`, `numpy>=1.24.0` (~150–250 MB) | `install_skill.py --dependencies-only --with-ocr-trial` (`requirements-ocr-trial.txt`) | **Opt-In Trial Only (Explicit Permission)** |
| **Tier 4: External Layout / OCR-VLM Tools** | Skewed phone photos, complex multi-level Tally/GST grids, handwriting, bilingual receipts | External CLI/server/API tools evaluated below (NOT bundled in FinDet) | User runs separately or authorizes workflow | **Not Bundled (Evaluate First)** |

---

## 2. How to Run Tier 2 (`.xlsb`) and Tier 3 (`--ocr-trial`)

- **`.xlsb` & large `.xlsx`/`.xlsm`:** Once `requirements-optional.txt` (`python-calamine`) is installed, `map_table.py inspect|map` automatically reads `.xlsb` and accelerates `>= 2 MB` `.xlsx`/`.xlsm` sheets (falling back cleanly to stdlib on failure). Standalone conversion is available via:
  ```powershell
  python "<SKILL_DIR>/scripts/extract_optional.py" xlsb-to-csv --input "<book.xlsb>" --out "<working/book.csv>"
  ```
- **Scanned PDFs and printed images Trial CPU OCR (only after explicit user consent):**
  ```powershell
  python "<SKILL_DIR>/scripts/install_skill.py" --dependencies-only --with-doc-libs --with-ocr-trial
  python "<SKILL_DIR>/scripts/map_table.py" inspect --input "<scan.pdf>" --ocr-trial
  python "<SKILL_DIR>/scripts/map_table.py" inspect --input "<receipt-photo.jpg>" --ocr-trial
  # Save the mapping below as ocr-lines.json in the current folder first.
  python "<SKILL_DIR>/scripts/map_table.py" map --input "<scan.pdf>" --ocr-trial --columns-json "@ocr-lines.json" --out "<working/scan.csv>"
  python "<SKILL_DIR>/scripts/map_table.py" map --input "<scan.png>" --input "<scan2.tiff>" --ocr-trial --columns-json "@ocr-lines.json" --out "<working/images.csv>"
  # Or preview raw OCR text lines per page first:
  python "<SKILL_DIR>/scripts/extract_optional.py" ocr-pdf --input "<scan.pdf>" --out "<working/ocr.json>"
  ```
  For PDFs, include `--with-doc-libs` so FinDet can look for selectable text before using OCR. For images alone, `--with-ocr-trial` is sufficient. If `inspect` shows the OCR line headers `Page`, `Line`, `Text` and `Confidence`, use this `ocr-lines.json`. FinDet adds `source_file` and `source_row` automatically. If `inspect` shows a digital table or a different layout, map the inspected headers instead.

  ```json
  {"page": "Page", "line": "Line", "text": "Text", "confidence": "Confidence"}
  ```
- **Mandatory OCR safety tag:** Every OCR extraction surfaces `[TRIAL_OCR]` in `conversion_notice` (`map_table.py`) and sets `"experimental_trial_ocr": true` (`extract_optional.py ocr-pdf`). Always inform the user that OCR text—especially digits `0/O`, `1/7`, `3/8`, decimal dots, and merged table columns—must be verified against original invoices or bank CSV/JSON exports before treating discrepancies as finalized facts.

**Legacy Word evidence.** Use `map_table.py inspect --input "<document.doc>"` on the original Word 97–2003 file. FinDet reads the main body locally and gives paragraphs and recovered table rows line numbers that report review can resolve. Where FinDet cannot verify the row boundaries, use the readable text and check the original layout before mapping columns or relying on numeric joins. For a Word 95 or earlier file, ask for a `.docx` or PDF export. For an encrypted Word file, ask for an unlocked copy.

---

## 3. External OCR & OCR-VLM Landscape (Agent Reference for Evaluation)

When Tier 3 CPU OCR produces mangled columns, rotated phone captures, handwritten annotations, or dense Indian regional scripts, consult this comparison before recommending an external tool to the user:

| Engine / Model | Kind | Footprint / Hardware | Best For | Known Trade-Offs |
| --- | --- | --- | --- | --- |
| **RapidOCR (`rapidocr-onnxruntime`)** | CPU ONNX (PP-OCRv4/v5) | ~150–250 MB RAM/disk; CPU-only | Clean printed digital scans & single-column statements | Weak table structure preservation; does not understand nested multi-header GST grids |
| **PaddleOCR / PP-StructureV3** | OCR + table layout pipeline | ~500 MB–2 GB; CPU or GPU | Tabular print PDFs, Excel-like tables, multi-language print | Heavier runtime dependencies; tuning table HTML reconstruction required |
| **Docling / Granite-Docling-258M** | Layout + compact VLM (258M, IBM) | ~1–3 GB; CPU slow / small GPU fast | Structured multi-column PDFs, financial reports, tables -> JSON/Markdown | Heavy dependency tree (`torch`, transformers/docling) incompatible with zero-dep skill installs |
| **Qwen2.5-VL-7B / Qwen3-VL** | General + Doc VLM (Alibaba) | GPU (16+ GB VRAM) or hosted API | Complex receipts, stamps, handwritten Tally margins, strict JSON schema extraction | Requires local GPU server or cloud upload approval |
| **olmOCR-2** | Document VLM (~7B Qwen2.5-VL fine-tune, AllenAI) | GPU vLLM / SGLang (~16+ GB VRAM) | Dense multi-column PDFs & financial statements linearized to clean Markdown | Heavy GPU requirement; overkill for simple CSV/digital exports |
| **PaddleOCR-VL (0.9B) / DeepSeek-OCR / Chandra** | Specialized compact/compression OCR-VLMs | ~2–16 GB VRAM (GPU) | High-density pages, multi-script documents, structured layout recovery | Fast-moving ecosystem; benchmark precision on 3–5 real pages before trusting arithmetic |
| **Mistral OCR** | Managed Cloud OCR API | Cloud HTTPS API | Large mixed PDF archives when local compute is unavailable | External cloud upload of sensitive financial books; requires explicit user & compliance sign-off |

---

## 4. Executing Agent Decision Protocol

1. **Always check simpler portal exports first:** If `map_table.py inspect` stops with `[SCANNED_PDF_UNSUPPORTED]`, ask the user first whether they can download native `.csv`, `.xlsx`, `.xlsb`, or `.json` (GSTR-2B JSON, bank netbanking CSV/XLSX, Tally XML/Excel export). Native structured exports are zero-error compared to OCR. For scans or photos, say plainly: FinDet cannot read scanned pages or images until the user approves `--ocr-trial`; results are unverified until checked against the original.
2. **On `[IMAGE_OCR_UNSUPPORTED]`, `[SCANNED_PDF_UNSUPPORTED]`, `[OCR_TRIAL_MISSING]`, `[IMAGE_NO_TEXT]`, `[UNREADABLE_IMAGE]`:** check first for a digital text export; only then explain the disk/dependency footprint and ask explicit user permission before running `install_skill.py --dependencies-only --with-ocr-trial` (Tier 3). An `[UNREADABLE_IMAGE]` file needs a clearer JPEG/PNG copy; HEIC photos need export as JPEG.
3. **On `[PASSWORD_PROTECTED_WORD]`, `[PASSWORD_PROTECTED_PDF]`, `[WORD_UNRECOGNIZED]`, `[INVALID_WORD_FILE]`, `[LEGACY_WORD_UNSUPPORTED]`, `[WORD_IMAGES_ONLY]`, `[UNSAFE_XML_XXE]`, `[UNSAFE_ZIP_BOMB]`:** ask for an unlocked copy, or a `.docx`/PDF export, or a native structured export; never retry a damaged or hostile file. `[WORD_UNRECOGNIZED]` usually means the `.doc`/`.docx` is really RTF, HTML or plain text, or damaged — a re-save as `.docx` or PDF fixes it. `[LEGACY_WORD_UNSUPPORTED]` needs re-saving in any Word version as `.docx`. `[WORD_IMAGES_ONLY]` means the Word file holds pictures and no text (a screenshot or scan deck), so it cannot be read or cited: ask for the text/PDF version, or read the pages as images and map that OCR text separately.
4. **Never auto-install OCR packages silently:** Explain the disk/dependency footprint and ask explicit user permission before running `install_skill.py --dependencies-only --with-ocr-trial` (Tier 3) or installing any Tier 4 library.
5. **Never upload books silently:** Before recommending any hosted OCR/VLM API (`Mistral OCR`, hosted `Qwen-VL`), warn clearly about transmitting sensitive GST/bank documents off-machine and wait for explicit approval.
6. **Always verify OCR numbers deterministically:** Treat OCR-converted CSVs as unverified working extracts—immediately run `verify_checks.py discrepancies` (line-item & header footing math) and `verify_checks.py match` against bank CSVs so OCR digit misreads (`8` vs `3`, dropped decimals) surface right away instead of masquerading as vendor overbilling.
