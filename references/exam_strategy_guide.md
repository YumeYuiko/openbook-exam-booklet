# Exam Strategy Guide & Focus Weighting (`★`)

This reference guides how to author `exam_strategies.md` inside any booklet so students can turn raw knowledge into high-scoring exam answers under time pressure.

## 1. Universal Five-Type Answer Blueprint

Tailor concrete examples to the subject discipline while keeping the crisp tabular structure:

| 题型 | 踩分步骤结构 | 常见失分雷区 & 提分技巧 |
| :--- | :--- | :--- |
| **名词解释 / 定义题** | ① 精准定义（属种/核心属性）→ ② 关键构成/维度/公式或提出者（2–3点）→ ③ 理论意义/适用边界/典型例子（1句）。 | 避免只抄半句；尽量写出**英文原名/缩写 + 代表学者/出处 + 至少 1 组对比概念**。 |
| **简答题** | ① 总起破题（1句界定归属）→ ② 分点列条（①②③④，**每点首句亮黑体核心词**，后接机制/要点）→ ③ 简短小结。 | 忌整段不分点；适当嵌入 1–2 个精确数据、定理条件或法条/案例锚点。 |
| **辨析 / 比较题** | ① 定性判断/共同前提 → ② **四维并列对比**（前提假设 → 核心机制/标准 → 结论/公式 → 适用边界与局限）→ ③ 辩证联系/综合评价。 | 忌“先讲完 A 再讲 B”；必须按同一维度成对写（“在……上，A 主张……，而 B 主张……”）。 |
| **材料 / 案例 / 计算分析题** | ① 现象/问题定性（用教材术语“翻译”材料或列已知条件）→ ② 调用 **2–3 个理论/定理/法条**诊断（标注公式或要件）→ ③ 结合材料细节/数据逐层推导或计算 → ④ 对策/结论与边界检验。 | 忌脱离材料空背理论或只写直觉感受；每条理论后必须挂钩材料原句或具体数值。 |
| **压轴论述 / 综合题** | ① 引入破题（核心张力 + 明确论点）→ ② 概念与理论谱系 → ③ 多维机制与实证/案例展开 → ④ 现实语境/局限反思 → ⑤ 结语升华。 | 至少**跨 3 个章节**串联视角，避免局限单章内容、平铺直叙。 |

## 2. Keyword-to-Module Routing Table

For every course booklet, build a compact table mapping likely exam prompt keywords → primary + secondary booklet modules → must-cite anchors:

```markdown
| 试卷高频关键词 | 优先联动调用的模块（主查 + 辅查） | 必备理论 / 公式 / 学者 / 数据锚点 |
| :--- | :--- | :--- |
| **★ 高频考纲词A / 关联词** | 专题一 + 第X章 + 第Y章 | 学者/定理/核心结论/关键数字 |
```

## 3. Handling User-Provided Syllabus, Teacher Highlights & Past Papers (`★`)

When the user provides any of:
- Teacher review outline / “划重点” list
- Official course syllabus
- Past exam papers (往年真题 / 样卷)

Follow this weighting protocol:
1. **Extract focus keywords**: Deduplicate recurring terms, theories, models, and question angles into a list (pass to `booklet_cli.py` via `--focus-keywords` or `config.json`'s `"focus_keywords"` array).
2. **Tag priority across 3 layers**:
   - **Chapter headings / subheadings**: Prefix matched sections with `★ ` during Stage 2 compilation (e.g., `### ★ 第三节 ...`).
   - **A–Z Index entries**: Set `"priority": "high"` in `index_batchN.json` OR let `--focus-keywords` auto-prepend `★ ` to matching index terms.
   - **Exam Strategies page**: Add a short **`## 三、考纲 / 真题高频押题清单（★）`** block summarizing the most-tested question formats and linking each directly to the exact booklet chapters/topics.
3. **Never delete uncovered chapters**: Still include lower-frequency chapters compactly in the booklet unless the user explicitly asks to omit them or `--max-pages` forces trimming (always ask/surface before dropping substantive topics).
