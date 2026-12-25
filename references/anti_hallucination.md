# Self-Contained Cross-Disciplinary Anti-Hallucination Rules

Every booklet compiled with `openbook-exam-booklet` must strictly obey these rules across **all disciplines** (humanities, social sciences, law, economics, management, engineering, natural sciences, and medicine).

## R1: Zero Fabrication
- **Never invent** author names, paper/book titles, publication years, journal volumes, page numbers, case citations, statute article numbers, historical dates, experimental values, or formula parameters.
- If a detail is absent or unclear in the extracted source text, mark it `（原文未详）` or `（待查证）` instead of filling in a plausible guess.

## R2: Strict OCR & Chart Integrity
- Scanned PDFs frequently drop chart axis labels, plot line values, table borders, mathematical subscripts/superscripts, Greek symbols (`α/β/σ`), minus signs (`-` vs. `一`), and chemical/unit notations.
- When fixing **obvious single-character OCR typos** (e.g., `收人` → `收入`, `不乎等` → `不平等`), proceed silently if context makes the word unambiguous.
- When a **numerical value, table cell alignment, formula sign, proper noun spelling, or year** is ambiguous or missing from OCR:
  - Do **NOT** reconstruct missing chart points or invent numbers from training memory.
  - Report only trends explicitly confirmed by surrounding prose.
  - Tag uncertain items explicitly as `（OCR待核）`.
- Always check table row/column totals (e.g., percentages summing to ≈100%) when restoring tables whose grid lines were dropped by OCR.

## R3: Grounding Before Synthesis
- **Do not extrapolate** a chapter's or paper's argument from its heading alone. Read the full assigned chapter file before summarizing.
- **Do not confuse** the textbook author's own position with views of scholars they cite or critique.
- **Mandatory `grep` check before writing `master_synthesis.md`**: Before referencing any scholar, theorem, debate, statute, or formula in the cross-chapter synthesis, verify via `grep` that it actually exists in the compiled `ch*.md` notes or `raw/` OCR files. External textbook favorites that do not appear in the user's source materials must NOT be mixed in silently. (If a user explicitly asks to add external background knowledge, clearly label it `[补充扩展]`.)

## R4: Page Number Verification
- Never assume `printed_page = pdf_page` or guess a constant offset.
- Sample 3–5 chapter openings and middle pages from OCR output to confirm the exact offset (e.g., `printed_page = pdf_page - 13`), and respect any misnumbered/unnumbered opener or misplaced pages on a per-page basis.
- In **`pocket` mode** (no book allowed), strip original `[P.xx]` textbook citations and rely strictly on **2-pass verified internal booklet pages** (`p.X`).

## R5: Pre-Delivery Audit Checklist
- [ ] Every core concept, theorem, scholar, formula, or statute traces directly to an assigned source file.
- [ ] Zero fabricated chart points, quotes, years, or statute numbers.
- [ ] Missing/corrupted OCR figures are honestly tagged `（OCR待核）` instead of guessed.
- [ ] All index entries match the actual chapters where they appear.
- [ ] Every `p.X` page number in `pocket` mode matches the actual rendered PDF page (fixed-point verified).
