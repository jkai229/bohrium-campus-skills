# 字段字典与锚点规范 (field-schema)

## 1. 锚点 (anchor) 格式

锚点是"能回到原文具体位置"的最小定位串, 由页码 + 段落号组成:

- 页码 `p<N>`: PDF 物理页码, 1 起, 与 pages.txt 中页序一致。
- 段落号 `b<N>`: 该页内段落序号, 0 起, 与 evidence.md 中 `p{N}-b{N}` 一致。
- 完整锚点写作 `p3-b14`; 行级定位可加 `l<N>`: `p3-b14-l2`。

每条关键断言必须携带:

| 字段 | 要求 |
|---|---|
| quote | 原文逐字引文, 10~200 字符, 从 pages.txt 复制, 不得转述 |
| anchor | `p{N}-b{N}` 定位 |
| status | reported / inferred / unreported / uncertain / conflicting |

**禁止**: 笼统出处 (如 "见正文"、"Results 部分"); 编造页码; 用摘要语冒充正文结果。

## 2. 状态词 (status vocabulary)

| 状态 | 含义 | 使用条件 |
|---|---|---|
| reported | 原文明说 | 断言 + 引文 + 锚点齐全 |
| inferred | 由原文合理推出 | 必须写明推理依据 (哪句原文 + 怎么推出) |
| unreported | 材料未报告 | 字段缺失, 写 "未报告" 而非猜测 |
| uncertain | 无法判断 | 材料矛盾、提取不清、跨栏错序无法确认 |
| conflicting | 材料自相矛盾 | 列出冲突双方的锚点与引文 |

## 3. 论文卡片字段 (paper_card.md)

见 `assets/paper_card_template.md`。字段顺序固定, 便于多篇论文并排比较; 章节地图按论文自身章节顺序, 禁止套用"背景-方法-结果-结论"通用顺序。

## 4. 知识点条目 (knowledge_points.md)

每条:

```
[kpN] 标签 (类别)
  定义/内容: … (reported/inferred)
  锚点: pN-bN | 引文: "…"
  同义/相关: [kpM] (同义合并说明)
  冲突: [kpK] (矛盾说明)
```

类别: 概念 concept / 变量 variable / 方法 method / 结论 conclusion。

去重与合并规则:

1. 同一术语的缩写与全称合并为一条, 缩写作别名: `LAMMPS (Large-scale Atomic/Molecular Massively Parallel Simulator)`。
2. 同义表述 (如 "cutoff radius" 与 "截断半径") 合并, 保留原文术语并注明对应关系。
3. 数值类条目必须带单位; 原文缺单位 → 标注 `missing_unit`。
4. 两条条目若断言相反 → 都保留, 各自标 conflicting 并互指。

## 5. 章节摘要字段 (chapter_summaries.md)

每章 (按论文原章节, 含页码范围):

- 目的: 该章要解决什么 (1 句)。
- 内容要点: 方法/数据/论证要点 (逐条, 带锚点)。
- 结果: 该章结论 (带锚点与数值)。
- 承接: 与上一章的关系 (如 "第 2 章模型在第 3 章用于…")。
- 若论文无独立限制节: 写明 "原文未设独立限制节", 限制条目从全文收集并标出处。

## 6. evidence_index.jsonl 行格式

```json
{"claim_id": "c01", "kind": "finding|method|data|def|limitation|note",
 "text": "断言内容", "quote": "原文逐字", "page": 3, "para": 14,
 "section": "Results", "status": "reported"}
```

quote 必须逐字来自 pages.txt (供 validate_anchors.py 校验); 一次提取不全时允许 quote 与 pages.txt 有空格/换行差异 (校验脚本忽略空白)。
