# 论文卡片模板 (paper card template)

> 填写规则见 SKILL.md 与 references/field-schema.md。
> 占位符 {{…}} 必须全部替换; 拿不到的信息填对应状态词, 不得编造。

## 元信息 meta

| 字段 | 值 |
|---|---|
| title | {{论文标题}} |
| authors | {{作者, 按原文}} |
| venue_year | {{期刊/会议与年份; 未报告 → 未报告}} |
| doi | {{DOI 或 arXiv 编号; 未报告 → 未报告}} |
| language | {{原文语言}} |
| case_id | {{/input/case.json 中的 case_id}} |
| task | {{task.md 要求的一句话概括}} |

## 研究问题 research_question

{{研究问题/目标, 原文明说 → reported, 并附锚点; 推断 → inferred 并说明依据}}
- 锚点: p{{N}}-b{{N}} | 引文: "{{原文逐字}}"

## 声明贡献 contributions

- {{论文自述的贡献, 逐条; 无 → 未报告}}
  - 锚点: p{{N}}-b{{N}} | 引文: "{{原文逐字}}"

## 数据 data

| 名称 | 规模/数值 | 来源/构造方式 | 锚点 | 状态 |
|---|---|---|---|---|
| {{数据集/体系名}} | {{数量+单位, 照抄}} | {{来源}} | p{{N}}-b{{N}} | reported |

## 方法 methods

| 要素 | 内容 | 条件/参数 (数值+单位照抄) | 锚点 | 状态 |
|---|---|---|---|---|
| {{模型/方法}} | {{描述}} | {{参数}} | p{{N}}-b{{N}} | reported |

## 主要发现 key_findings

| # | 发现 | 数值+单位 | 锚点 | 引文 | 状态 |
|---|---|---|---|---|---|
| f1 | {{断言}} | {{数值}} | p{{N}}-b{{N}} | "{{原文}}" | reported |

## 结论 conclusions

- {{论文自述结论, 逐条; 附锚点与引文}}

## 局限 limitations

**作者自述 (reported)**
- {{…, 附锚点}}

**本文观察到 (observed/inferred — 必须说明推理依据)**
- {{…, 附锚点}}

## 术语与缩写 definitions

| 术语/缩写 | 定义 (原文) | 锚点 |
|---|---|---|
| {{X}} | "{{原文定义}}" | p{{N}}-b{{N}} |

## 章节地图 chapter_map

| 章节 | 页码范围 | 目的 | 主要结果 | 与上一章承接 |
|---|---|---|---|---|
| [{{id}}] {{标题}} | p{{a}}-p{{b}} | {{1 句}} | {{要点}} | {{承接关系}} |

## 知识点 knowledge_points (摘要, 完整条目见 knowledge_points.md)

- [kp1] {{标签}} ({{类别: 概念|变量|方法|结论}}) — 锚点 p{{N}}-b{{N}}

## 未报告与不确定 unreported_and_uncertain

- {{清单: 材料未报告的字段; 无法判断的条目; 均注明原因}}

## 校验 verification

- 锚点总数: {{n}}; verified: {{v}}; fuzzy: {{f}}; page_mismatch: {{m}}; not_found: {{u}}
- 校验报告: anchor_report.json
