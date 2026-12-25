# Chapter Compilation Template, Index Schema & Config Format

## 1. Standard Chapter Guide Template (`chXX.md`)

Use consistent Markdown headings so `booklet_cli.py` renders crisp section bars and clean tables in both `pocket` and `full` modes.

```markdown
# 第X章 章名（原书 P.xx–P.yy）
> **本章核心脉络**：用2–3句话概括本章核心问题、主线逻辑与考试定位。

## 一、核心概念与名词解释速查表
| 概念（含英文原名/缩写） | 核心定义与要点（可直接作答名词解释） | 原书页码 |
| :--- | :--- | :---: |
| **概念名**（English） | 精准定义 + 构成维度 + 提出学者/意义 | `[P.xx]` |

## 二、分节核心理论、机制与实证要点
### 第一节 节名
（按原教材/PPT结构分点梳理理论流派、公式/定理、机制、代表学者与著作、关键案例/数据、争论与局限，关键处标 `[P.xx]`；若某重点与用户提供的考纲/真题命中，前缀加 `★ `。）

## 三、本章核心对比表
（1–2 张并列对比表，整理本章最易出辨析/比较题的理论、模型、算法、法条或制度机制。）

## 四、本土专题 / 典型案例与拓展应用
（人文社科：中国本土议题与制度转型；经管法学：典型判例/政策/市场案例；理工医学：经典例题/工程应用/临床场景。）

## 五、高频简答 / 论述 / 计算题答题提纲
### 题1：题目表述
1. 采分点一（核心词加粗）...
2. 采分点二...
```

> **Note**: In `pocket` mode, `booklet_cli.py` automatically strips `（原书 P.xx–P.yy）`, `[P.xx]` badges, and the `原书页码` table column so tables become ultra-compact and book-free.

## 2. Cross-Disciplinary Section Adaptations

| Discipline | Adjust Section 1 (Table) | Adjust Section 2 (Core Body) | Adjust Section 4 (Cases/Context) | Adjust Section 5 (Exam Prompts) |
| :--- | :--- | :--- | :--- | :--- |
| **人文 / 社科** | 核心概念、英文、学者定义 | 理论流派、争论、实证结论与数据 | 中国本土议题、历史转型与政策语境 | 名词解释、辨析、材料分析、论述提纲 |
| **经管 / 金融** | 术语、指标口径、计算公式 | 经济学假设、推导结论、模型适用条件 | 宏观政策、市场案例、国内外数据对比 | 计算步骤、图形/机制分析、政策评价 |
| **法学** | 法理概念、构成要件、法条号 | 学说争鸣、法律原则、适用顺位与例外 | 指导性案例、司法解释、新旧法对比 | 案例分析（请求权/罪名构成三阶层）、法条辨析 |
| **理工 / 医学** | 定义、定理名称、符号与单位 | 核心公式、推导思路、边界条件、算法复杂度 | 典型例题套路、实验/临床表现与鉴别诊断 | 计算题模板、证明关键步、排错/鉴别清单 |

## 3. Structured Index JSON Schema (`index_batchN.json`)

Each subagent outputs a valid UTF-8 JSON array. Keep `brief` crisp (≤45 Chinese characters) so the A–Z index remains scannable.

```json
[
  {
    "term": "术语 / 理论 / 学者 / 模型 / 公式名",
    "category": "概念|理论|学者|模型与数据",
    "brief": "一句话精准速查释义（≤45字，不截断）",
    "chapter": "第X章",
    "page": "P.xx",
    "priority": "normal"
  }
]
```

- `category` values (mapped in `pocket` index badges): `概念` → `[概]`, `理论` → `[理]`, `学者` → `[学]`, `模型与数据` → `[模]` (other disciplines may also use `公式`/`法条`/`案例` → auto-takes first char).
- `priority`: optional; set `"high"` when the term matches a user-supplied syllabus, review outline, or past exam paper (automatically renders `★` in the A–Z index and boosts scan visibility).
- `chapter`: use clean consistent keys matching `config.json`'s `chapters[].key` (e.g., `"导论"`, `"第1章"`, `"第2章"`, `"附件一"`, `"附件二"`, or `"Lec1"`).

## 4. Optional `aliases.json` Format (for `dedup-index`)

```json
{
  "becker": "贝克尔（Becker）",
  "布尔迪厄与文化资本": "布尔迪厄（Bourdieu）",
  "mmi": "MMI（最大化维持不平等）"
}
```
Keys are matched case-insensitively against raw terms and parenthetical-stripped terms.

## 5. `config.json` Schema (for `build`, `export-pdf`, `qa`)

```json
{
  "title": "课程/教材名称",
  "subtitle": "全书精编口袋开卷小册子（知识 · 思路 · 去重索引一体版）",
  "source_info": "作者主编《书名》（出版社，年份，版次）",
  "book_stem": "课程名_口袋开卷小册子_横版双栏",
  "footer_note": "依据教材原文精编 · 去重索引版",
  "knowledge_map_file": "knowledge_map.md",
  "strategies_file": "exam_strategies.md",
  "synthesis_file": "master_synthesis.md",
  "focus_keywords": ["重点词1", "重点词2"],
  "chapters": [
    {"file": "ch00_intro.md", "key": "导论", "title": "导论 导论名称", "toc_group": "正文精编", "book_pages": "P.1–P.11"},
    {"file": "ch01.md", "key": "第1章", "title": "第一章 章名", "toc_group": "正文精编", "book_pages": "P.13–P.30"},
    {"file": "ch17_appendices.md", "key": "附件", "title": "附件一 & 附件二", "toc_group": "工具速查", "book_pages": "P.312–P.315",
     "extra_toc": [
       {"key": "附件一", "label": "附件一 抽样调查数据简介", "marker": "国内外核心抽样调查数据速查表"},
       {"key": "附件二", "label": "附件二 常用统计模型速查表", "marker": "常用统计模型速查表"}
     ]}
  ],
  "markers": [
    {"key": "知识地图", "pattern": "全书五大板块知识地图", "after": "start"},
    {"key": "五大题型", "pattern": "考场五大题型高分答题思路", "after": "start"},
    {"key": "专题一", "pattern": "专题一：", "after": "start"},
    {"key": "AZ索引", "pattern": "第二区·A–Z极速定位去重总索引", "after": "start"}
  ]
}
```
If `chapters` is omitted, `booklet_cli.py` auto-discovers `ch*.md` in `--notes-dir` in sorted order and derives simple titles/markers from each file's `# ` heading.

## 6. Parallel Subagent Dispatch Prompt Template

```text
你负责精读 `<course/book>` 的以下原文文件，制作专为纸质开卷考试优化的精编笔记与索引 JSON。

【输入文件】（完整读取全部内容，不可只读开头）
1. `<path>/01_ch01.txt` → `<out>/ch01.md`
2. `<path>/02_ch02.txt` → `<out>/ch02.md`
3. 合并索引 JSON → `<out>/index_batch1.json`

【重点/考纲关键词（如用户提供，命中处加 ★ 并在索引中设 "priority": "high"）】
<keywords or 无>

【硬性要求】
- 严格遵循 `references/anti_hallucination.md` 与 `references/chapter_template.md`：绝不编造教材外学者、数据、公式、年份或页码；明显 OCR 错字按语义修正，模糊/缺失图表标 `（OCR待核）`。
- 页码标签统一用 `[P.xx]`，严格以每页实际印刷页码为准（核对偏移量）。
- 每章输出 20–35 条最重要索引项，`brief` ≤45 字且句子完整。
```
