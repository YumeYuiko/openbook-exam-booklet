#!/usr/bin/env python3
"""Unified zero-dependency CLI for the openbook-exam-booklet skill.

Subcommands:
  ingest       Inspect/extract/OCR PDF, PPTX, DOCX, DOC, RTF, MD, TXT into raw chapter files
  dedup-index  Merge, deduplicate, alias-unify, ★-flag, and Pinyin-sort index JSON batches
  build        Assemble print-ready Markdown and HTML (pocket / full / quick)
  export-pdf   Export PDF (Edge -> Chrome -> Chromium -> WKWebView) with 2-pass & --max-pages
  qa           Validate content integrity, index dedup, PDF specs, and render preview PNGs
"""

from __future__ import annotations

import argparse
import glob
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BIN_CACHE = Path(tempfile.gettempdir()) / "openbook_exam_booklet_bin"

BROWSER_CANDIDATES = [
    ("Microsoft Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"),
    ("Google Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
    ("Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium"),
    ("Microsoft Edge", shutil.which("microsoft-edge") or ""),
    ("Google Chrome", shutil.which("google-chrome") or ""),
    ("Chromium", shutil.which("chromium") or ""),
]

DENSITY_PRESETS = {
    "normal": {
        "body_pt": "7.2pt",
        "body_lh": "1.32",
        "tbl_pt": "6.5pt",
        "tbl_lh": "1.24",
        "idx_pt": "6.2pt",
        "idx_lh": "1.20",
        "margin": "9mm 8mm 10mm 8mm",
        "ch_margin": "6pt 0 2.5pt 0",
        "ch_pt": "8.4pt",
        "cell_pad": "1.5pt 2.6pt",
        "idx_pad": "1.1pt 2.2pt",
        "li_mb": "1.0pt",
    },
    "dense": {
        "body_pt": "6.35pt",
        "body_lh": "1.22",
        "tbl_pt": "5.75pt",
        "tbl_lh": "1.16",
        "idx_pt": "5.5pt",
        "idx_lh": "1.13",
        "margin": "7.5mm 6.5mm 8.2mm 6.5mm",
        "ch_margin": "4.2pt 0 1.8pt 0",
        "ch_pt": "7.75pt",
        "cell_pad": "1.0pt 2.0pt",
        "idx_pad": "0.75pt 1.8pt",
        "li_mb": "0.65pt",
    },
    "ultra": {
        "body_pt": "5.85pt",
        "body_lh": "1.16",
        "tbl_pt": "5.3pt",
        "tbl_lh": "1.11",
        "idx_pt": "5.1pt",
        "idx_lh": "1.09",
        "margin": "6.5mm 5.5mm 7.2mm 5.5mm",
        "ch_margin": "3.2pt 0 1.4pt 0",
        "ch_pt": "7.1pt",
        "cell_pad": "0.75pt 1.6pt",
        "idx_pad": "0.55pt 1.5pt",
        "li_mb": "0.45pt",
    },
    "micro": {
        "body_pt": "5.35pt",
        "body_lh": "1.12",
        "tbl_pt": "4.9pt",
        "tbl_lh": "1.07",
        "idx_pt": "4.75pt",
        "idx_lh": "1.06",
        "margin": "5.5mm 5mm 6.5mm 5mm",
        "ch_margin": "2.4pt 0 1.0pt 0",
        "ch_pt": "6.6pt",
        "cell_pad": "0.55pt 1.3pt",
        "idx_pad": "0.4pt 1.2pt",
        "li_mb": "0.3pt",
    },
}

DENSITY_ORDER = ["normal", "dense", "ultra", "micro"]


# ---------- Utilities ----------

def fail(msg: str, code: int = 1) -> None:
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def ensure_swift_bin(name: str) -> Path:
    src = SCRIPT_DIR / f"{name}.swift"
    if not src.exists():
        fail(f"Missing Swift helper source: {src}")
    BIN_CACHE.mkdir(parents=True, exist_ok=True)
    out = BIN_CACHE / name
    if not out.exists() or src.stat().st_mtime > out.stat().st_mtime:
        res = subprocess.run(["swiftc", "-O", str(src), "-o", str(out)], capture_output=True, text=True)
        if res.returncode != 0:
            fail(f"Failed compiling {src}:\n{res.stderr}")
    return out


def parse_keywords(raw: str | None, cfg_kws: list[str] | None = None) -> list[str]:
    kws: list[str] = []
    if cfg_kws:
        kws.extend(str(k).strip() for k in cfg_kws if str(k).strip())
    if raw:
        p = Path(raw)
        if p.exists() and p.is_file():
            txt = p.read_text(encoding="utf-8")
            if p.suffix.lower() == ".json":
                data = json.loads(txt)
                if isinstance(data, list):
                    kws.extend(str(k).strip() for k in data if str(k).strip())
            else:
                for line in re.split(r"[\n,;，；、]+", txt):
                    if line.strip():
                        kws.append(line.strip())
        else:
            for part in re.split(r"[,;，；、]+", raw):
                if part.strip():
                    kws.append(part.strip())
    # Deduplicate preserving order
    seen = set()
    uniq = []
    for k in kws:
        kl = k.lower()
        if kl not in seen:
            seen.add(kl)
            uniq.append(k)
    return uniq


def matches_focus(text: str, keywords: list[str]) -> bool:
    if not keywords:
        return False
    tl = text.lower()
    return any(k.lower() in tl for k in keywords if k)


# ---------- Multi-format Ingestion ----------

def extract_pptx(path: Path) -> list[tuple[str, str]]:
    slides: list[tuple[str, str]] = []
    with zipfile.ZipFile(path, "r") as zf:
        slide_names = sorted(
            [n for n in zf.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)],
            key=lambda n: int(re.search(r"(\d+)", n).group(1)),
        )
        for name in slide_names:
            num = int(re.search(r"(\d+)", name).group(1))
            xml_bytes = zf.read(name)
            root = ET.fromstring(xml_bytes)
            texts = [el.text.strip() for el in root.iter() if el.tag.endswith("}t") and el.text and el.text.strip()]
            slides.append((f"Slide {num}", "\n".join(texts)))
    return slides


def extract_docx(path: Path) -> str:
    paragraphs: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        root = ET.fromstring(zf.read("word/document.xml"))
        ns_p = "}p"
        ns_t = "}t"
        for elem in root.iter():
            if elem.tag.endswith(ns_p):
                line = "".join(c.text for c in elem.iter() if c.tag.endswith(ns_t) and c.text)
                if line.strip():
                    paragraphs.append(line.strip())
    return "\n".join(paragraphs)


def extract_via_textutil(path: Path) -> str:
    res = subprocess.run(["textutil", "-convert", "txt", "-stdout", str(path)], capture_output=True, text=True)
    if res.returncode != 0:
        fail(f"textutil failed for {path}: {res.stderr}")
    return res.stdout


def detect_toc_boundaries(pages_dir: Path, total_pages: int) -> list[tuple[str, int]]:
    """Heuristic fallback: scan first 15 pages for chapter headings with trailing page numbers."""
    hits: list[tuple[str, int]] = []
    pat = re.compile(r"^\s*(导论|第[一二三四五六七八九十百\d]+[章讲编]|Chapter\s+\d+|附件[一二三四五]?)[^\n]{0,40}?[\s\.·…/]+(\d{1,3})\s*$", re.I)
    for p in range(1, min(16, total_pages + 1)):
        fp = pages_dir / f"page_{p:03d}.txt"
        if not fp.exists():
            continue
        txt = fp.read_text(encoding="utf-8")
        if not any(k in txt for k in ["目录", "目  录", "Contents", "CONTENTS", "第一章", "Chapter 1"]):
            continue
        for line in txt.splitlines():
            m = pat.match(line.strip())
            if m:
                title = re.sub(r"[\s\.·…/]+\d+\s*$", "", line.strip())
                pg = int(m.group(2))
                if 1 <= pg <= total_pages:
                    hits.append((title, pg))
    # Sort strictly by ascending page and deduplicate
    seen_pg = set()
    clean = []
    for t, pg in sorted(hits, key=lambda x: x[1]):
        if pg not in seen_pg:
            seen_pg.add(pg)
            clean.append((t, pg))
    return clean if len(clean) >= 3 else []


def cmd_ingest(args: argparse.Namespace) -> None:
    out_dir = Path(args.out_dir).resolve()
    chapters_dir = out_dir / "chapters_raw"
    chapters_dir.mkdir(parents=True, exist_ok=True)
    manifest: dict = {"inputs": [], "chapters": [], "warnings": []}

    for idx_in, raw_path in enumerate(args.inputs, start=1):
        p = Path(raw_path).resolve()
        if not p.exists():
            fail(f"Input file not found: {p}")
        ext = p.suffix.lower()
        item_info: dict = {"path": str(p), "type": ext.lstrip("."), "name": p.name}

        if ext == ".pdf":
            pdf_tools = ensure_swift_bin("pdf_tools")
            info_json = out_dir / f"pdf_inspect_{idx_in:02d}.json"
            res = subprocess.run([str(pdf_tools), "inspect", str(p), str(info_json)], capture_output=True, text=True)
            if res.returncode != 0:
                fail(f"pdf_tools inspect failed for {p}:\n{res.stderr}")
            info = json.loads(info_json.read_text(encoding="utf-8"))
            item_info.update({
                "page_count": info["page_count"],
                "outline_count": info["outline_count"],
                "avg_chars_per_sample_page": info["avg_chars_per_sample_page"],
                "is_scanned": info["is_scanned"],
            })
            manifest["inputs"].append(item_info)
            if args.inspect_only:
                print(f"Inspected PDF: {p.name} ({info['page_count']}p, outline={info['outline_count']}, scanned={info['is_scanned']})")
                continue

            pages_dir = out_dir / f"pdf_pages_{idx_in:02d}"
            pages_dir.mkdir(parents=True, exist_ok=True)
            if info["is_scanned"]:
                ocr_bin = ensure_swift_bin("ocr_pdf")
                ocr_res = subprocess.run(
                    [str(ocr_bin), str(p), str(pages_dir), "1", str(info["page_count"]), str(args.ocr_scale), str(args.concurrency)],
                    text=True,
                )
                if ocr_res.returncode != 0:
                    fail(
                        f"OCR failed for {p}. Note: if Vision returned -6662 inside a sandbox, "
                        "re-run ONLY this ingest command with BypassSandbox: true."
                    )
            else:
                ext_res = subprocess.run([str(pdf_tools), "extract-text", str(p), str(pages_dir)], capture_output=True, text=True)
                if ext_res.returncode != 0:
                    fail(f"extract-text failed: {ext_res.stderr}")

            # Record short/blank pages
            short_pages = []
            for pg in range(1, info["page_count"] + 1):
                fp = pages_dir / f"page_{pg:03d}.txt"
                n = len(fp.read_text(encoding="utf-8").strip()) if fp.exists() else 0
                if n < 120:
                    short_pages.append({"pdf_page": pg, "chars": n})
            item_info["short_pages_count"] = len(short_pages)
            item_info["short_pages_sample"] = short_pages[:20]

            # Determine split boundaries: bookmarks -> TOC heuristic -> fixed chunks
            top_outline = [
                (o["label"], int(o["page"]))
                for o in info.get("outline", [])
                if int(o.get("depth", 0)) == 0
            ]
            # Collapse duplicate starting pages
            dedup_out = []
            for lbl, pg in sorted(top_outline, key=lambda x: x[1]):
                if not dedup_out or pg > dedup_out[-1][1]:
                    dedup_out.append((lbl, pg))

            if len(dedup_out) >= 3:
                bounds = dedup_out
                split_method = "pdf_outline"
            else:
                toc_hits = detect_toc_boundaries(pages_dir, info["page_count"])
                if toc_hits:
                    offset = args.pdf_offset or 0
                    bounds = [(t, min(info["page_count"], pg + offset)) for t, pg in toc_hits]
                    split_method = "toc_heuristic"
                    manifest["warnings"].append(f"{p.name}: No bookmarks; used heuristic TOC split (verify printed page offset).")
                else:
                    step = max(1, args.chunk_pages)
                    bounds = [(f"Section {i//step + 1} (PDF p.{i}–{min(info['page_count'], i+step-1)})", i) for i in range(1, info["page_count"] + 1, step)]
                    split_method = f"fixed_chunks_{step}p"
                    manifest["warnings"].append(f"{p.name}: No bookmarks or TOC detected; split into {step}-page chunks.")

            item_info["split_method"] = split_method
            total_p = info["page_count"]
            for ci, (lbl, sp) in enumerate(bounds):
                ep = bounds[ci + 1][1] - 1 if ci + 1 < len(bounds) else total_p
                if ep < sp:
                    continue
                chunks = [f"# {lbl}\n# PDF 页范围: p.{sp}–p.{ep}\n"]
                ch_chars = 0
                for pg in range(sp, ep + 1):
                    fp = pages_dir / f"page_{pg:03d}.txt"
                    txt = fp.read_text(encoding="utf-8").strip() if fp.exists() else "[MISSING PAGE]"
                    ch_chars += len(txt)
                    if args.pdf_offset is not None:
                        bp = pg - args.pdf_offset
                        plbl = f"约原书 P.{bp}" if bp >= 1 else "前置页"
                    else:
                        plbl = f"PDF p.{pg}"
                    chunks.append(f"\n=== [PDF p.{pg} | {plbl}] ===\n{txt}\n")
                safe_lbl = re.sub(r"[^\w\u4e00-\u9fff]+", "_", lbl)[:24].strip("_") or f"part{ci:02d}"
                out_fp = chapters_dir / f"{idx_in:02d}_{ci:02d}_{safe_lbl}.txt"
                out_fp.write_text("\n".join(chunks), encoding="utf-8")
                manifest["chapters"].append({"file": str(out_fp), "label": lbl, "pdf_range": f"{sp}-{ep}", "chars": ch_chars})

        elif ext == ".pptx":
            slides = extract_pptx(p)
            item_info["slide_count"] = len(slides)
            manifest["inputs"].append(item_info)
            if not args.inspect_only:
                step = max(1, args.chunk_pages)
                for ci in range(0, len(slides), step):
                    grp = slides[ci : ci + step]
                    lbl = f"{p.stem} ({grp[0][0]}–{grp[-1][0]})"
                    body = "\n\n".join(f"=== [{st}] ===\n{tx}" for st, tx in grp)
                    out_fp = chapters_dir / f"{idx_in:02d}_{ci//step:02d}_{re.sub(r'[^\\w\\u4e00-\\u9fff]+', '_', p.stem)[:18]}.txt"
                    out_fp.write_text(f"# {lbl}\n\n{body}\n", encoding="utf-8")
                    manifest["chapters"].append({"file": str(out_fp), "label": lbl, "chars": len(body)})

        elif ext == ".docx":
            txt = extract_docx(p)
            item_info["chars"] = len(txt)
            manifest["inputs"].append(item_info)
            if not args.inspect_only:
                out_fp = chapters_dir / f"{idx_in:02d}_00_{re.sub(r'[^\\w\\u4e00-\\u9fff]+', '_', p.stem)[:24]}.txt"
                out_fp.write_text(f"# {p.stem}\n\n{txt}\n", encoding="utf-8")
                manifest["chapters"].append({"file": str(out_fp), "label": p.stem, "chars": len(txt)})

        elif ext in {".doc", ".rtf"}:
            txt = extract_via_textutil(p)
            item_info["chars"] = len(txt)
            manifest["inputs"].append(item_info)
            if not args.inspect_only:
                out_fp = chapters_dir / f"{idx_in:02d}_00_{re.sub(r'[^\\w\\u4e00-\\u9fff]+', '_', p.stem)[:24]}.txt"
                out_fp.write_text(f"# {p.stem}\n\n{txt}\n", encoding="utf-8")
                manifest["chapters"].append({"file": str(out_fp), "label": p.stem, "chars": len(txt)})

        elif ext in {".md", ".txt", ".markdown"}:
            txt = p.read_text(encoding="utf-8")
            item_info["chars"] = len(txt)
            manifest["inputs"].append(item_info)
            if not args.inspect_only:
                out_fp = chapters_dir / f"{idx_in:02d}_00_{re.sub(r'[^\\w\\u4e00-\\u9fff]+', '_', p.stem)[:24]}.txt"
                out_fp.write_text(txt, encoding="utf-8")
                manifest["chapters"].append({"file": str(out_fp), "label": p.stem, "chars": len(txt)})
        else:
            manifest["warnings"].append(f"Unsupported extension skipped: {p}")

    man_path = out_dir / "ingest_manifest.json"
    man_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Success! Ingest manifest written to: {man_path} ({len(manifest['inputs'])} inputs, {len(manifest['chapters'])} raw sections, {len(manifest['warnings'])} warnings)")


# ---------- Index Deduplication & Merging ----------

def strip_parens(s: str) -> str:
    return re.sub(r"[（(][^）)]*[）)]", "", s).strip()


def ch_sort_key(ch: str) -> tuple[int, int, str]:
    c = ch.strip()
    if c == "前言":
        return (-1, 0, c)
    if c == "导论":
        return (0, 0, c)
    if "附件一" in c:
        return (900, 1, c)
    if "附件二" in c:
        return (900, 2, c)
    if "附件" in c:
        return (900, 9, c)
    m = re.search(r"(\d+)", c)
    if m:
        return (100, int(m.group(1)), c)
    return (500, 0, c)


def format_chapters(chs: list[str]) -> str:
    uniq = sorted(set(c.strip() for c in chs if c.strip()), key=ch_sort_key)
    nums: list[str] = []
    others: list[str] = []
    for c in uniq:
        m = re.fullmatch(r"第(\d+)章", c)
        if m:
            nums.append(m.group(1))
        else:
            others.append(c)
    parts: list[str] = []
    if "导论" in others:
        parts.append("导论")
        others = [x for x in others if x != "导论"]
    if nums:
        parts.append(f"第{nums[0]}章" if len(nums) == 1 else "第" + "/".join(nums) + "章")
    parts.extend(others)
    return "·".join(parts)


def merge_briefs(briefs: list[str]) -> str:
    uniq: list[str] = []
    for b in briefs:
        b = b.strip().rstrip("。；;")
        if not b:
            continue
        if any(b in ex for ex in uniq):
            continue
        uniq = [e for e in uniq if e not in b]
        uniq.append(b)
    if not uniq:
        return ""
    return "；".join(uniq[:3]) + "。"


def run_dedup(raw_entries: list[dict], alias_map: dict[str, str], focus_kws: list[str]) -> tuple[list[dict], list[tuple]]:
    canon_lc = {k.strip().lower(): v.strip() for k, v in alias_map.items()}
    canon_values = set(canon_lc.values())

    def canonical_display(term: str) -> str:
        t = term.strip().lstrip("★☆ ").strip()
        tl = t.lower()
        if tl in canon_lc:
            return canon_lc[tl]
        tn = strip_parens(t).lower()
        if tn in canon_lc:
            return canon_lc[tn]
        return t

    def norm_key(disp: str) -> str:
        dl = disp.strip().lower()
        if dl in canon_lc:
            return canon_lc[dl].lower()
        nop = strip_parens(dl)
        if nop in canon_lc:
            return canon_lc[nop].lower()
        cleaned = re.sub(r"[\s·•\-—_/,，、:：；;《》]+", "", nop if len(nop) >= 2 else dl)
        return cleaned

    groups: dict[str, list[dict]] = defaultdict(list)
    for it in raw_entries:
        term = str(it.get("term", "")).strip()
        if not term:
            continue
        disp = canonical_display(term)
        key = norm_key(disp)
        groups[key].append({
            "orig_term": term,
            "disp": disp,
            "category": str(it.get("category", "概念")).strip(),
            "brief": str(it.get("brief", "")).strip(),
            "chapter": str(it.get("chapter", "")).strip(),
            "page": str(it.get("page", "")).strip(),
            "priority": str(it.get("priority", "normal")).strip().lower(),
        })

    merged: list[dict] = []
    merge_log: list[tuple] = []
    for _, items in groups.items():
        mapped = [x["disp"] for x in items if x["disp"] in canon_values]
        if mapped:
            best_term = mapped[0]
        else:
            best_term = max(
                items,
                key=lambda x: (1 if ("(" in x["disp"] or "（" in x["disp"]) else 0, len(x["disp"])),
            )["disp"]
        cats: dict[str, int] = defaultdict(int)
        for x in items:
            cats[x["category"]] += 1
        best_cat = max(cats.items(), key=lambda kv: kv[1])[0]
        uniq_chs = sorted(set(x["chapter"] for x in items if x["chapter"]), key=ch_sort_key)
        brief_m = merge_briefs([x["brief"] for x in items])
        is_high = any(x["priority"] == "high" for x in items) or matches_focus(best_term, focus_kws) or matches_focus(brief_m, focus_kws)
        merged.append({
            "term": best_term,
            "category": best_cat,
            "brief": brief_m,
            "chapters": uniq_chs,
            "chapter_display": format_chapters(uniq_chs),
            "chapter": uniq_chs[0] if uniq_chs else "",
            "orig_pages": " / ".join(sorted(set(x["page"] for x in items if x["page"]))),
            "merged_count": len(items),
            "priority": "high" if is_high else "normal",
        })
        if len(items) > 1:
            merge_log.append((best_term, len(items), [(x["orig_term"], x["chapter"]) for x in items]))
    return merged, merge_log


def cmd_dedup_index(args: argparse.Namespace) -> None:
    files = sorted(glob.glob(args.input_glob))
    if not files:
        fail(f"No files matched --input-glob: {args.input_glob}")
    raw: list[dict] = []
    for fp in files:
        data = json.loads(Path(fp).read_text(encoding="utf-8"))
        if isinstance(data, list):
            raw.extend(data)
    alias_map: dict[str, str] = {}
    if args.aliases:
        alias_map = json.loads(Path(args.aliases).read_text(encoding="utf-8"))
    focus_kws = parse_keywords(args.focus_keywords)
    merged, merge_log = run_dedup(raw, alias_map, focus_kws)

    out_path = Path(args.output).resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_in = out_path.with_suffix(".unsorted.tmp.json")
    tmp_in.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")

    sort_bin = ensure_swift_bin("pinyin_sort")
    res = subprocess.run([str(sort_bin), str(tmp_in), str(out_path)], capture_output=True, text=True)
    tmp_in.unlink(missing_ok=True)
    if res.returncode != 0:
        fail(f"pinyin_sort failed:\n{res.stderr}")

    # Log summary report alongside output if verbose/useful
    report_path = out_path.with_name(out_path.stem + "_dedup_report.json")
    report_path.write_text(
        json.dumps({
            "raw_count": len(raw),
            "merged_count": len(merged),
            "duplicates_removed": len(raw) - len(merged),
            "merge_groups": [
                {"canonical": t, "count": c, "sources": s}
                for t, c, s in sorted(merge_log, key=lambda x: -x[1])
            ],
        }, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Success! Dedup index: {len(raw)} -> {len(merged)} entries ({len(merge_log)} groups merged). Written to: {out_path}")


# ---------- Markdown Cleaning & Rendering ----------

def strip_book_pages(md: str) -> str:
    md = re.sub(r"[（(]\s*(?:原书|据)\s*(?:前置页及导论\s*)?[PＰ]\.\s*\d+[^）)]*[）)]", "", md)
    md = re.sub(r"[（(]\s*原书前置页及导论[^）)]*[）)]", "", md)
    md = re.sub(r"[（(]\s*据(?:正文)?\s*P\.\s*\d+[^）)]*[）)]", "", md)
    md = re.sub(r"`?\[(?:第\d+章(?:第[\d–\-]+节)?\s+|导论\s*|前言\s*|目录|前置页|约\s*)?(?:P\.\s*\d+(?:\s*[–\-—~,，、；;]\s*(?:P\.)?\s*\d+)*)\]`?", "", md)
    md = re.sub(r"`?\[(?:前言|目录|前置页)\]`?", "", md)
    md = md.replace("“A–Z 极速定位总索引”，按拼音首字母 3 秒锁定章次与 `[P.xx]`", "“A–Z 去重总索引”，按拼音首字母 3 秒锁定章次与本册页码")
    md = re.sub(r"[（(]\s*(?:对应)?(?:复习)?思考题?\s*[\d、，,\-– ]+\s*[）)]", "", md)
    md = re.sub(r"[ \t]+([，。；：、）\)|])", r"\1", md)
    md = re.sub(r"\n---\n", "\n", md)
    md = re.sub(r"\n{3,}", "\n\n", md)
    return md


def drop_page_columns_from_tables(md: str) -> str:
    lines = md.split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        s = line.strip()
        if "|" in s and i + 1 < n and is_table_sep(lines[i + 1]):
            headers = split_table_row(s)
            drop_idxs = {j for j, h in enumerate(headers) if re.search(r"原书页码|教材出处|原书页", h)}
            if drop_idxs and len(headers) - len(drop_idxs) >= 2:
                sep = split_table_row(lines[i + 1])
                out.append("| " + " | ".join(h for j, h in enumerate(headers) if j not in drop_idxs) + " |")
                out.append("| " + " | ".join(c for j, c in enumerate(sep) if j not in drop_idxs) + " |")
                i += 2
                while i < n and lines[i].strip() and "|" in lines[i]:
                    row = split_table_row(lines[i])
                    kept = [row[j] if j < len(row) else "" for j in range(len(headers)) if j not in drop_idxs]
                    out.append("| " + " | ".join(kept) + " |")
                    i += 1
                continue
        out.append(line)
        i += 1
    return "\n".join(out)


def is_table_sep(line: str) -> bool:
    s = line.strip()
    if "|" not in s:
        return False
    parts = [p.strip() for p in s.strip("|").split("|")]
    return len(parts) >= 2 and all(re.match(r"^:?-{2,}:?$", p) for p in parts)


def split_table_row(line: str) -> list[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def format_inline(text: str, mode: str) -> str:
    s = html.escape(text, quote=False)
    code_tokens: list[str] = []

    def save_code(m: re.Match) -> str:
        code_tokens.append(f"<code>{m.group(1)}</code>")
        return f"\x00CODE{len(code_tokens)-1}\x00"

    s = re.sub(r"`([^`]+)`", save_code, s)
    s = re.sub(r"\*\*\*([^*]+)\*\*\*", r"<strong><em>\1</em></strong>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"&lt;br\s*/?&gt;", "<br />", s, flags=re.I)
    if mode == "pocket":
        s = re.sub(r"\[(p\.\d+(?:/p\.\d+)*)\]", r'<span class="pg">\1</span>', s)
    else:
        s = re.sub(
            r"\[((?:导论\s+|前言\s+|约\s*)?P\.\s*\d+(?:\s*[–\-—~,，、；;]\s*(?:P\.)?\s*\d+)*)\]",
            r'<span class="pg">\1</span>',
            s,
        )
    s = s.replace("★", '<span class="star">★</span>')
    for i, tok in enumerate(code_tokens):
        s = s.replace(f"\x00CODE{i}\x00", tok)
    return s


def md_to_html(md_text: str, mode: str, span_wide_tables: bool = True, focus_kws: list[str] | None = None) -> str:
    kws = focus_kws or []
    lines = md_text.replace("\r\n", "\n").split("\n")
    out: list[str] = []
    i = 0
    n = len(lines)
    list_stack: list[tuple[str, int]] = []
    in_code = False
    code_buf: list[str] = []

    def close_lists(target_indent: int = -1) -> None:
        while list_stack and list_stack[-1][1] >= target_indent:
            t, _ = list_stack.pop()
            out.append(f"</{t}>")

    while i < n:
        line = lines[i]
        stripped = line.strip()

        if stripped.startswith("```"):
            if in_code:
                out.append(f"<pre><code>{html.escape(chr(10).join(code_buf))}</code></pre>")
                code_buf = []
                in_code = False
            else:
                close_lists(0)
                in_code = True
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        if re.match(r"^<(div|section|header|footer|table|nav|br|hr|blockquote)\b", stripped, re.I) or re.match(
            r"^</(div|section|header|footer|table|nav|blockquote)>", stripped, re.I
        ):
            close_lists(0)
            out.append(line)
            i += 1
            continue

        if not stripped:
            close_lists(0)
            i += 1
            continue

        if re.match(r"^(\*{3,}|-{3,}|_{3,})$", stripped):
            close_lists(0)
            out.append("<hr />")
            i += 1
            continue

        hm = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        if hm:
            close_lists(0)
            lvl = len(hm.group(1))
            text = hm.group(2).strip()
            if lvl in (2, 3) and kws and "★" not in text and matches_focus(text, kws):
                text = "★ " + text
            cls = ' class="ch-bar"' if lvl == 1 else ""
            out.append(f"<h{lvl}{cls}>{format_inline(text, mode)}</h{lvl}>")
            i += 1
            continue

        if "|" in stripped and i + 1 < n and is_table_sep(lines[i + 1]):
            close_lists(0)
            headers = split_table_row(stripped)
            sep_cells = split_table_row(lines[i + 1])
            aligns = [
                "center" if (sc.startswith(":") and sc.endswith(":")) else ("right" if sc.endswith(":") else "left")
                for sc in sep_cells
            ]
            is_wide = mode == "pocket" and span_wide_tables and len(headers) >= 6
            tbl_cls = ' class="wide-tbl"' if is_wide else ""
            if is_wide:
                out.append('<div class="span-all">')
            out.append(f"<table{tbl_cls}><thead><tr>")
            for j, h in enumerate(headers):
                al = aligns[j] if j < len(aligns) else "left"
                out.append(f'<th style="text-align:{al}">{format_inline(h, mode)}</th>')
            out.append("</tr></thead><tbody>")
            i += 2
            while i < n and lines[i].strip() and "|" in lines[i]:
                row = split_table_row(lines[i])
                out.append("<tr>")
                for j in range(len(headers)):
                    val = row[j] if j < len(row) else ""
                    al = aligns[j] if j < len(aligns) else "left"
                    out.append(f'<td style="text-align:{al}">{format_inline(val, mode)}</td>')
                out.append("</tr>")
                i += 1
            out.append("</tbody></table>")
            if is_wide:
                out.append("</div>")
            continue

        if stripped.startswith(">"):
            close_lists(0)
            bq_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                bq_lines.append(re.sub(r"^\s*>\s?", "", lines[i]))
                i += 1
            inner = "<br />".join(format_inline(bl, mode) for bl in bq_lines if bl.strip())
            out.append(f"<blockquote>{inner}</blockquote>")
            continue

        lm_ul = re.match(r"^(\s*)[-*+]\s+(.+)$", line)
        lm_ol = re.match(r"^(\s*)(\d+)\.\s+(.+)$", line)
        if lm_ul or lm_ol:
            if lm_ul:
                indent = len(lm_ul.group(1).expandtabs(2))
                tag = "ul"
                content = lm_ul.group(2)
            else:
                indent = len(lm_ol.group(1).expandtabs(2))
                tag = "ol"
                content = lm_ol.group(3)
            while list_stack and list_stack[-1][1] > indent:
                t, _ = list_stack.pop()
                out.append(f"</{t}>")
            if not list_stack or list_stack[-1][1] < indent:
                out.append(f"<{tag}>")
                list_stack.append((tag, indent))
            elif list_stack[-1][0] != tag:
                t, _ = list_stack.pop()
                out.append(f"</{t}>")
                out.append(f"<{tag}>")
                list_stack.append((tag, indent))
            out.append(f"<li>{format_inline(content, mode)}</li>")
            i += 1
            continue

        close_lists(0)
        para_lines = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if (
                not nxt
                or re.match(r"^(#{1,4}\s|[-*+]\s|\d+\.\s|>|```|(\*{3,}|-{3,}|_{3,})$)", nxt)
                or re.match(r"^<(div|section|header|footer|table|nav|br|hr|blockquote)\b", nxt, re.I)
                or ("|" in nxt and i + 1 < n and is_table_sep(lines[i + 1]))
            ):
                break
            para_lines.append(nxt)
            i += 1
        out.append(f"<p>{format_inline(' '.join(para_lines), mode)}</p>")

    close_lists(0)
    return "\n".join(out)


def make_pocket_css(density: str, title: str, footer_note: str) -> str:
    d = DENSITY_PRESETS[density]
    return f"""
@page {{
  size: A4 landscape;
  margin: {d['margin']};
  @top-left {{
    content: "{title} · 口袋开卷小册子（横版左右双栏·无书自包含版）";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 6pt;
    color: #555;
    border-bottom: 0.4pt solid #bbb;
    padding-bottom: 1mm;
    white-space: nowrap;
  }}
  @top-right {{
    content: "{footer_note}";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 6pt;
    color: #666;
    border-bottom: 0.4pt solid #bbb;
    padding-bottom: 1mm;
    white-space: nowrap;
  }}
  @bottom-left {{
    content: "考场用法：查名词→A–Z索引 · 搭框架→五大题型/跨章专题 · 写血肉→各章对比表与案例 · ★=重点高频";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 5.8pt;
    color: #666;
    white-space: nowrap;
  }}
  @bottom-right {{
    content: "第 " counter(page) " 页 / 共 " counter(pages) " 页";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 6.2pt;
    font-weight: 700;
    color: #222;
    white-space: nowrap;
  }}
}}
@page :first {{
  @top-left {{ content: none; border: none; }}
  @top-right {{ content: none; border: none; }}
  @bottom-left {{ content: none; }}
  @bottom-right {{ content: none; }}
  margin: 8mm 8mm;
}}
* {{ box-sizing: border-box; }}
body {{
  font-family: "PingFang SC", "Hiragino Sans GB", "Heiti SC", "Songti SC", sans-serif;
  font-size: {d['body_pt']};
  line-height: {d['body_lh']};
  color: #14171a;
  margin: 0; padding: 0;
  -webkit-print-color-adjust: exact;
  print-color-adjust: exact;
}}
.cover {{
  border: 1.6pt solid #1f2937;
  padding: 7mm 8mm 5.5mm 8mm;
  height: 193mm; max-height: 193mm; overflow: hidden;
  display: flex; flex-direction: column; justify-content: space-between;
  page-break-after: always; break-after: page;
}}
.cover-grid {{ display: grid; grid-template-columns: 1.05fr 1.15fr; gap: 8mm; align-items: start; }}
.cover-badge {{ display: inline-block; background: #1f2937; color: #fff; font-size: 7.2pt; font-weight: 700; letter-spacing: 0.8pt; padding: 2pt 7pt; margin-bottom: 4mm; }}
.cover-title {{ font-size: 20pt; font-weight: 800; color: #111827; margin: 0 0 2mm 0; line-height: 1.18; }}
.cover-sub {{ font-size: 9.6pt; font-weight: 600; color: #374151; border-bottom: 1.2pt solid #1f2937; padding-bottom: 2.5mm; margin: 0 0 4mm 0; }}
.cover-box {{ background: #f3f4f6; border-left: 2.5pt solid #1f2937; padding: 3mm 4mm; font-size: 7.1pt; line-height: 1.48; margin-bottom: 3.5mm; }}
.cover-tips {{ border: 0.7pt solid #9ca3af; background: #fafafa; padding: 2.8mm 4mm; font-size: 6.95pt; line-height: 1.44; }}
.cover-tips h4 {{ margin: 0 0 1.5mm 0; font-size: 7.8pt; color: #111827; }}
.cover-tips ol {{ margin: 0; padding-left: 11pt; }}
.cover-toc-title {{ font-size: 8.2pt; font-weight: 700; color: #fff; background: #1f2937; padding: 2pt 5pt; margin: 0 0 2mm 0; }}
.cover-toc {{ width: 100%; border-collapse: collapse; font-size: 6.65pt; line-height: 1.25; }}
.cover-toc td {{ border-bottom: 0.35pt dotted #9ca3af; border-top: none; border-left: none; border-right: none; padding: 1.4pt 2.5pt; }}
.cover-toc td.pg-cell {{ text-align: right; font-weight: 700; color: #1f2937; white-space: nowrap; width: 18mm; }}
.cover-toc tr.zone-row td {{ background: #e5e7eb; font-weight: 700; color: #111827; border-bottom: 0.5pt solid #6b7280; padding: 1.5pt 3pt; }}
.cover-foot {{ border-top: 0.6pt solid #d1d5db; padding-top: 2mm; font-size: 6.5pt; color: #6b7280; display: flex; justify-content: space-between; }}
.page-break {{ page-break-before: always; break-before: page; }}
.zone-banner {{ background: #111827; color: #fff; font-size: 8.8pt; font-weight: 700; padding: 2.2pt 6pt; margin: 0 0 3pt 0; letter-spacing: 0.4pt; column-span: all; }}
.two-col {{ column-count: 2; column-gap: 5.5mm; column-rule: 0.45pt solid #9ca3af; column-fill: auto; }}
.span-all {{ column-span: all; margin: 2pt 0 3pt 0; }}
h1.ch-bar {{ background: #1f2937; color: #fff; font-size: {d['ch_pt']}; font-weight: 700; padding: 1.6pt 4.2pt; margin: {d['ch_margin']}; border-left: 3pt solid #6b7280; break-after: avoid; page-break-after: avoid; }}
h2 {{ font-size: calc({d['body_pt']} + 0.6pt); font-weight: 700; color: #111827; border-bottom: 0.7pt solid #374151; padding: 0.9pt 0 0.5pt 0; margin: 2.8pt 0 1.4pt 0; break-after: avoid; page-break-after: avoid; }}
h3 {{ font-size: calc({d['body_pt']} + 0.1pt); font-weight: 700; color: #1f2937; background: #f1f5f9; border-left: 1.8pt solid #475569; padding: 0.7pt 2.8pt; margin: 2.1pt 0 1.0pt 0; break-after: avoid; page-break-after: avoid; }}
h4 {{ font-size: {d['body_pt']}; font-weight: 700; color: #374151; margin: 1.6pt 0 0.7pt 0; break-after: avoid; }}
p {{ margin: 0 0 1.2pt 0; orphans: 2; widows: 2; }}
ul, ol {{ margin: 0.5pt 0 1.4pt 0; padding-left: 9pt; }}
li {{ margin-bottom: {d['li_mb']}; line-height: {d['body_lh']}; }}
li > ul, li > ol {{ margin-top: 0.35pt; margin-bottom: 0.35pt; }}
blockquote {{ background: #f3f4f6; border-left: 1.8pt solid #374151; margin: 1.1pt 0 1.8pt 0; padding: 1.4pt 3.2pt; color: #1f2937; font-size: calc({d['body_pt']} - 0.3pt); line-height: {d['tbl_lh']}; break-inside: avoid; }}
table {{ width: 100%; border-collapse: collapse; margin: 1.0pt 0 2.0pt 0; font-size: {d['tbl_pt']}; line-height: {d['tbl_lh']}; table-layout: auto; }}
table.wide-tbl {{ font-size: calc({d['tbl_pt']} + 0.15pt); }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; page-break-inside: avoid; }}
th {{ background: #e5e7eb; color: #111827; font-weight: 700; border: 0.35pt solid #6b7280; padding: {d['cell_pad']}; vertical-align: top; }}
td {{ border: 0.35pt solid #9ca3af; padding: {d['cell_pad']}; vertical-align: top; word-break: break-word; }}
tbody tr:nth-child(even) td {{ background: #f9fafb; }}
.star {{ font-weight: 900; color: #111; background: #e5e7eb; border-radius: 1.5pt; padding: 0 1pt; }}
.pg {{ display: inline-block; font-size: 5.1pt; font-weight: 700; color: #1f2937; background: #e5e7eb; border-radius: 1.5pt; padding: 0 1.6pt; line-height: 1.2; white-space: nowrap; }}
code {{ font-family: "Menlo", monospace; font-size: calc({d['body_pt']} - 0.5pt); background: #f3f4f6; padding: 0 1pt; }}
pre {{ background: #f3f4f6; border: 0.4pt solid #cbd5e1; padding: 2pt 3pt; font-size: 5.2pt; white-space: pre-wrap; break-inside: avoid; }}
hr {{ border: none; border-top: 0.4pt dashed #9ca3af; margin: 1.8pt 0; }}
.letter-bar {{ background: #374151; color: #fff; font-weight: 700; font-size: 6pt; padding: 0.6pt 2.8pt; margin: 1.6pt 0 0 0; break-after: avoid; page-break-after: avoid; }}
.index-table {{ font-size: {d['idx_pt']}; line-height: {d['idx_lh']}; margin: 0 0 1.1pt 0; }}
.index-table th {{ padding: {d['idx_pad']}; font-size: {d['idx_pt']}; }}
.index-table td {{ padding: {d['idx_pad']}; }}
.index-table td.term-col {{ width: 29%; }}
.index-table td.loc-col {{ width: 17%; white-space: nowrap; text-align: center; font-weight: 600; color: #1f2937; }}
"""


def make_portrait_css(title: str, footer_note: str) -> str:
    return f"""
@page {{
  size: A4 portrait;
  margin: 12mm 11mm 13mm 11mm;
  @top-left {{
    content: "{title}";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 7pt; color: #666; border-bottom: 0.4pt solid #ccc; padding-bottom: 1.8mm; white-space: nowrap;
  }}
  @top-right {{
    content: "{footer_note}";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 7pt; color: #666; border-bottom: 0.4pt solid #ccc; padding-bottom: 1.8mm; white-space: nowrap;
  }}
  @bottom-left {{
    content: "纸质开卷参考资料 · [P.xx] 对应原书正文页码 · ★=重点高频";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 6.8pt; color: #777; white-space: nowrap;
  }}
  @bottom-right {{
    content: "第 " counter(page) " 页 / 共 " counter(pages) " 页";
    font-family: "PingFang SC", "Hiragino Sans GB", sans-serif;
    font-size: 7.2pt; font-weight: 600; color: #333; white-space: nowrap;
  }}
}}
@page :first {{
  @top-left {{ content: none; border: none; }}
  @top-right {{ content: none; border: none; }}
  @bottom-left {{ content: none; }}
  @bottom-right {{ content: none; }}
  margin: 12mm 11mm;
}}
* {{ box-sizing: border-box; }}
body {{ font-family: "PingFang SC", "Hiragino Sans GB", "Heiti SC", sans-serif; font-size: 8.6pt; line-height: 1.46; color: #181c20; margin: 0; padding: 0; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
.cover {{ border: 2pt solid #1f2937; padding: 12mm 12mm 9mm 12mm; height: 270mm; max-height: 270mm; overflow: hidden; display: flex; flex-direction: column; justify-content: space-between; page-break-after: always; }}
.cover-badge {{ display: inline-block; background: #1f2937; color: #fff; font-size: 8.5pt; font-weight: 600; padding: 3pt 9pt; margin-bottom: 7mm; }}
.cover-title {{ font-size: 25pt; font-weight: 800; color: #111827; margin: 0 0 3.5mm 0; }}
.cover-sub {{ font-size: 12.5pt; font-weight: 600; color: #374151; border-bottom: 1.4pt solid #1f2937; padding-bottom: 5mm; margin: 0 0 7mm 0; }}
.cover-box {{ font-size: 9.2pt; color: #374151; line-height: 1.65; background: #f3f4f6; border-left: 3pt solid #374151; padding: 4.5mm 6mm; margin-bottom: 6mm; }}
.cover-tips {{ border: 0.8pt solid #9ca3af; background: #fafafa; padding: 4.5mm 6mm; font-size: 8.7pt; line-height: 1.56; }}
.cover-tips h4 {{ margin: 0 0 2mm 0; font-size: 9.8pt; }}
.toc-grid {{ display: grid; grid-template-columns: 1fr 1fr; gap: 2pt 10pt; font-size: 8pt; margin-top: 2mm; }}
.toc-item {{ border-bottom: 0.4pt dotted #9ca3af; padding: 1.5pt 0; display: flex; justify-content: space-between; gap: 4pt; }}
.cover-foot {{ border-top: 0.8pt solid #d1d5db; padding-top: 3.5mm; font-size: 7.8pt; color: #6b7280; display: flex; justify-content: space-between; }}
.page-break {{ page-break-before: always; break-before: page; }}
h1.ch-bar {{ background: #1f2937; color: #fff; font-size: 13pt; font-weight: 700; padding: 4pt 8.5pt; margin: 4pt 0 5.5pt 0; border-left: 5pt solid #6b7280; break-after: avoid; }}
h2 {{ font-size: 10.4pt; font-weight: 700; color: #111827; border-bottom: 1.1pt solid #374151; padding: 2pt 0 1.4pt 0; margin: 7.5pt 0 3.5pt 0; break-after: avoid; }}
h3 {{ font-size: 9.1pt; font-weight: 700; color: #1f2937; background: #f3f4f6; border-left: 2.5pt solid #4b5563; padding: 1.6pt 5pt; margin: 5.5pt 0 2.8pt 0; break-after: avoid; }}
h4 {{ font-size: 8.6pt; font-weight: 700; margin: 3.8pt 0 2pt 0; break-after: avoid; }}
p {{ margin: 0 0 3pt 0; }}
ul, ol {{ margin: 1.5pt 0 3.2pt 0; padding-left: 14pt; }}
li {{ margin-bottom: 1.3pt; line-height: 1.4; }}
blockquote {{ background: #f8f9fa; border-left: 2.8pt solid #4b5563; margin: 3pt 0 4pt 0; padding: 3pt 6.5pt; font-size: 8.2pt; break-inside: avoid; }}
table {{ width: 100%; border-collapse: collapse; margin: 2.8pt 0 5pt 0; font-size: 7.8pt; line-height: 1.34; }}
thead {{ display: table-header-group; }}
tr {{ break-inside: avoid; }}
th {{ background: #e5e7eb; color: #111827; font-weight: 700; border: 0.5pt solid #6b7280; padding: 2.6pt 3.8pt; vertical-align: top; }}
td {{ border: 0.5pt solid #9ca3af; padding: 2.2pt 3.8pt; vertical-align: top; word-break: break-word; }}
tbody tr:nth-child(even) td {{ background: #f9fafb; }}
.star {{ font-weight: 900; color: #111; background: #e5e7eb; border-radius: 2pt; padding: 0 1.5pt; }}
.pg {{ display: inline-block; font-size: 6.7pt; font-weight: 600; color: #374151; background: #eceff1; border: 0.4pt solid #cbd5e1; border-radius: 2pt; padding: 0 2.5pt; white-space: nowrap; }}
code {{ font-family: "Menlo", monospace; font-size: 7.8pt; background: #f3f4f6; padding: 0 2pt; }}
pre {{ background: #f3f4f6; border: 0.5pt solid #cbd5e1; padding: 4pt 6pt; font-size: 7.4pt; white-space: pre-wrap; break-inside: avoid; }}
hr {{ border: none; border-top: 0.6pt dashed #9ca3af; margin: 4.5pt 0; }}
.letter-bar {{ background: #374151; color: #fff; font-weight: 700; font-size: 8.3pt; padding: 1.2pt 5pt; margin: 3.5pt 0 0 0; break-after: avoid; }}
.index-table td, .index-table th {{ font-size: 7.2pt; padding: 1.5pt 3pt; line-height: 1.28; }}
"""


# ---------- Config Loading & Auto-Discovery ----------

def load_config(cfg_path: str | None, notes_dir: Path, mode: str) -> dict:
    if cfg_path and Path(cfg_path).exists():
        cfg = json.loads(Path(cfg_path).read_text(encoding="utf-8"))
    else:
        cfg = {}
    cfg.setdefault("title", notes_dir.name)
    cfg.setdefault("subtitle", {
        "pocket": "全书精编口袋开卷小册子（知识 · 思路 · 去重索引一体版）",
        "full": "纸质开卷考试完全手册（全书精编 · 极速索引 · 跨章大题库）",
        "quick": "考场精华速查卡（轻量便携版 · 配合原教材翻查）",
    }[mode])
    cfg.setdefault("source_info", "依据用户提供的课程教材 / 讲义 / 笔记原文精编")
    cfg.setdefault("footer_note", "依据原文精编 · 去重索引版")
    cfg.setdefault("book_stem", f"{re.sub(r'[^\\w\\u4e00-\\u9fff]+', '_', cfg['title']).strip('_')}_{mode}")
    cfg.setdefault("knowledge_map_file", "knowledge_map.md")
    cfg.setdefault("strategies_file", "exam_strategies.md")
    cfg.setdefault("synthesis_file", "master_synthesis.md")
    cfg.setdefault("focus_keywords", [])

    if "chapters" not in cfg or not cfg["chapters"]:
        discovered = []
        for p in sorted(notes_dir.glob("ch*.md")):
            txt = p.read_text(encoding="utf-8")
            h1 = next((l[2:].strip() for l in txt.splitlines() if l.startswith("# ")), p.stem)
            clean_h1 = re.sub(r"[（(][^）)]*P\.\d+[^）)]*[）)]", "", h1).strip()
            m_num = re.search(r"ch(\d+)", p.stem)
            if "intro" in p.stem.lower() or "导论" in clean_h1:
                key = "导论"
            elif "appendix" in p.stem.lower() or "附件" in clean_h1:
                key = "附件"
            elif m_num:
                key = f"第{int(m_num.group(1))}章"
            else:
                key = p.stem
            discovered.append({
                "file": p.name,
                "key": key,
                "title": clean_h1,
                "toc_group": "工具速查" if key == "附件" else "正文精编",
                "book_pages": "",
            })
        cfg["chapters"] = discovered
    return cfg


def build_markers(cfg: dict, notes_dir: Path) -> list[dict]:
    markers: list[dict] = []
    if cfg.get("markers"):
        markers.extend(cfg["markers"])
    else:
        if (notes_dir / cfg["knowledge_map_file"]).exists():
            h1 = next((l[2:].strip() for l in (notes_dir / cfg["knowledge_map_file"]).read_text(encoding="utf-8").splitlines() if l.startswith("# ")), "知识地图")
            markers.append({"key": "知识地图", "pattern": h1[:10], "after": "start"})
        if (notes_dir / cfg["strategies_file"]).exists():
            h1 = next((l[2:].strip() for l in (notes_dir / cfg["strategies_file"]).read_text(encoding="utf-8").splitlines() if l.startswith("# ")), "答题思路")
            markers.append({"key": "五大题型", "pattern": h1[:10], "after": "start"})
        if (notes_dir / cfg["synthesis_file"]).exists():
            syn_txt = (notes_dir / cfg["synthesis_file"]).read_text(encoding="utf-8")
            m = re.search(r"^##\s+(.+)$", syn_txt, re.M)
            if m:
                markers.append({"key": "专题一", "pattern": m.group(1).strip()[:12], "after": "start"})
        markers.append({"key": "AZ索引", "pattern": "第二区·A–Z极速定位去重总索引", "after": "start"})

    for ch in cfg["chapters"]:
        fp = notes_dir / ch["file"]
        if not fp.exists():
            continue
        if ch.get("extra_toc"):
            for ex in ch["extra_toc"]:
                markers.append({"key": ex["key"], "pattern": ex["marker"], "after": "AZ索引"})
        else:
            pat = ch.get("marker") or strip_book_pages(ch["title"]).replace(" ", "")[:14]
            markers.append({"key": ch["key"], "pattern": pat, "after": "AZ索引"})
    return markers


def ch_pages_from_map(chapters: list[str], page_map: dict[str, int]) -> str:
    pgs: list[str] = []
    for c in chapters:
        p = page_map.get(c)
        if p and p > 0 and str(p) not in pgs:
            pgs.append(str(p))
    if not pgs:
        return "p.??"
    return "p." + "/".join(pgs[:3]) + ("…" if len(pgs) > 3 else "")


def build_index_html_block(entries: list[dict], mode: str, page_map: dict[str, int], focus_kws: list[str], orig_raw_count: int | None = None) -> str:
    by_letter: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        by_letter[e.get("letter", "#")].append(e)
    letters = sorted([k for k in by_letter if k != "#"])
    if "#" in by_letter:
        letters.append("#")

    if mode == "pocket":
        note_prefix = f"共 <strong>{len(entries)}</strong> 条（跨章同义词/别名已去重合并、保留完整要点）。"
        if orig_raw_count and orig_raw_count > len(entries):
            note_prefix = f"已将原 {orig_raw_count} 条索引去重合并为 <strong>{len(entries)}</strong> 条。"
        lines = [
            f"<blockquote>{note_prefix} <strong>★</strong>=考纲/重点高频词；末列标出<strong>所属章节与本册精确页码</strong>。</blockquote>",
            "",
        ]
        for lt in letters:
            lbl = f"数字/年份专题（#，{len(by_letter[lt])}条）" if lt == "#" else f"{lt}（{len(by_letter[lt])}条）"
            lines.append(f'<div class="letter-bar">{lbl}</div>')
            lines.append('<table class="index-table"><thead><tr><th>术语 / 学者 / 理论（类）</th><th>核心释义（去重合并）</th><th>章 · 本册页</th></tr></thead><tbody>')
            for e in by_letter[lt]:
                cat_short = {"概念": "概", "理论": "理", "学者": "学", "模型与数据": "模"}.get(e.get("category", "概念"), str(e.get("category", "概"))[:1])
                is_hi = e.get("priority") == "high" or matches_focus(e["term"], focus_kws)
                star = '<span class="star">★</span>' if is_hi else ""
                t = html.escape(e["term"], quote=False)
                b = html.escape(e["brief"], quote=False)
                ch_d = html.escape(e.get("chapter_display") or e.get("chapter", ""), quote=False)
                pg_s = ch_pages_from_map(e.get("chapters") or [e.get("chapter", "")], page_map)
                lines.append(f'<tr><td class="term-col">{star}<strong>{t}</strong> <span style="color:#555">[{cat_short}]</span></td><td>{b}</td><td class="loc-col">{ch_d}<br />{pg_s}</td></tr>')
            lines.append("</tbody></table>")
        return "\n".join(lines)
    else:
        lines = [
            f"<blockquote>本索引共收录 <strong>{len(entries)}</strong> 条（按汉语拼音首字母排序，<strong>★</strong>=重点高频词），对应章节与原书页码。</blockquote>",
            "",
        ]
        for lt in letters:
            lines.append(f'<div class="letter-bar">索引分组：{lt}（{len(by_letter[lt])} 条）</div>')
            lines.append('<table class="index-table"><thead><tr><th>术语 / 学者 / 理论</th><th>类别</th><th>一句话核心释义</th><th>章节</th><th>原书页码</th></tr></thead><tbody>')
            for e in by_letter[lt]:
                is_hi = e.get("priority") == "high" or matches_focus(e["term"], focus_kws)
                star = '<span class="star">★</span>' if is_hi else ""
                t = html.escape(e["term"], quote=False)
                c = html.escape(e.get("category", ""), quote=False)
                b = html.escape(e.get("brief", ""), quote=False)
                ch_d = html.escape(e.get("chapter_display") or e.get("chapter", ""), quote=False)
                pg_o = html.escape(e.get("orig_pages") or e.get("page", ""), quote=False)
                lines.append(f'<tr><td>{star}<strong>{t}</strong></td><td style="text-align:center">{c}</td><td>{b}</td><td style="text-align:center">{ch_d}</td><td style="text-align:center;white-space:nowrap">{pg_o}</td></tr>')
            lines.append("</tbody></table>")
        return "\n".join(lines)


def build_artifacts(
    notes_dir: Path,
    index_path: Path,
    out_dir: Path,
    cfg: dict,
    mode: str,
    density: str,
    page_map: dict[str, int],
    focus_kws: list[str],
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = json.loads(index_path.read_text(encoding="utf-8"))
    report_fp = index_path.with_name(index_path.stem + "_dedup_report.json")
    orig_raw_count = None
    if report_fp.exists():
        orig_raw_count = json.loads(report_fp.read_text(encoding="utf-8")).get("raw_count")

    def load_md(fname: str) -> str:
        fp = notes_dir / fname
        if not fp.exists():
            return ""
        txt = fp.read_text(encoding="utf-8").strip()
        if mode == "pocket":
            txt = strip_book_pages(txt)
            txt = drop_page_columns_from_tables(txt)
        return txt

    km_md = load_md(cfg["knowledge_map_file"])
    strat_md = load_md(cfg["strategies_file"])
    syn_md = load_md(cfg["synthesis_file"])
    idx_block = build_index_html_block(entries, mode, page_map, focus_kws, orig_raw_count)

    ch_mds: list[tuple[dict, str]] = []
    for ch in cfg["chapters"]:
        content = load_md(ch["file"])
        if content:
            ch_mds.append((ch, content))

    stem = cfg["book_stem"]
    if mode != "pocket" and stem.endswith("_pocket"):
        stem = stem[:-7] + f"_{mode}"

    # Pure Markdown output
    md_parts = [f"# {cfg['title']} — {cfg['subtitle']}"]
    if km_md:
        md_parts.append(km_md)
    if strat_md and mode in ("pocket", "full"):
        md_parts.append(strat_md)
    if syn_md:
        md_parts.append(syn_md)
    md_parts.append(f"# A–Z 索引（{len(entries)} 条）\n\n" + re.sub(r"<[^>]+>", " ", idx_block))
    if mode == "quick":
        for ch, cm in ch_mds:
            if ch.get("toc_group") == "工具速查" or "附件" in ch.get("title", ""):
                md_parts.append(cm)
    else:
        for _, cm in ch_mds:
            md_parts.append(cm)
    md_path = out_dir / f"{stem}.md"
    md_path.write_text("\n\n---\n\n".join(md_parts), encoding="utf-8")

    # HTML assembly
    def pm(key: str) -> str:
        val = page_map.get(key)
        return f"p.{val}" if val and val > 0 else "p.??"

    focus_note = f"<br /><strong>重点加星（★）：</strong>已自动标出 {len(focus_kws)} 个考纲/高频词" if focus_kws else ""
    if mode == "pocket":
        rows: list[tuple[str, str, str]] = [("zone-row", "考场破题总纲与去重索引", "")]
        if km_md:
            rows.append(("", "全书知识地图（横铺一页通览）", pm("知识地图")))
        if strat_md:
            rows.append(("", "五大题型答题思路与破题路由", pm("五大题型")))
        if syn_md:
            rows.append(("", "跨章综合对比与大题万能库", pm("专题一")))
        rows.append(("", f"A–Z 去重定位总索引（{len(entries)} 条）", pm("AZ索引")))

        grouped_seen: set[str] = set()
        for ch, _ in ch_mds:
            grp = ch.get("toc_group", "正文精编")
            if grp not in grouped_seen:
                rows.append(("zone-row", grp, ""))
                grouped_seen.add(grp)
            if ch.get("extra_toc"):
                for ex in ch["extra_toc"]:
                    rows.append(("", ex["label"], pm(ex["key"])))
            else:
                lbl = strip_book_pages(ch["title"])
                rows.append(("", lbl, pm(ch["key"])))

        toc_html = "".join(
            f'<tr class="{c}"><td>{html.escape(l)}</td><td class="pg-cell">{pg}</td></tr>'
            for c, l, pg in rows
        )
        cover_html = f"""
<div class="cover">
  <div class="cover-grid">
    <div>
      <div class="cover-badge">无书开卷专用 · 横版 A4 左右双栏 · 密度：{density}</div>
      <h1 class="cover-title">{html.escape(cfg['title'])}</h1>
      <div class="cover-sub">{html.escape(cfg['subtitle'])}</div>
      <div class="cover-box">
        <strong>来源信息：</strong>{html.escape(cfg['source_info'])}<br />
        <strong>核心设计：</strong>面向<strong>不能携带原书</strong>的考场——完整保留核心知识与对比表，剥离原书页码干扰，内置<strong>{len(entries)} 条去重 A–Z 索引</strong>，所有导航与索引均定位<strong>本册精确页码</strong>。{focus_note}
      </div>
      <div class="cover-tips">
        <h4>考场 30 秒实战流程</h4>
        <ol>
          <li><strong>定框架：</strong>看题干关键词 → 翻“答题思路与路由”（{pm('五大题型')}）锁定跨章组合。</li>
          <li><strong>查名词：</strong>翻“A–Z 去重索引”（{pm('AZ索引')}），3 秒看释义并按 <code>p.xx</code> 翻本册详述。</li>
          <li><strong>写对比：</strong>调取“跨章专题”与各章“核心对比表”，按统一维度成对对比。</li>
          <li><strong>攻压轴：</strong>跨章串联 ≥3 个模块，并优先命中带 <strong>★</strong> 的高频考点。</li>
        </ol>
      </div>
    </div>
    <div>
      <div class="cover-toc-title">本册精确页码导航（直接翻到对应页码）</div>
      <table class="cover-toc">{toc_html}</table>
    </div>
  </div>
  <div class="cover-foot">
    <span>推荐打印：A4 横向 · 双面短边翻页 · 黑白灰度高清 · 分区贴便利贴</span>
    <span>openbook-exam-booklet 自包含终版</span>
  </div>
</div>
"""
        z1_inner = ""
        if km_md:
            z1_inner += md_to_html(km_md, mode, span_wide_tables=True, focus_kws=focus_kws) + "\n"
        if strat_md:
            z1_inner += md_to_html(strat_md, mode, span_wide_tables=False, focus_kws=focus_kws) + "\n"
        if syn_md:
            z1_inner += md_to_html(syn_md, mode, span_wide_tables=True, focus_kws=focus_kws) + "\n"
        zone1 = f'<div class="zone-banner">第一区 · 知识地图 · 五大题型答题思路 · 跨章综合对比与大题库</div>\n<div class="two-col">\n{z1_inner}</div>\n'
        zone2 = f'<div class="page-break"></div>\n<div class="zone-banner">第二区 · A–Z 极速定位去重总索引（共 {len(entries)} 条，[概]=概念 [理]=理论 [学]=学者 [模]=模型与数据，★=重点）</div>\n<div class="two-col">\n{idx_block}\n</div>\n'
        ch_html = "\n".join(md_to_html(cm, mode, span_wide_tables=False, focus_kws=focus_kws) for _, cm in ch_mds)
        zone3 = f'<div class="page-break"></div>\n<div class="zone-banner">第三区 · 各章精编全录与工具速查</div>\n<div class="two-col">\n{ch_html}\n</div>\n'
        css = make_pocket_css(density, cfg["title"], cfg["footer_note"])
        body_html = cover_html + zone1 + zone2 + zone3
    else:
        toc_items = "".join(
            f'<div class="toc-item"><span>{html.escape(ch["title"])}</span><span>{html.escape(ch.get("book_pages",""))}</span></div>'
            for ch, _ in ch_mds
        )
        cover_html = f"""
<div class="cover">
  <div>
    <div class="cover-badge">{"纸质开卷完全手册（竖版）" if mode == "full" else "考场精华速查卡（竖版便携）"}</div>
    <h1 class="cover-title">{html.escape(cfg['title'])}</h1>
    <div class="cover-sub">{html.escape(cfg['subtitle'])}</div>
    <div class="cover-box">
      <strong>来源信息：</strong>{html.escape(cfg['source_info'])}<br />
      <strong>页码规则：</strong>文中 <code>[P.xx]</code> 标签对应原书正文印刷页码。{focus_note}
    </div>
    <div class="cover-tips">
      <h4>考场使用建议</h4>
      <ul>
        <li>名词解释先查 A–Z 索引（共 {len(entries)} 条），按首字母定位原书页码；</li>
        <li>对比题与论述题优先查阅跨章综合专题与各章核心对比表；</li>
        <li>标有 <strong>★</strong> 的词条/小节为考纲或真题高频考点。</li>
      </ul>
    </div>
    <div style="margin-top:6mm;">
      <div style="font-size:8.8pt;font-weight:700;border-bottom:1pt solid #374151;padding-bottom:1.5pt;">章节导航</div>
      <div class="toc-grid">{toc_items}</div>
    </div>
  </div>
  <div class="cover-foot">
    <span>推荐打印：A4 竖向双面打印 · 黑白灰度清晰可读</span>
    <span>openbook-exam-booklet 生成</span>
  </div>
</div>
"""
        parts_html = []
        if km_md:
            parts_html.append(md_to_html(km_md, mode, span_wide_tables=False, focus_kws=focus_kws))
        if strat_md and mode == "full":
            parts_html.append('<div class="page-break"></div>\n' + md_to_html(strat_md, mode, span_wide_tables=False, focus_kws=focus_kws))
        parts_html.append('<div class="page-break"></div>\n<h1 class="ch-bar">A–Z 极速定位总索引</h1>\n' + idx_block)
        if syn_md:
            parts_html.append('<div class="page-break"></div>\n' + md_to_html(syn_md, mode, span_wide_tables=False, focus_kws=focus_kws))
        target_chs = [c for c in ch_mds if mode == "full" or c[0].get("toc_group") == "工具速查" or "附件" in c[0].get("title", "")]
        for _, cm in target_chs:
            parts_html.append('<div class="page-break"></div>\n' + md_to_html(cm, mode, span_wide_tables=False, focus_kws=focus_kws))
        css = make_portrait_css(cfg["title"], cfg["footer_note"])
        body_html = cover_html + "\n".join(parts_html)

    html_path = out_dir / f"{stem}.html"
    html_path.write_text(
        f'<!DOCTYPE html>\n<html lang="zh-CN">\n<head>\n<meta charset="utf-8" />\n<title>{html.escape(stem)}</title>\n<style>{css}</style>\n</head>\n<body>\n{body_html}\n</body>\n</html>\n',
        encoding="utf-8",
    )
    return md_path, html_path


def cmd_build(args: argparse.Namespace) -> None:
    notes_dir = Path(args.notes_dir).resolve()
    index_path = Path(args.index).resolve()
    out_dir = Path(args.out_dir).resolve()
    cfg = load_config(args.config, notes_dir, args.mode)
    focus_kws = parse_keywords(args.focus_keywords, cfg.get("focus_keywords"))
    page_map = json.loads(Path(args.page_map).read_text(encoding="utf-8")) if args.page_map else {}
    md_path, html_path = build_artifacts(notes_dir, index_path, out_dir, cfg, args.mode, args.density, page_map, focus_kws)
    print(f"Success! Built ({args.mode}/{args.density}):\n  MD:   {md_path}\n  HTML: {html_path}")


# ---------- PDF Export (Multi-browser + WKWebView fallback + 2-Pass + --max-pages) ----------

def render_pdf_once(html_path: Path, pdf_path: Path, orientation: str) -> str:
    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    html_url = html_path.resolve().as_uri()
    errors: list[str] = []
    tried = set()
    for name, bin_path in BROWSER_CANDIDATES:
        if not bin_path or not Path(bin_path).exists() or bin_path in tried:
            continue
        tried.add(bin_path)
        res = subprocess.run(
            [bin_path, "--headless", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf_path}", html_url],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000:
            return name
        errors.append(f"{name}: rc={res.returncode} {res.stderr.strip()[:240]}")

    # Fallback: native Swift WKWebView NSPrintOperation
    pdf_tools = ensure_swift_bin("pdf_tools")
    res = subprocess.run([str(pdf_tools), "webkit-pdf", str(html_path), str(pdf_path), orientation], capture_output=True, text=True)
    if res.returncode == 0 and pdf_path.exists() and pdf_path.stat().st_size > 1000:
        return "WKWebView"
    errors.append(f"WKWebView: rc={res.returncode} {res.stderr.strip()[:240]}")
    fail("All PDF exporters failed:\n  " + "\n  ".join(errors) + "\n(Note: inside a sandbox, retry export-pdf with BypassSandbox: true.)")
    return ""


def get_pdf_page_count(pdf_path: Path) -> int:
    pdf_tools = ensure_swift_bin("pdf_tools")
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        tmp = Path(tf.name)
    try:
        res = subprocess.run([str(pdf_tools), "verify", str(pdf_path), str(tmp)], capture_output=True, text=True)
        if res.returncode != 0:
            fail(f"pdf_tools verify failed: {res.stderr}")
        return int(json.loads(tmp.read_text(encoding="utf-8"))["page_count"])
    finally:
        tmp.unlink(missing_ok=True)


def extract_page_map(pdf_path: Path, markers: list[dict], out_map: Path) -> dict[str, int]:
    pdf_tools = ensure_swift_bin("pdf_tools")
    with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
        json.dump(markers, tf, ensure_ascii=False, indent=2)
        m_path = Path(tf.name)
    try:
        res = subprocess.run([str(pdf_tools), "page-map", str(pdf_path), str(m_path), str(out_map)], capture_output=True, text=True)
        if res.returncode != 0:
            fail(f"pdf_tools page-map failed: {res.stderr}")
        return json.loads(out_map.read_text(encoding="utf-8"))
    finally:
        m_path.unlink(missing_ok=True)


def cmd_export_pdf(args: argparse.Namespace) -> None:
    notes_dir = Path(args.notes_dir).resolve()
    index_path = Path(args.index).resolve()
    out_dir = Path(args.out_dir).resolve()
    cfg = load_config(args.config, notes_dir, args.mode)
    focus_kws = parse_keywords(args.focus_keywords, cfg.get("focus_keywords"))
    orient = "landscape" if args.mode == "pocket" else "portrait"
    markers = build_markers(cfg, notes_dir)
    map_out = out_dir / ".booklet_page_map.json"

    if args.max_pages and args.mode == "pocket":
        start_i = DENSITY_ORDER.index(args.density)
        densities_to_try = DENSITY_ORDER[start_i:]
    else:
        densities_to_try = [args.density]

    final_engine = ""
    final_pages = 0
    chosen_density = densities_to_try[0]
    md_path = html_path = pdf_path = Path()

    for dens in densities_to_try:
        chosen_density = dens
        md_path, html_path = build_artifacts(notes_dir, index_path, out_dir, cfg, args.mode, dens, {}, focus_kws)
        pdf_path = html_path.with_suffix(".pdf")
        final_engine = render_pdf_once(html_path, pdf_path, orient)
        final_pages = get_pdf_page_count(pdf_path)

        if args.max_pages and final_pages > args.max_pages and dens != densities_to_try[-1]:
            print(f"Density '{dens}' yielded {final_pages} pages (> max {args.max_pages}); tightening...")
            continue
        break

    # 2-pass exact internal page injection (up to 3 iterations for fixed-point convergence)
    converged = True
    if args.two_pass and args.mode == "pocket":
        prev_map: dict[str, int] = {}
        converged = False
        for pass_num in range(1, 4):
            cur_map = extract_page_map(pdf_path, markers, map_out)
            if cur_map == prev_map:
                converged = True
                break
            prev_map = cur_map
            md_path, html_path = build_artifacts(notes_dir, index_path, out_dir, cfg, args.mode, chosen_density, cur_map, focus_kws)
            final_engine = render_pdf_once(html_path, pdf_path, orient)
            final_pages = get_pdf_page_count(pdf_path)
            if pass_num == 3:
                verify_map = extract_page_map(pdf_path, markers, map_out)
                converged = (verify_map == cur_map)

    if args.max_pages and final_pages > args.max_pages:
        print(
            f"WARNING: Reached readability floor ('{chosen_density}') at {final_pages} pages "
            f"(requested --max-pages {args.max_pages}). Consider trimming essay outlines or using --mode quick.",
            file=sys.stderr,
        )
    print(
        f"Success! Exported PDF via {final_engine}: {pdf_path}\n"
        f"  Pages={final_pages}, mode={args.mode}, density={chosen_density}, two_pass_converged={converged}"
    )


# ---------- QA & Preview ----------

def cmd_qa(args: argparse.Namespace) -> None:
    pdf_path = Path(args.pdf).resolve()
    html_path = Path(args.html).resolve()
    index_path = Path(args.index).resolve()
    html_txt = html_path.read_text(encoding="utf-8")
    idx_entries = json.loads(index_path.read_text(encoding="utf-8"))

    # Duplicate check
    seen = set()
    dups = []
    for it in idx_entries:
        k = re.sub(r"[\s·•\-—_/,，、:：；;《》]+", "", strip_parens(it["term"]).lower())
        if len(k) >= 2 and k in seen:
            dups.append(it["term"])
        seen.add(k)

    placeholder_hits = re.findall(r"p\.\?\?|p\.00|TODO|FIXME|\[MISSING", html_txt)
    leaked_book_tags = re.findall(r"\[(?:导论\s*|第\d+章\s*)?P\.\s*\d+", html_txt) if args.mode == "pocket" else []
    raw_bold_in_bq = re.findall(r"<blockquote>[^<]*\*\*", html_txt)

    missing_chapters: list[str] = []
    if args.config and Path(args.config).exists():
        cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
        for ch in cfg.get("chapters", []):
            if ch.get("extra_toc"):
                for ex in ch["extra_toc"]:
                    probe = ex.get("marker", ex.get("label", ""))[:8]
                    if probe and probe not in html_txt:
                        missing_chapters.append(ex.get("label", probe))
            else:
                title_probe = re.sub(r"[（(][^）)]*[）)]", "", ch["title"]).strip()[:8]
                if title_probe and title_probe not in html_txt:
                    missing_chapters.append(ch["title"])

    pdf_tools = ensure_swift_bin("pdf_tools")
    with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as tf:
        v_tmp = Path(tf.name)
    try:
        v_cmd = [str(pdf_tools), "verify", str(pdf_path), str(v_tmp)]
        if args.search_term:
            v_cmd.append(args.search_term)
        res = subprocess.run(v_cmd, capture_output=True, text=True)
        if res.returncode != 0:
            fail(f"pdf_tools verify failed: {res.stderr}")
        v_info = json.loads(v_tmp.read_text(encoding="utf-8"))
    finally:
        v_tmp.unlink(missing_ok=True)

    previews: list[str] = []
    if args.preview_dir:
        total_p = v_info["page_count"]
        if args.preview_pages:
            p_list = args.preview_pages
        else:
            cand = sorted(set([1, min(2, total_p), min(5, total_p), max(1, total_p // 2), total_p]))
            p_list = ",".join(str(x) for x in cand)
        r_res = subprocess.run([str(pdf_tools), "render-preview", str(pdf_path), args.preview_dir, p_list, "1684"], capture_output=True, text=True)
        if r_res.returncode == 0:
            previews = sorted(str(p) for p in Path(args.preview_dir).glob("preview_p*.png"))

    ok = (
        len(dups) == 0
        and len(placeholder_hits) == 0
        and len(leaked_book_tags) == 0
        and len(raw_bold_in_bq) == 0
        and len(missing_chapters) == 0
        and (not args.max_pages or v_info["page_count"] <= args.max_pages)
    )
    report = {
        "passed": ok,
        "pdf": v_info,
        "index_count": len(idx_entries),
        "index_duplicates": dups,
        "placeholder_hits": placeholder_hits[:20],
        "leaked_original_page_tags": leaked_book_tags[:20],
        "raw_bold_in_blockquote": len(raw_bold_in_bq),
        "missing_chapters": missing_chapters,
        "previews": previews,
    }
    if args.output:
        op = Path(args.output).resolve()
        op.parent.mkdir(parents=True, exist_ok=True)
        op.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"QA {'PASSED' if ok else 'FAILED'}: {v_info['page_count']} pages ({v_info['orientation']}), index={len(idx_entries)} (dups={len(dups)}), placeholders={len(placeholder_hits)}, leaked_P={len(leaked_book_tags)}, missing_ch={len(missing_chapters)}")
    if previews:
        print(f"  Previews: {len(previews)} PNGs in {args.preview_dir}")
    if not ok:
        sys.exit(1)


# ---------- CLI Parser ----------

def main() -> None:
    parser = argparse.ArgumentParser(description="Open-Book Exam Booklet CLI (zero external dependencies)")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest", help="Inspect, extract, or OCR PDF/PPTX/DOCX/DOC/MD/TXT inputs")
    p_ing.add_argument("--inputs", nargs="+", required=True)
    p_ing.add_argument("--out-dir", required=True)
    p_ing.add_argument("--inspect-only", action="store_true")
    p_ing.add_argument("--ocr-scale", type=float, default=2.0)
    p_ing.add_argument("--concurrency", type=int, default=4)
    p_ing.add_argument("--chunk-pages", type=int, default=20)
    p_ing.add_argument("--pdf-offset", type=int, default=None, help="printed_page = pdf_page - pdf_offset")
    p_ing.set_defaults(func=cmd_ingest)

    p_ded = sub.add_parser("dedup-index", help="Merge, deduplicate, and Pinyin-sort index JSON batches")
    p_ded.add_argument("--input-glob", required=True)
    p_ded.add_argument("--output", required=True)
    p_ded.add_argument("--aliases", default=None)
    p_ded.add_argument("--focus-keywords", default=None)
    p_ded.set_defaults(func=cmd_dedup_index)

    p_bld = sub.add_parser("build", help="Assemble Markdown and print-ready HTML booklet")
    p_bld.add_argument("--notes-dir", required=True)
    p_bld.add_argument("--index", required=True)
    p_bld.add_argument("--out-dir", required=True)
    p_bld.add_argument("--config", default=None)
    p_bld.add_argument("--mode", choices=["pocket", "full", "quick"], default="pocket")
    p_bld.add_argument("--density", choices=DENSITY_ORDER, default="dense")
    p_bld.add_argument("--page-map", default=None)
    p_bld.add_argument("--focus-keywords", default=None)
    p_bld.set_defaults(func=cmd_build)

    p_exp = sub.add_parser("export-pdf", help="Build and export PDF with optional 2-pass & --max-pages")
    p_exp.add_argument("--notes-dir", required=True)
    p_exp.add_argument("--index", required=True)
    p_exp.add_argument("--out-dir", required=True)
    p_exp.add_argument("--config", default=None)
    p_exp.add_argument("--mode", choices=["pocket", "full", "quick"], default="pocket")
    p_exp.add_argument("--density", choices=DENSITY_ORDER, default="dense")
    p_exp.add_argument("--two-pass", action="store_true")
    p_exp.add_argument("--max-pages", type=int, default=None)
    p_exp.add_argument("--focus-keywords", default=None)
    p_exp.set_defaults(func=cmd_export_pdf)

    p_qa = sub.add_parser("qa", help="Validate booklet HTML/index/PDF and render preview PNGs")
    p_qa.add_argument("--pdf", required=True)
    p_qa.add_argument("--html", required=True)
    p_qa.add_argument("--index", required=True)
    p_qa.add_argument("--config", default=None)
    p_qa.add_argument("--mode", choices=["pocket", "full", "quick"], default="pocket")
    p_qa.add_argument("--max-pages", type=int, default=None)
    p_qa.add_argument("--search-term", default="")
    p_qa.add_argument("--preview-dir", default=None)
    p_qa.add_argument("--preview-pages", default=None)
    p_qa.add_argument("--output", default=None)
    p_qa.set_defaults(func=cmd_qa)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
