# 字段字典（field-schema）

本文是 `SKILL.md` 的字段级权威说明；字段名与 `assets/assertion_record_template.json`、
`assets/result_json_template.json`、`scripts/validate_assertions.py` 严格一致。改字段必须同步改三处。

## 1. 断言记录（assertion record）

每条断言是一份独立 JSON 对象，逐字段如下。

| 字段 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `assertion_id` | 是 | `A001`… 顺序编号 | 唯一；跨案例、跨来源唯一（建议 `{source_id}-{序号}`，如 `S1-A001`） |
| `status` | 是 | `verified`/`inferred`/`uncertain`/`conflict`/`not_reported` | 见 §3 状态词 |
| `assertion` | 是 | 字符串 | 单一、可独立判断真假的自然语言断言；一条只含一个主谓宾 |
| `subject` | 是 | 对象 | `{text, type, iri}`；`text` 用原文指称，`type` 见 §4 |
| `predicate` | 是 | 对象 | `{text, relation, iri}`；`relation` 必须取自 relation_vocab.json 的 key，`iri` 为该 key 对应本体 IRI |
| `object` | 是 | 对象 | `{text, type, iri}` |
| `condition` | 否 | 字符串或 null | 让断言成立的前提/限定（若无则 null，不得省略字段） |
| `scope` | 否 | 字符串或 null | 量词、人群、时间窗、剂量/浓度/物种等范围限定 |
| `polarity` | 是 | `positive`/`negative` | 断言方向 |
| `evidence` | 是 | 数组（≥1 项） | 见 §2；空数组非法 |
| `source` | 是 | 对象 | 见 §2；断言-证据-来源三级链的末端 |
| `confidence` | 是 | `{level, basis}` | `level`∈`high`/`medium`/`low`；`basis` 写明依据 |
| `quality` | 是 | 对象 | `{over_broad, evidence_sufficient, subject_confused, relation_direction_ok}`，布尔 |
| `dup_of` | 否 | 字符串或 null | 若与另一断言重复，填主断言的 assertion_id |
| `nanopub_uri` | 否 | 字符串或 null | 导出 TriG 后回填的可引用 URI |

**粒度判据（拆得细）**：一条断言 = 一个主体 + 一个受控关系 + 一个客体。复合句按并列
（`and/or/且/以及`）、转折（`but/however/但/然而`）、因果（`because/therefore/因此/从而`）
拆成多条；量化、时间、人群、剂量等限定写入 `scope`/`condition`，不塞进 `assertion` 正文；
否定写成 `polarity:"negative"` + 原文措辞，不反向捏造正向三元组。

## 2. 证据（evidence）与来源（source）

**证据对象**：

| 字段 | 必填 | 说明 |
|---|---|---|
| `evidence_id` | 是 | `E001`… 唯一 |
| `quote` | 是 | 从 `pages.txt` **逐字**复制的最小连续片段；必须能独立支撑该断言 |
| `page` | 是 | 页码（1-based） |
| `paragraph` | 否 | 段序号（1-based，页内）或 null |
| `section` | 否 | 章节名或 null |
| `figure`/`table` | 否 | 图/表编号或 null |
| `relation_to_assertion` | 是 | `direct`（原文直接陈述）/`inferred`（需跨句推理） |
| `note` | 否 | 补充说明或 null |

**最小充分性判据（对得上）**：`quote` 应取「去掉它则断言无法判定、加上它即足」的最短
连续原文；不得整段复制。数字与单位照抄，不得改写。跨图表证据若文字层缺失，`page` 填
图表所在页，`note` 写「证据在图/表中，文字层未见」，状态降为 `uncertain`。

**来源对象**：`{source_id, type, title, authors[], year, doi, arxiv_id, version, venue, identifier}`
（追得回）。`identifier` 优先 DOI，其次 arXiv/PMID/URL，用于跨案例去重；无任何标识时填
「原文未提供」，不得编造。

## 3. 状态词（诚实规则）

- `verified`：原文直接、明确陈述，证据为 `direct`。
- `inferred`：需要跨句/跨段推理得出；`relation_to_assertion` 至少一条 `inferred`，并写推理依据。
- `uncertain`：原文未明确、措辞含糊、或证据跨图表且文字层缺失。
- `conflict`：材料内部自相矛盾；`evidence` 列双方出处，`assertion` 写明矛盾点。
- `not_reported`：材料没有该信息；不得写任何值到 `subject`/`object`，`evidence` 留空并在
  `confidence.basis` 写「未报告」。（此类条目一般不进 assertion 集，仅在题目要求覆盖性说明时使用）

## 4. 主体/客体类型（subject.type / object.type）

`concept`（概念）、`variable`（变量/指标）、`method`（方法/技术）、`entity`（实体/蛋白/药物/
基因等）、`material`（材料/样本）、`organism`（物种/人群）、`other`。类型只做归类，不冒充本体 ID。

## 5. 关系归一化与去重（relation & dedup）

`predicate.text` 保留原文谓词短语；`predicate.relation` 归一化到受控 key（见
`assets/relation_vocab.json`），使「导致/引起/induces/triggers」归并为 `causes`。

**去重规则**：主体+关系+客体三项语义等价（同义/缩写归并后）→ 视为同一条，保留证据更
强（direct 且位置更精确）的一条为主，其余 `dup_of` 指向主断言，并把它们的证据并入主
断言 `evidence`。抽象与正文出现同一结论时，以正文（更具体）为主，摘要作为次要证据。
`scripts/validate_assertions.py` 会报告疑似重复，最终去重由模型按此规则裁定。

## 6. 关系方向校验

`quality.relation_direction_ok`：主体、客体不可互换，因果方向（A→B 而非 B→A）、比较方向
（A 优于 B）、隶属方向（A 属于 B）必须与原文一致。方向颠倒置 `false`。

## 7. result.json 信封

见 `assets/result_json_template.json`。必含 `case_id`、`status`、`status_detail`、`assertions`
（或指向独立文件）、`sources`、`artifacts`、`uncertainty`、`changes`、`output_contract`。
`output_contract` 在运行时从 `/input/case.json` 读取全部字段后原样回填；拿不到值填 null
并在 `uncertainty` 说明原因。
