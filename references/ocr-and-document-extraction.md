# OCR, `.xlsb`, & Document Extraction Strategy (Tiered Architecture)

FinDet keeps its core pure Python 3.11+ standard library (`~250 KB`) so small-team installs stay fast and portable. Heavy multi-GB vision models are **never bundled**. Instead, FinDet uses a four-tier extraction escalation ladder and asks explicit user permission before installing optional libraries or sending files to external tools.

---

## 1. The Four Extraction Tiers

| Tier | Formats Covered | Package / Tool | Install Path | Default Status |
| --- | --- | --- | --- | --- |
| **Tier 1: Built-in Stdlib Core** | `.csv`, `.tsv`, `.json`, `.jsonl`, `.xlsx`, `.xlsm`, `.ods`, HTML `.xls`, Excel 2003 XML `.xls` | Python stdlib (`csv`, `json`, `zipfile`, `xml.etree.ElementTree`, `html.parser`) | Included (`install_skill.py`) | **Always Active** |
| **Tier 2: Standard Document Pack** | Binary BIFF `.xls`, digital/password `.pdf`, binary `.xlsb`, fast `>= 2 MB` Excel streaming | `xlrd>=2.0.1`, `pdfplumber>=0.11.0`, `python-calamine>=0.2.0` (MIT) | `install_skill.py --with-doc-libs` (`requirements-optional.txt`) | **Optional (Ask User)** |
| **Tier 3: Opt-In Trial Local CPU OCR** | Simple scanned image PDFs (printed invoices/statements without a text layer) | `pypdfium2>=4.25.0`, `rapidocr-onnxruntime>=1.3.0`, `pillow>=10.0.0`, `numpy>=1.24.0` (~150–250 MB) | `install_skill.py --with-ocr-trial` (`requirements-ocr-trial.txt`) | **Opt-In Trial Only (Explicit Permission)** |
| **Tier 4: External Layout / OCR-VLM Tools** | Skewed phone photos, complex multi-level Tally/GST grids, handwriting, bilingual receipts | External CLI/server/API tools evaluated below (NOT bundled in FinDet) | User runs separately or authorizes workflow | **Not Bundled (Evaluate First)** |

---

## 2. How to Run Tier 2 (`.xlsb`) and Tier 3 (`--ocr-trial`)

- **`.xlsb` & large `.xlsx`/`.xlsm`:** Once `requirements-optional.txt` (`python-calamine`) is installed, `map_table.py inspect|map` automatically reads `.xlsb` and accelerates `>= 2 MB` `.xlsx`/`.xlsm` sheets (falling back cleanly to stdlib on failure). Standalone conversion is available via:
  ```powershell
  python "<SKILL_DIR>/scripts/extract_optional.py" xlsb-to-csv --input "<book.xlsb>" --out "<working/book.csv>"
  ```
- **Scanned PDF Trial CPU OCR (only after explicit user consent):**
  ```powershell
  python "<SKILL_DIR>/scripts/install_skill.py" --with-ocr-trial
  python "<SKILL_DIR>/scripts/map_table.py" inspect --input "<scan.pdf>" --ocr-trial
  python "<SKILL_DIR>/scripts/map_table.py" map --input "<scan.pdf>" --ocr-trial --out "<working/scan.csv>"
  # Or preview raw OCR text lines per page first:
  python "<SKILL_DIR>/scripts/extract_optional.py" ocr-pdf --input "<scan.pdf>" --out "<working/ocr.json>"
  ```
- **Mandatory OCR safety tag:** Every OCR extraction surfaces `[TRIAL_OCR]` in `conversion_notice` (`map_table.py`) and sets `"experimental_trial_ocr": true` (`extract_optional.py ocr-pdf`). Always inform the user that OCR text—especially digits `0/O`, `1/7`, `3/8`, decimal dots, and merged table columns—must be verified against original invoices or bank CSV/JSON exports before treating discrepancies as finalized facts.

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

1. **Always check simpler portal exports first:** If `map_table.py inspect` stops with `[SCANNED_PDF_UNSUPPORTED]`, ask the user first whether they can download native `.csv`, `.xlsx`, `.xlsb`, or `.json` (GSTR-2B JSON, bank netbanking CSV/XLSX, Tally XML/Excel export). Native structured exports are zero-error compared to OCR.
2. **Never auto-install OCR packages silently:** Explain the disk/dependency footprint and ask explicit user permission before running `install_skill.py --with-ocr-trial` (Tier 3) or installing any Tier 4 library.
3. **Never upload books silently:** Before recommending any hosted OCR/VLM API (`Mistral OCR`, hosted `Qwen-VL`), warn clearly about transmitting sensitive GST/bank documents off-machine and wait for explicit approval.
4. **Always verify OCR numbers deterministically:** Treat OCR-converted CSVs as unverified working extracts—immediately run `verify_checks.py discrepancies` (line-item & header footing math) and `verify_checks.py match` against bank CSVs so OCR digit misreads (`8` vs `3`, dropped decimals) surface right away instead of masquerading as vendor overbilling.
