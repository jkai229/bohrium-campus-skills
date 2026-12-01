---
name: literature-graph
description: 在给定两篇独立真实论文文本（corpus-manifest.json + material.json + primary/secondary-material.json，JATS 段落 ID）时，抽取科研实体（研究者/材料/方法/任务/指标/结论）与受控关系，为每个节点/边绑定证据（source_id+paragraph_id+原文短引），跨篇对齐别名/缩写/同名冲突，执行可校验的图谱查询并导出可读图谱，诚实标注未报告/不确定/冲突。用于文献知识图谱构建、实体关系抽取、证据绑定、别名归一、图谱查询、增量更新等科研阅读任务；不用于与给定论文无关的写作、整稿翻译或代码调试。
---

# 文献知识图谱构建（literature-graph）

把两篇真实论文变成「抽得准、连得对、对得齐、查得到、回得去」的带证据知识图谱。
核心原则：**每个节点/边都必须回到原文最小证据**；拿不到的标 `未报告`，拿不准的标
`不确定`，自相矛盾的标 `冲突`（列双方出处），跨篇同名/别名**默认独立、有依据才合并**。

## 何时使用

- 触发：任务要求对给定论文产出知识图谱、实体关系三元组、证据绑定、别名归一、图谱查询、
  增量更新，或要求「回答问题并给出依据」且材料为两篇论文 JSON 文本。
- 不触发：与给定论文无关的写作；整稿翻译/润色；纯代码调试。
  若任务只要一段通读摘要、明确不要图谱/锚点，不必启用全流程。

## 输入 / 输出

- 输入：`/input/case.json`（case_id、output_contract、材料路径）、`/input/task.md`；
  材料为 `corpus-manifest.json`、`material.json`、`primary-material.json`、
  `secondary-material.json`（可能含 `secondary-publisher.xml`）。
- 工作目录：`/app/work`；最终产物：`/app/output`。
- 产物：`graph.json`、`query_results.json`、`graph.svg`、`graph_summary.md`、
  `validate_report.json`、`result.json`。
- 本技能文件以 `<SKILL>` 代指安装路径（评测环境为 `/skills/weekly-skill`）。

## 关键事实（题面「输入修订」，任何阶段不得违反）

1. **两篇独立论文**：`primary-material.json` 是第一篇，`secondary-material.json` 是第二篇。
   根 DOI/title/authors 只属于第一篇，不得套到第二篇。
2. **位置是 JATS 段落 ID，不是 PDF 页码**：`paragraph_id` 照抄 `corpus.json` 里的段落 ID，
   禁止自造页码，禁止把自建页面 1 称「原 PDF 页」。
3. **数值与公式**：正文行内公式/上下标已被线性化；不推断被线性化符号之外的数值；
   图像像素、补充附件、底层实验数据不提供，不推断其中数值。
4. **跨篇不等于同物**：相同通用方法/材料术语不代表两篇使用了相同物理样品、模型实例、
   数据集或实验条件；不把不同论文的条件、样本、数值结果合成一个结论。

## 工作流（按顺序执行；预算与落盘纪律见 references/output-contract.md）

### 阶段 0 — 读任务与环境契约（1~2 次请求）

先读 `/input/task.md` 与 `environment/resources.yaml`（若提供）及 `execution-contract`、
`scientific-tools-provenance`，记下：输出语言、节点/边数量要求、查询数量要求、**实际
`python3` 解释器路径（以 resources.yaml 声明的 `scientific-python` 为准）与可用工具**。
本文所有 `python3` 均指该解释器，不假设系统 python3 的版本或路径。跑

```bash
python3 <SKILL>/scripts/scaffold_contract.py /input/case.json /app/work
python3 <SKILL>/scripts/platform_runtime.py check --resources /input/environment/resources.yaml --output /app/work/runtime-check.json
```

`platform_runtime.py check` 只记录 resources.yaml 的路径与 SHA256、当前解释器版本与
常用工具是否在 PATH（**不解析 YAML、不把计划当已装环境**）。resources.yaml 不存在时如实
记录缺失，不伪造。

生成 `contract.json`（契约字段清单）与 `result_skeleton.json`。读 contract.json 记下
case_id 与契约字段。**以实际文件为准，不依据标签猜测内容。** 契约字段名与本技能 schema
不同时按 output-contract.md §5 兜底映射，不遗漏、不自造字段名。

### 阶段 1 — 载入语料（脚本，1 次请求）

```bash
python3 <SKILL>/scripts/load_corpus.py /input /app/work
```

- 生成 `corpus.json`（sources + paragraphs，每段含 source_id/paragraph_id/text/section）
  与 `corpus.txt`（扁平文本，供人工核对/grep）。
- 读 `corpus.json` 的 `sources` 记下两篇论文的 source_id、标题、作者、DOI、许可证；
  读 `warnings` 看是否有结构未识别。
- 退出码 2 或段落为空 → 检查 `/input` 下的实际文件名，按 load_corpus.py 的探测规则核对；
  仍失败按 §异常 处理。

### 阶段 2 — 读语料段落（≤16 次请求）

按 source 分段读 `/app/work/corpus.txt`（或 corpus.json 的 paragraphs），先记章节结构与
两篇论文的主题，再记可成实体/关系的关键句（结论、因果、比较、使用、增减、关联、属性）。
注意区分**作者自述**与**他人转述/综述引用**。

### 阶段 3 — 抽取节点与边（≤24 次请求；每条立即落盘）

抽取前用**确定性脚手架**（脚本输出直接喂给模型，不算模型请求预算）：

- **候选抽取**：`python3 <SKILL>/scripts/extract_candidates.py /app/work/corpus.json /app/work/candidates.json`
  机器预抽研究者（作者表）/指标（数字+单位）/材料（化学式）/方法/任务/结论与句内关系候选，
  每条带 source_id+paragraph_id+原文短引。模型**逐条确认/补漏/分类/判方向**，而不是从零
  生成；候选不是最终节点，凡候选与原文不符一律丢弃。
- 关系归一化：`python3 <SKILL>/scripts/normalize_relation.py <SKILL>/assets/relation_vocab.json --phrase "<原文谓词>"`
  得到受控 `relation`，模型照填 `edge.relation`，不自行造词。
- 证据定位：`python3 <SKILL>/scripts/evidence_locate.py /app/work/corpus.json --phrase "<候选引文>"`
  得到确切 source_id/paragraph_id，模型据此写锚点，不凭印象猜段落。

按 `assets/node_template.json` 与 `assets/edge_template.json` 抽取，追加到
`/app/work/graph.json`（先建 `{"graph":{"nodes":[],"edges":[],"alignments":[],"conflicts":[],"queries":[]},"sources":[...],"unreported":[]}`）：

1. **抽得准**：实体必须真实出现在论文（`name`/`aliases` 逐字来自原文）；六类 type 见
   entity-relation-schema.md §4；每个节点标 `scope`（`concept` 通用类 / `instance` 本论文
   样品、模型实例、数据集、某次测量或发现）；同名方法可归同一 concept，但不因此把样品/观测
   当成同一对象；不把常识补全的概念写成实体。名称**大小写敏感**（CO≠Co）。
2. **连得对**：只建有证据的关系；`relation` 取受控词表 key；`direction` 与 `epistemic_status`
   （direct/reported/inferred/uncertain/negated）与原文一致；`conditions` 记录适用条件，
   数值条件加 `field_evidence` 逐字绑定；共现、综述转述、推测标 reported/inferred 不标 direct。
3. **证据绑定**：每条节点 `sources[]`、每条边 `evidence[]` 至少 1 条，`quote` 从 corpus
   逐字复制，`source_id`+`paragraph_id` 照抄，`relation_to_*` 标 direct/inferred。
4. **诚实状态**：节点 `status` 与边 `epistemic_status` 按 entity-relation-schema.md §5；
   未报告写入 `unreported`，不硬造节点。

### 阶段 4 — 跨篇对齐与冲突（≤6 次请求）

先跑**对齐脚手架**（脚本输出直接喂给模型，不算模型请求预算）：

```bash
python3 <SKILL>/scripts/align_entities.py abbr /app/work/corpus.json --json
python3 <SKILL>/scripts/align_entities.py candidates /app/work/graph.json /app/work/corpus.json --json
```

`abbr` 从语料确定性抽出「全称 (缩写)」/「缩写 (全称)」候选对（含证据位置）；`candidates`
枚举节点间的对齐候选并给出建议（exact_name/alias_overlap/abbreviation→merged 候选；
case_variant/scope_mismatch→unresolved/distinct 候选）。模型据此裁决，不凭印象猜：

- 全称↔缩写、大小写/连字符差异且有原文依据 → 合并（`decision=merged`，aliases 收编、证据合并）。
- 同名不同对象、缩写不同义、证据不足 → 独立（`decision=distinct`，写原因）。
- 仅大小写不同且无额外证据（CO/Co）→ `decision=unresolved`，不得自动合并。
- 源内/跨篇矛盾 → 写入 `graph.conflicts`（列双方出处）。
- 每条对齐写 `basis` + `evidence`；不强迫每个别名合并，不合并跨篇数值/条件/样本。

### 阶段 5 — 校验（脚本 + ≤6 次请求）

```bash
python3 <SKILL>/scripts/validate_graph.py /app/work/graph.json /app/work/corpus.json \
  --vocab-dir <SKILL>/assets --report /app/work/validate_report.json
```

处置（见 validate_report.json 的 issues）：`quote_not_found`/`anchor_mismatch` 改引文或锚点；
`illegal_relation` 归一化；`dangling_from/to` 补节点或删边；`dup_candidate` 按去重规则合并；
`cross_paper_alignment_missing` 补对齐记录。直到无 error（warning 逐条说明或处理）。

### 阶段 6 — 查询与导出（≤4 次请求）

写 `/app/work/queries.json`（至少 3 条真实查询，类型与写法见 references/query-guide.md），跑

```bash
python3 <SKILL>/scripts/query_graph.py /app/work/graph.json /app/work/queries.json /app/work
python3 <SKILL>/scripts/export_graph.py /app/work/graph.json /app/output
```

查询无结果如实保留 `no_result`，不编造子图；answer 引用的 node_id/edge_id 必须真实存在。

### 阶段 7 — 组装 result.json（≤4 次请求）

以 `/app/work/result_skeleton.json` 为底，把契约字段逐项回填（值来自阶段 3~6 产物），再补
标准信封（status/status_detail/graph/sources/artifacts/unreported/uncertainty/changes）。
写 `/app/output/result.json`：契约字段拿不到值写 null 并在 `uncertainty` 注明。复制
graph.json、query_results.json、graph.svg、graph_summary.md、validate_report.json 到
`/app/output`。

### 阶段 8 — 自检（1~2 次请求）

重跑阶段 5 校验（exit 0）；核对 result.json 字段齐全、节点/边数量与 status 一致、
`uncertainty` 覆盖所有未报告/不确定项、查询 ≥3 条且状态 ok。完成标准：无 hard error，
字段清单全勾。

## 诚实规则（任何阶段不得违反）

1. 不编造 source_id、paragraph_id、数字、引文；`quote` 必须从 corpus 逐字复制。
2. 材料没有的 → `unreported`；拿不准的 → `uncertain`；矛盾的 → `conflict`（双方锚点）。
3. 推断的内容标 `inferred` 并在 `confidence.basis` 写明推理链。
4. 提取失败的部分不猜；错误原因写入 `status_detail` 与 `uncertainty`。
5. 标签与文件内容不符时，以文件内容为准并记录差异。
6. paragraph_id 是 JATS 段落 ID，不冒充 PDF 页码；本包无页码。
7. 根 DOI/title/authors 只属于第一篇，不套到第二篇。

## 异常与降级

| 情况 | 处置 |
|---|---|
| corpus 文件缺失/无法解析 | `status=failed` + 原因；列举 `/input` 实际文件，不绕过 |
| 段落提取为空 | 核对实际 JSON 结构（id/text 键名），必要时人工指定；仍失败报 failed |
| 材料缺来源元数据 | `sources` 占位并在 `uncertainty` 说明，不编造 DOI/标题 |
| 线性化公式无法确认数值 | 标 `uncertain`，不推断数值 |
| 跨篇同名无法判断是否同物 | `decision=distinct`，note 写「证据不足，未合并」 |
| 查询无结果 | 保留 `no_result`，不编造子图 |
| 预算将尽 | 停止新增节点/边，按 output-contract.md §4 收尾并标注覆盖范围 |

## 文档索引

- `references/entity-relation-schema.md` — 节点/边/证据/来源/状态字段字典
- `references/alignment-rules.md` — 别名/缩写/同名/跨篇对齐与合并规则
- `references/query-guide.md` — 查询类型、规格与执行校验
- `references/output-contract.md` — 运行环境、result.json 组装、预算记账
- `references/example-run.md` — 最小调用示例（标注为示例）
- `assets/relation_vocab.json` — 受控关系词表（脚本唯一事实来源）
- `assets/entity_type_vocab.json` — 六类实体类型词表
- `assets/node_template.json` / `assets/edge_template.json` — 节点/边记录模板
- `assets/graph_schema.json` — 图谱整体结构（含对齐/冲突/查询）
- `assets/result_json_template.json` — result.json 信封模板
- `scripts/load_corpus.py` — 读取两篇论文 → 段落索引（source_id/paragraph_id/text）
- `scripts/extract_candidates.py` — 预抽研究者/指标/材料/方法/任务/结论与关系候选（带证据）
- `scripts/scaffold_contract.py` — 读 case.json 契约 → contract.json + result_skeleton.json
- `scripts/platform_runtime.py` — 记录解释器/版本/resources.yaml 哈希与工具事实（不解析 YAML）
- `scripts/normalize_relation.py` — 谓词短语 → 受控关系归一化
- `scripts/evidence_locate.py` — 证据片段确定性定位（source_id/paragraph_id）
- `scripts/validate_graph.py` — 节点/边/锚点/关系/方向/去重/对齐校验
- `scripts/align_entities.py` — 缩写-全称抽取 + 对齐候选枚举（确定性脚手架）
- `scripts/query_graph.py` — 图谱查询确定性执行与校验
- `scripts/export_graph.py` — 导出规范化 JSON、SVG 与摘要
