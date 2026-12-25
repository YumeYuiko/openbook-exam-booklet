# Open-Book Exam Booklet (`openbook-exam-booklet`)

[English](#english) | [中文](#中文)

---

## English

An **Agent Skill** that turns textbooks (scanned or text-layer PDFs), lecture slides (`PPTX`), Word handouts (`DOCX`/`DOC`/`RTF`), Markdown/text notes, and optional exam syllabi or past papers from **any academic discipline** into **print-ready, searchable, high-density open-book exam booklets**.

### Highlights

- **Self-Contained `pocket` Mode (Default)** — Designed for exams where **no physical textbook is allowed**:
  - A4 **landscape**, two-column continuous flow with 4 density presets (`normal` / `dense` / `ultra` / `micro`).
  - Automatically strips redundant original textbook page citations and runs a **2-pass build** to inject **exact internal booklet page numbers** into both the cover directory and every A–Z index row.
  - Compresses a 300+ page textbook into **~40 landscape pages (20 duplex sheets)**.
- **Optional `full` & `quick` Portrait Modes** — Keeps original textbook `[P.xx]` page badges for open-book exams that allow bringing the physical book.
- **Deduplicated A–Z Index** — Merges cross-chapter duplicate terms and aliases without losing definitions, combines chapters compactly, flags syllabus/past-paper priorities (`★`), and sorts accurately by Chinese Pinyin using macOS `CFStringTransform`.
- **Self-Contained Anti-Hallucination Rules** — Built-in verification rules (`references/anti_hallucination.md`) requiring prose grounding, `grep` cross-checks before synthesis, and explicit `（OCR待核）` flags for unreadable OCR charts/figures.
- **Zero External Skill or `pip` Dependencies** — Python 3 standard library + macOS native Swift (`PDFKit`, `Vision`, `CoreFoundation`, `WebKit`). Swift helpers auto-compile into `/tmp/openbook_exam_booklet_bin/` on first run.

### Requirements

- **macOS** (for native Swift `Vision` OCR, `PDFKit`, `CFStringTransform` Pinyin sort, and `textutil` / `WKWebView` fallback).
- **Python 3.9+** (standard library only — zero `pip install` needed).
- **Xcode Command Line Tools** (`swiftc`).
- Optional PDF exporter (auto-detected in order): `Microsoft Edge` → `Google Chrome` → `Chromium` → built-in `WKWebView` fallback.

### Installation

Clone directly into your Agent CLI's global skills folder:

```bash
# Antigravity 2.0 (global)
git clone https://github.com/YumeYuiko/openbook-exam-booklet.git ~/.gemini/config/skills/openbook-exam-booklet

# Claude Code (global)
git clone https://github.com/YumeYuiko/openbook-exam-booklet.git ~/.claude/skills/openbook-exam-booklet

# Codex (global)
git clone https://github.com/YumeYuiko/openbook-exam-booklet.git ~/.agents/skills/openbook-exam-booklet

# Gemini CLI (global)
git clone https://github.com/YumeYuiko/openbook-exam-booklet.git ~/.gemini/skills/openbook-exam-booklet
```

### Quick Start (CLI)

```bash
CLI="python3 ~/.gemini/config/skills/openbook-exam-booklet/scripts/booklet_cli.py"

# 1. Inspect, extract, or OCR PDF / PPTX / DOCX / DOC / MD / TXT
$CLI ingest --inputs "/path/to/textbook.pdf" --out-dir "./scratch/raw"

# 2. Merge & deduplicate multi-batch A-Z index JSONs (with optional ★ keywords)
$CLI dedup-index \
  --input-glob "./scratch/notes/index_batch*.json" \
  --aliases "./scratch/aliases.json" \
  --focus-keywords "term1,term2" \
  --output "./scratch/dedup_index.json"

# 3. Build + 2-pass exact internal page injection + optional --max-pages auto-tuning
$CLI export-pdf \
  --notes-dir "./scratch/notes" \
  --index "./scratch/dedup_index.json" \
  --out-dir "./out" \
  --config "./scratch/config.json" \
  --mode pocket --two-pass --max-pages 40

# 4. Run automated QA + render PNG previews for visual inspection
$CLI qa \
  --pdf "./out/<stem>.pdf" \
  --html "./out/<stem>.html" \
  --index "./scratch/dedup_index.json" \
  --config "./scratch/config.json" \
  --mode pocket --max-pages 40 \
  --preview-dir "./scratch/previews"
```

---

## 中文

这是一个跨学科通用的 **Agent Skill**，可将任意学科的教材 PDF（含纯扫描版）、课程 PPT/PPTX、Word 讲义（DOCX/DOC/RTF）、Markdown/文本笔记，以及可选的考纲/老师划重点/往年真题，转化为**可直接打印、可检索、黑白灰度友好的高密度纸质开卷考试小册子**。

### 核心特性

- **无书开卷·横版双栏口袋册（默认 `pocket` 模式）**：
  - A4 横向左右双栏连续排版，内置 4 档密度预设（`normal` / `dense` / `ultra` / `micro`），支持 `--max-pages` 自动调密（达到可读底线仍超页时会如实报告并给出裁减建议，绝不硬压成不可读蚁字）。
  - 自动剥离无用的原书页码标注，并通过 **2-Pass 构建**将**本册精确内部页码**自动回填至封面导航表与每一条 A–Z 索引。
  - 可将 300+ 页扫描版教材完整浓缩进约 **40 页横版 A4（双面仅 20 张纸）**。
- **带书开卷·竖版手册与速查卡（`full` / `quick` 模式）**：保留 `[P.xx]` 原书页码徽章，方便考场配合实体教材极速翻查。
- **A–Z 索引深度去重与拼音排序**：自动归并跨章重复词条与中英文别名（合并完整释义与章节列表，不丢信息），支持对考纲/真题命中词自动加注 **`★`**，并调用 macOS 原生 `CFStringTransform` 按汉语拼音精确排序。
- **自包含跨学科防幻觉规范**：不依赖其他 Skill，内置严格溯源要求、跨章综合前的 `grep` 校验以及 OCR 缺失图表强制标注 `（OCR待核）`。
- **零外部 Skill 与零第三方 pip 依赖**：仅使用 Python 3 标准库与 macOS 原生 Swift（`PDFKit`、`Vision`、`CoreFoundation`、`WebKit`）；Swift 工具首次调用时自动编译至临时目录，保持技能目录整洁。

### 仓库结构

```text
openbook-exam-booklet/
├── SKILL.md                          # 主编排指令（6阶段流程、CLI 速查、异常降级策略）
├── references/
│   ├── anti_hallucination.md         # 自包含跨学科防幻觉与 OCR 核验规范
│   ├── chapter_template.md           # 逐章精编模板、跨学科变体、索引/配置 JSON Schema
│   └── exam_strategy_guide.md        # 五大题型踩分模板、破题路由与 ★ 重点加权规则
├── scripts/
│   ├── booklet_cli.py                # 纯标准库 Python 3 统一 CLI
│   ├── ocr_pdf.swift                 # macOS PDFKit + Vision 高速并行 OCR（含断点续跑）
│   ├── pdf_tools.swift               # PDF 探测/提取/2-Pass页码映射/校验/渲染/WKWebView备用导出
│   └── pinyin_sort.swift             # CoreFoundation 汉语拼音 A–Z 排序工具
├── README.md
├── LICENSE                           # MIT
└── .gitignore
```

### 许可证

MIT License © 2026 YumeYuiko
