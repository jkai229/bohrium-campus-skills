# 实体与关系字段字典（entity-relation-schema）

本文是 `SKILL.md` 的字段级权威说明；字段名与 `assets/node_template.json`、
`assets/edge_template.json`、`assets/graph_schema.json`、`scripts/validate_graph.py`
严格一致。改字段必须同步改这四处。

## 1. 节点（node）

一条节点是一份独立 JSON 对象，代表论文里**真实出现**的科研对象。

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `node_id` | 是 | `N001`… 顺序编号 | 唯一；建议 `{source_id}-{序号}` 如 `N001`（跨案例唯一更稳妥） |
| `type` | 是 | 见 §4 六类 | 取 `entity_type_vocab.json` 的 `types[].key` |
| `scope` | 是 | `concept`/`instance` | `concept`=通用方法/材料/指标类；`instance`=本论文的样品、模型实例、数据集、某次测量或发现。同名方法可链接到同一 concept，但**不因此把样品/观测当成同一对象** |
| `name` | 是 | 字符串 | 实体的首选原文指称，尽量用论文规范写法 |
| `aliases` | 是 | 字符串数组 | 论文里出现过的别名/缩写/大小写变体；无则 `[]`。**大小写敏感**：CO 与 Co 是不同实体 |
| `sources` | 是 | 数组（≥1） | 见 §2；支撑该实体真实存在 |
| `attributes` | 否 | 对象 | `sample_size`/`value`/`condition`/`definition`，值照抄原文，禁止推断 |
| `field_evidence` | 否 | 数组 | 见 §6；数值/单位/条件的逐字绑定 |
| `status` | 是 | `verified`/`inferred`/`uncertain` | 见 §5 |
| `note` | 否 | 字符串或 null | 补充说明 |

**抽得准判据**：`name`/`aliases` 必须来自原文（`sources[].quote` 逐字含该指称）；不把模型
凭常识补全的概念写成实体；综述转述他人工作时要标 `inferred` 并在 `note` 说明是转述。

## 2. 边（edge）与证据（evidence）

一条边代表**有证据支持**的关系，方向与适用条件与原文一致。

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `edge_id` | 是 | `R001`… | 唯一 |
| `from` / `to` | 是 | 已存在 `node_id` | 关系主语 / 宾语 |
| `relation` | 是 | 受控 key | 取 `relation_vocab.json` 的 `relations[].key` |
| `relation_text` | 是 | 字符串 | 原文谓词短语（照抄，供归一化） |
| `direction` | 是 | `forward`/`backward` | `forward`=from→to 与关系语义一致；否则 `backward` 并在 note 说明 |
| `epistemic_status` | 是 | `direct`/`reported`/`inferred`/`uncertain`/`negated` | 见 §5。区分作者自述直接结论、转述他人、需推理、原文含糊、否定陈述 |
| `conditions` | 否 | 对象或 null | 关系成立的条件（`{temperature_C:20, baseline:"EAM"}` 等）；数值条件须有 field_evidence 绑定 |
| `evidence` | 是 | 数组（≥1） | 见下 |
| `field_evidence` | 否 | 数组 | 见 §6；conditions 数值/单位逐字绑定 |
| `confidence` | 是 | `{level, basis}` | `level`∈`high/medium/low`；`basis` 写依据 |
| `note` | 否 | 字符串或 null | |

**证据对象**（节点 `sources[]` 与边 `evidence[]` 共用）：

| 字段 | 必填 | 说明 |
|---|---|---|
| `evidence_id` | 是 | `E001`… 唯一 |
| `source_id` | 是 | 来自 `corpus.json` 的独立论文标识（不是文件名，不是页码） |
| `paragraph_id` | 是 | 组织方 JATS 段落 ID（照抄 `corpus.json`，禁止自造页码） |
| `quote` | 是 | 从语料**逐字**复制的最小连续原文片段，足以独立支撑该节点/边 |
| `relation_to_node`/`relation_to_edge` | 是 | `direct`（原文直接陈述）/`inferred`（需跨句/跨段推理） |
| `note` | 否 | 补充说明或 null |

**连得对判据**：不把共现、综述转述、推测当 `direct` 证据；跨句推理标 `inferred` 并写推理依据；
比较/优于/因果方向不得颠倒（`direction` 与 `quality` 方向核对）。

## 3. 来源（sources）

`corpus.json` 的 `sources[]`（load_corpus.py 从 corpus-manifest 提取）是唯一事实来源。
`source_id`、`title`、`authors`、`doi`、`license`、`sha256` 均照抄，缺失写 null。
**根 DOI/title/authors 只属于第一篇（primary-material），不得套到第二篇（secondary-material）。**

## 4. 实体类型（node.type）

| key | 含义 | 判定要点 |
|---|---|---|
| `researcher` | 研究者/团队 | 人名、机构、课题组；区分作者自述与他人转述 |
| `material` | 材料/样本/对象 | 特定材料、化合物、样品、数据集、器件；不同论文同名材料可能是不同对象 |
| `method` | 方法/技术/工具 | 论文实际使用或提出的算法、流程、仪器、软件 |
| `task` | 任务/研究问题 | 题目/摘要/引言中明确「旨在/提出解决…」的对象 |
| `metric` | 指标/变量 | 有明确数值与单位的量；数值必须来自原文 |
| `conclusion` | 结论/发现 | 结果/讨论/结论部分的可独立判断陈述 |

## 5. 状态词（诚实规则）

**节点 `status`**：

- `verified`：原文直接明确陈述，证据为 `direct`。
- `inferred`：需跨句/跨段/跨篇推理；`relation_to_*` 至少一条 `inferred`，写推理依据。
- `uncertain`：原文未明确、措辞含糊、或数值被线性化无法确认。

**边 `epistemic_status`**（认知状态，替代单纯的正/负极性）：

- `direct`：作者自述的直接结论/发现。
- `reported`：作者转述他人/文献的结论（保留归属，不作为本研究的直接证据）。
- `inferred`：需跨句/跨段推理得出。
- `uncertain`：原文未明确、措辞含糊。
- `negated`：原文是否定陈述（如「未能观察到」「并不优于」），只支持其显式否定含义。
- 冲突（源内或跨篇自相矛盾）不写进边的状态，写入 `graph.conflicts` 并列双方出处。
- 未报告：材料没有该信息；不写节点/边，列入 `unreported` 数组并说明。

## 6. 数值与单位绑定（field_evidence）

节点 `attributes` 或边 `conditions` 里的每个数值/单位/数值条件，都应有一条 `field_evidence`：

| 字段 | 说明 |
|---|---|
| `field` | JSON 指针，如 `/attributes/value`、`/conditions/temperature_C` |
| `kind` | `number`（数值）/`unit`（单位）/`other` |
| `literal` | 原文里的精确字面（如 `620`、`MPa`、`300 K`），保留原打印精度 |
| `context` | 该字面附近的短上下文 |
| `evidence` | `{source_id, paragraph_id, quote}`，quote 必须逐字含该 literal |

校验规则：`quote` 必须逐字存在于语料；`literal` 必须是 `quote` 的子串；值与单位须来自同一
原文子句，不跨句、不跨篇借数值。缺失单位/条件保持 null，不向另一研究借用。

## 6. result.json 信封

见 `assets/result_json_template.json`。顶层 = 契约字段（运行时从 case.json 提取）∪ 标准信封
（`case_id`/`status`/`status_detail`/`graph`/`sources`/`artifacts`/`unreported`/
`uncertainty`/`changes`）。契约字段拿不到值写 null 并在 `uncertainty` 说明原因。
