---
name: openbook-exam-booklet
description: >-
  Turns textbooks (scanned or text-layer PDFs), lecture slides (PPT/PPTX), Word
  handouts (DOCX/DOC), Markdown/text notes, and optional exam syllabi or past
  papers from any academic discipline into print-ready, high-density open-book
  exam booklets. Defaults to a self-contained landscape A4 two-column pocket
  booklet (with exact 2-pass internal page numbers, exam strategies, cross-chapter
  synthesis, and deduplicated A-Z index), and also supports portrait manuals
  keyed to original textbook pages, optional ★ focus weighting, and --max-pages
  density auto-tuning. Zero external skill or pip dependencies (macOS native
  Swift + Vision/PDFKit + Python stdlib).
---

# Open-Book Exam Booklet (`openbook-exam-booklet`)

## Overview

End-to-end pipeline for distilling long course materials (any discipline) into a **print-ready, searchable, grayscale-friendly A4 open-book exam booklet** with built-in anti-hallucination guardrails and zero external skill/pip dependencies.

| Mode (`--mode`) | Target Exam Scene | Page Layout | Page Citations | Best For |
| :--- | :--- | :--- | :--- | :--- |
| **`pocket` (default)** | **No textbook allowed** in exam hall | A4 **landscape**, 2-column continuous flow, ultra-dense (`normal`/`dense`/`ultra`/`micro`) | Strips original `[P.xx]` tags; injects **exact internal booklet pages** (`p.13`) via 2-pass build | Fitting a full 300+ page book into **≤40 pages** (20 duplex sheets) |
| **`full`** | Textbook allowed / comprehensive study | A4 **portrait**, single-column, generous spacing, 1 chapter per section | Keeps original textbook page badges `[P.xx]` | Full-detail reading + cross-checking original book tables |
| **`quick`** | Textbook allowed / strict page cap | A4 **portrait**, condensed (Knowledge Map + Synthesis + A–Z Index + Appendices only) | Keeps original textbook page badges `[P.xx]` | Pairing alongside the physical textbook for ultra-fast lookup |

## Zero-Dependency Architecture

- **Python 3 stdlib only** (`scripts/booklet_cli.py`) — zero `pip` installs, handles `.pptx`/`.docx` via `zipfile` + `xml.etree`, `.doc`/`.rtf` via macOS `textutil`, Markdown→HTML conversion, index deduplication, HTML templating, 2-pass orchestration, and QA.
- **macOS native Swift** (auto-compiled on first run to `/tmp/openbook_exam_booklet_bin/`, keeping this skill folder clean):
  - `scripts/ocr_pdf.swift`: `PDFKit` + `Vision` `.accurate` (`zh-Hans`, `en-US`) parallel OCR with row/column coordinate sorting (`midY`/`minX`) and resume support.
  - `scripts/pdf_tools.swift`: PDF inspection, direct text extraction, exact 2-pass internal page-map extraction, verification, PNG preview rendering, and offline `WKWebView` PDF export fallback.
  - `scripts/pinyin_sort.swift`: CoreFoundation `CFStringTransform` accurate Chinese Pinyin A–Z sorting.
- **PDF export priority**: `Microsoft Edge` → `Google Chrome` → `Chromium` → native Swift `WKWebView` fallback (`pdf_tools.swift webkit-pdf`).
- **Self-contained anti-hallucination rules**: built into [`references/anti_hallucination.md`](./references/anti_hallucination.md) — no dependency on any other skill.

## Quick Start

```bash
CLI="python3 ~/.gemini/config/skills/openbook-exam-booklet/scripts/booklet_cli.py"

# 1. Inspect / extract / OCR inputs into chapter raw text files
$CLI ingest --inputs "/path/to/textbook.pdf" --out-dir "./scratch/raw"

# 2. (Agent step) Dispatch parallel subagents to compile ch*.md + index_batch*.json
#    following references/chapter_template.md and references/anti_hallucination.md

# 3. Merge & deduplicate A-Z index (zero normalized duplicates, Pinyin sorted)
$CLI dedup-index --input-glob "./scratch/notes/index_batch*.json" \
  --output "./scratch/dedup_index.json"

# 4. Build + 2-pass exact internal page injection + optional --max-pages auto-tuning
$CLI export-pdf --notes-dir "./scratch/notes" --index "./scratch/dedup_index.json" \
  --out-dir "./out" --config "./scratch/config.json" \
  --mode pocket --two-pass --max-pages 40

# 5. Automated QA + PNG preview rendering for visual inspection
$CLI qa --pdf "./out/<stem>.pdf" --html "./out/<stem>.html" \
  --index "./scratch/dedup_index.json" --mode pocket \
  --preview-dir "./scratch/previews"
```

## 6-Stage Orchestration Workflow

### Stage 1: Ingest, OCR & Chapter Verification
1. Always copy external user files into a working `scratch/` directory once before heavy processing. (Only request `BypassSandbox: true` on the single copy/OCR/Edge command if sandboxed access blocks it; keep all other work sandboxed.)
2. Run `booklet_cli.py ingest`:
   - **Scanned PDF** (avg < 80 chars/page): automatically runs `ocr_pdf.swift` (resumable; skips existing `page_XXX.txt`).
   - **Text-layer PDF**: extracts text directly via `pdf_tools.swift extract-text`.
   - **No PDF bookmarks**: automatically attempts heuristic TOC-page detection in the first 15 pages; if unavailable, falls back to `--chunk-pages 20` and records a warning in `ingest_manifest.json`.
   - **PPTX / DOCX / DOC / MD / TXT**: parses slides/paragraphs/tables into clean chapter text files.
3. For books, verify printed-page offset against PDF page index (e.g., `printed_page = pdf_page - offset`) on 3–5 sample pages before writing chapter notes. Check any short/blank pages listed in `ingest_manifest.json`.

### Stage 2: Parallel Chapter Compilation (+ Optional Focus `★` Weighting)
1. Read [`references/anti_hallucination.md`](./references/anti_hallucination.md) and [`references/chapter_template.md`](./references/chapter_template.md).
2. Group chapters into batches of 2–4 chapters and launch parallel subagents (`invoke_subagent`, `TypeName: "self"`). Instruct each subagent to:
   - Read every assigned raw chapter file **in full**;
   - Write standardized `chXX.md` files (adapt section headings per discipline table in `chapter_template.md`);
   - Write `index_batchN.json` adhering to the required JSON schema (`term`, `category`, `brief`, `chapter`, `page`, optional `priority`);
   - Mark missing/blurry OCR charts or ambiguous footnotes explicitly as `（OCR待核）` — **never fabricate values, citations, years, formulas, or statutes**.
3. If the user supplies a syllabus, teacher's review list, or past exam papers: extract high-frequency terms into `focus_keywords.txt` / JSON, pass `--focus-keywords` to `build`/`export-pdf`, and instruct subagents to mark matched core topics with `"priority": "high"` (rendered as `★`).

### Stage 3: Knowledge Map, Exam Strategies & Cross-Chapter Synthesis
Read [`references/exam_strategy_guide.md`](./references/exam_strategy_guide.md) and produce three master Markdown files inside `--notes-dir`:
- `knowledge_map.md`: single-page birds-eye map of all chapters/modules, core questions, key models/scholars/theorems, and themes.
- `exam_strategies.md`: question-type answer blueprints (define/short-answer/compare/case-analysis/essay) + keyword-to-module routing table (with `★` past-paper priorities when available).
- `master_synthesis.md`: cross-chapter comparison matrices and master essay outlines. **Before writing**, `grep` the compiled `ch*.md` and raw OCR files to verify every scholar name, theorem, formula, and statistic actually appears in the user's materials.

### Stage 4: Index Deduplication & Pinyin Sorting
Run `booklet_cli.py dedup-index`:
- Merges all `index_batch*.json` files.
- Normalizes names (strips parenthetical English/Chinese glosses, punctuation, whitespace) plus optional user/project `--aliases aliases.json` mapping cross-chapter variants (e.g., `"布尔迪厄"`, `"布尔迪厄与文化资本"`, `"Becker"`, `"贝克尔"`).
- **Merges rather than drops**: keeps full distinct brief clauses (never chops mid-sentence), combines chapters compactly (`第2/5/8/13章`), preserves `"priority": "high"` (`★`) if any merged item was flagged high-priority.
- Calls `pinyin_sort.swift` and prints a merge log + confirms `0` residual normalized collisions. Inspect the merge log once to catch any remaining domain-specific synonyms and pass them via `--aliases` if needed.

### Stage 5: Build & 2-Pass PDF Export (`--max-pages` Auto-Tuning)
1. Write a lightweight `config.json` (see template in `references/chapter_template.md`) listing booklet title, subtitle, source metadata, chapter filenames/keys/titles, and optional `focus_keywords`.
2. Run `booklet_cli.py export-pdf`:
   - In **`pocket` mode with `--two-pass`**, the CLI runs: Pass 1 build → export draft PDF → `pdf_tools.swift page-map` exact whitespace-normalized page lookup → Pass 2 build injecting exact internal `p.X` numbers into Cover TOC & every A–Z index row → final PDF export → fixed-point check confirming 0 page drift (auto-runs a Pass 3 if any chapter shifted across a page boundary).
   - If **`--max-pages N`** is supplied, the CLI steps through densities: `normal` → `dense` (`6.35pt`) → `ultra` (`5.85pt`) → `micro` (`5.35pt`). If even `micro` exceeds `N`, it **refuses to shrink into unreadable text** and reports the best achieved page count plus concrete trimming options (e.g., removing essay outlines or switching to `quick` mode).

### Stage 6: Automated QA & Visual Inspection
1. Run `booklet_cli.py qa` to verify:
   - All expected chapters/modules exist in MD & HTML;
   - Zero unresolved placeholders (`p.??`, `p.00`, `TODO`, `FIXME`, `[MISSING`);
   - Zero leaked `[P.xx]` tags inside `pocket` mode;
   - Zero residual normalized duplicates in the deduplicated index;
   - PDF page size matches target A4 landscape/portrait, page count meets `--max-pages` (if set), and Chinese text is searchable.
2. Open rendered PNG previews (`cover`, `knowledge map + strategies`, `A–Z index`, `body with tables`, `last page`) via `read_file` and verify: no clipped tables, no vertical header wrapping, no orphan 1-line cover overflow, crisp grayscale contrast, and clean `★` markers. If any visual defect appears, tweak CSS/config, re-export, and re-inspect before delivering links.

## Utility Scripts (`scripts/booklet_cli.py`)

| Subcommand | Purpose | Key Flags |
| :--- | :--- | :--- |
| `ingest` | Inspect/extract/OCR PDF, PPTX, DOCX, DOC, RTF, MD, TXT into chapter raw files + manifest | `--inputs ...` (req), `--out-dir` (req), `--inspect-only`, `--ocr-scale 2.0`, `--concurrency 4`, `--chunk-pages 20`, `--pdf-offset` |
| `dedup-index` | Merge, deduplicate, alias-unify, and Pinyin-sort index JSON batches | `--input-glob` (req), `--output` (req), `--aliases`, `--focus-keywords` |
| `build` | Assemble Markdown + print-optimized HTML | `--notes-dir` (req), `--index` (req), `--out-dir` (req), `--config` (req), `--mode pocket\|full\|quick`, `--density normal\|dense\|ultra\|micro`, `--page-map`, `--focus-keywords` |
| `export-pdf` | Export PDF (Edge → Chrome → Chromium → WKWebView fallback) with optional 2-pass page injection & `--max-pages` tuning | `--notes-dir` (req), `--index` (req), `--out-dir` (req), `--config` (req), `--mode`, `--density`, `--two-pass`, `--max-pages`, `--focus-keywords` |
| `qa` | Verify completeness, placeholders, dedup integrity, PDF specs, searchability, and render PNG previews | `--pdf` (req), `--html` (req), `--index` (req), `--mode`, `--config`, `--max-pages`, `--preview-dir`, `--preview-pages`, `--search-term`, `--output` |

All subcommands write full outputs to files and print only concise status lines to stdout. Non-zero exit codes indicate actionable errors.

## Degraded / Sandbox Error Handling

| Condition | Automatic Behavior / Recovery |
| :--- | :--- |
| macOS Vision OCR returns `-6662` (`CVPixelBuffer` / IOSurface) inside sandbox | Run only the OCR step outside the sandbox (`BypassSandbox: true`); keep subsequent Python/Swift analysis sandboxed. |
| Edge/Chrome headless fails creating user data dir inside sandbox | Retry only the browser PDF export command with `BypassSandbox: true`, or fall back to `pdf_tools.swift webkit-pdf`. |
| No Edge/Chrome/Chromium installed | `export-pdf` automatically uses `pdf_tools.swift webkit-pdf` (AppKit + `WKWebView`), or keeps the print-ready HTML for manual Safari printing. |
| PDF has no bookmarks | `ingest` checks the first 15 pages for a printed TOC; if none found, splits evenly by `--chunk-pages` and marks the manifest so the user sees it. |
| OCR chart/table missing numbers | Note it explicitly as `（OCR待核）` in the chapter guide and summarize only what prose confirms — never extrapolate missing bar/line values. |

## Common Mistakes

- **Mixing textbook pages with booklet pages**: Always strip `[P.xx]` and `"原书页码"` columns in `pocket` mode so exam-takers never waste time looking for a book they cannot bring.
- **Skipping the `grep` check before writing `master_synthesis.md`**: Classic hallucination trap — only include scholars, statutes, formulas, or debates verified to exist in the user's source files.
- **Forcing 1-chapter-per-page in `pocket` mode**: Creates half-empty trailing pages; always use continuous 2-column flow in `pocket` mode and let 2-pass page mapping tell students where each chapter lands.
- **Leaving unrendered Markdown (`**bold**` or `<br>`) inside raw HTML blocks**: Pass `<strong>` directly inside raw HTML `<blockquote>` or tables and verify via `qa` + visual PNG check.
- **Compiling Swift into the skill directory**: `booklet_cli.py` compiles helpers to `/tmp/openbook_exam_booklet_bin/` so the skill directory stays clean and portable.
