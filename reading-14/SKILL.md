---
name: nanopub-extract
description: 在给定真实论文 PDF 与任务说明时，把论文关键结论拆成单条可独立判定的科研断言（主体-受控关系-客体 + 条件/范围），为每条绑定最小充分证据片段与原文位置（页码+段落+逐字引文），记录论文来源元数据，并输出可机器读取的 JSON 与 TriG 纳米出版物，诚实标注未报告/不确定/冲突。用于 Nanopublication 生成、断言拆解、证据绑定、来源追溯、结构化导出等科研阅读任务；不用于与给定论文无关的写作、整稿翻译、代码调试，也不做 nanopub 网络发布/签名/撤销。
---

# 纳米出版物抽取（nanopub-extract）

把一篇真实论文的关键结论，变成「拆得细、对得上、追得回、读得懂」的断言级纳米出版物。
核心原则：**一条断言只含一个主谓宾，且必须回到原文最小证据**；拿不到的标 `未报告`，
拿不准的标 `不确定`，自相矛盾的标 `冲突`（列双方出处）。

## 何时使用

- 触发：任务要求对给定论文产出 Nanopublication、断言拆解/三元组、证据绑定、来源追溯、
  结构化导出，或要求「回答并给出依据」且材料为 PDF/文本。
- 不触发：与给定论文无关的写作；整稿翻译/润色；纯代码调试；已出版 nanopub 的
  网络发布/签名/撤销（那是 knowledgepixels/nanopub-skill 的职责，本技能只做抽取与本地导出）。
  若任务只要一段通读摘要、明确不要断言/锚点，不必启用全流程。

## 输入 / 输出

- 输入：`/input/case.json`（case_id、output_contract、材料路径）、`/input/task.md`；
  或独立使用时的论文 PDF/文本路径。
- 工作目录：`/app/work`；最终产物：`/app/output`。
- 产物：`assertions.jsonl`（或 `assertions.json`）、`nanopubs.trig`、`manifest.json`、
  `validate_report.json`、`result.json`。
- 本技能文件以 `<SKILL>` 代指安装路径（评测环境为 `/skills/weekly-skill`）。

## 工作流（按顺序执行；预算与落盘纪律见 references/output-contract.md）

### 阶段 0 — 读任务与契约脚手架（1~2 次请求）

读 `/input/task.md` 记下输出语言、断言数量要求；跑

```bash
python3 <SKILL>/scripts/scaffold_contract.py /input/case.json /app/work
```

生成 `contract.json`（契约字段清单）与 `result_skeleton.json`（每个契约字段以 null
占位）。读 contract.json 记下 case_id 与契约字段；材料路径按 case.json 定位，找不到则
在 `/input` 列举。**以实际文件为准，不依据标签猜测内容。**
契约字段名与 field-schema §7 标准信封不同时，按 output-contract.md §7 兜底策略映射，
不得漏字段、不得自造字段名。

### 阶段 1 — 提取与证据包（工具调用 + 脚本，1~2 次请求）

先提取文字（**不调用 pdftotext，脚本只用标准库**）：

- 材料为 PDF → 用平台 `pdf-text-tool` 提取每页文字，保存为 `/app/work/raw.txt`
  （页间用 `\f` 分隔）；工具返回结构化块时，按页拼成文本、页间加 `\f`。
- 材料已是 .txt/.md → 直接作输入。

```bash
mkdir -p /app/work
python3 <SKILL>/scripts/build_manifest.py /app/work/raw.txt /app/work
```

- 失败/报错 → 按 references/pdf-handling.md 决策：扫描件走 ocr-tool、加密报 failed。
- 读 `manifest.json`：页数、章节索引、图表公式位置、`column_warning_pages`、页均字符数。
- 双栏警告页 → 阅读按列序核对，跨栏行不作段落首行（详见 pdf-handling.md）。

### 阶段 2 — 读证据包（≤8 次请求）

按块读 `/app/work/evidence*.md`。先记章节索引与页码，再记可成断言的关键句（结论、
因果、比较、增减、关联、属性）。需要更细原文时，从 `pages.txt` 切出目标页精读
（每精读 1~2 页/章为一次请求）。

### 阶段 3 — 抽取断言（≤30 次请求；每条立即落盘）

抽取前先用脚本做**确定性脚手架**（脚本输出直接喂给模型，不算模型请求预算）：

- 拆句提示：`python3 <SKILL>/scripts/split_claims.py <目标文本> --json` 标记复合句
  （并列/转折/因果/比较），`needs_split=true` 的句子必须拆，不得无理由忽略。
- 关系归一化：`python3 <SKILL>/scripts/normalize_relation.py <SKILL>/assets/relation_vocab.json --phrase "<原文谓词>"`
  得到受控 `relation` + `iri`，模型照填 `predicate.relation`，不自行造词。
- 证据定位：`python3 <SKILL>/scripts/evidence_locate.py /app/work/pages.txt --phrase "<候选引文>"`
  得到确切 page/paragraph，模型据此写锚点，不再凭印象猜页码。

然后按 `assets/assertion_record_template.json` 与 `references/field-schema.md` 抽取，逐条
追加到 `/app/work/assertions.jsonl`：

1. **拆得细**：一条 = 一个主体 + 一个受控关系 + 一个客体；限定写入 `condition`/`scope`；
   并列/转折/因果拆成多条（规则见 references/decomposition-rules.md §1）。
2. **对得上**：每条 `evidence.quote` 从 `pages.txt` **逐字**复制的最小连续片段，带
   `page/paragraph/section/figure/table`，标 `direct`/`inferred`。
3. **追得回**：`source` 填论文元数据（标题/作者/年份/DOI/arXiv/版本/标识符）；
   `assertion_id → evidence_id → source_id` 成链。
4. **关系归一化**：`predicate.relation` 取自 `assets/relation_vocab.json` 的 key；
   `predicate.text` 保留原文谓词短语。
5. **诚实状态**：`verified`/`inferred`/`uncertain`/`conflict`/`not_reported` 按
   field-schema.md §3 定义使用；`confidence.basis` 写明依据。

### 阶段 4 — 校验（脚本 + ≤8 次请求）

```bash
python3 <SKILL>/scripts/validate_assertions.py \
  /app/work/assertions.jsonl /app/work/pages.txt \
  --vocab <SKILL>/assets/relation_vocab.json \
  --report /app/work/validate_report.json
```

处置（按 references/decomposition-rules.md §5）：`not_found` 的 quote 降级或删除并改引文；
`page_mismatch` 改页码；`relation:illegal` 归一化；`dup_candidate` 按去重规则合并；
`direction_warning` 核对因果/比较/隶属方向。

### 阶段 5 — 导出 TriG（脚本）

```bash
python3 <SKILL>/scripts/export_trig.py \
  /app/work/assertions.jsonl /app/output/nanopubs.trig \
  --vocab <SKILL>/assets/relation_vocab.json
```

### 阶段 6 — 组装 result.json（≤6 次请求）

以 `/app/work/result_skeleton.json` 为底，把契约字段逐项回填（值来自阶段 3~5 的产物），
再补标准信封字段（status/status_detail/assertions/sources/artifacts/uncertainty/changes）。
写 `/app/output/result.json`：契约字段值拿不到写 null 并在 `uncertainty` 注明原因。
复制其余产物到 `/app/output`。

### 阶段 7 — 自检（1~2 次请求）

重跑阶段 4 校验（exit 0）；核对 result.json 字段齐全、断言数与 status 一致、
`uncertainty` 覆盖所有未报告/不确定项。完成标准：无 hard error，字段清单全勾。

## 诚实规则（任何阶段不得违反）

1. 不编造页码、段落、数字、引文；`quote` 必须从 `pages.txt` 逐字复制。
2. 材料没有的 → `not_reported`；拿不准的 → `uncertain`；矛盾的 → `conflict`（双方锚点）。
3. 推断的内容标 `inferred` 并在 `confidence.basis` 写明推理链。
4. 提取失败的部分不猜；错误原因写入 `status_detail` 与 `uncertainty`。
5. 标签与文件内容不符时，以文件内容为准并记录差异。
6. 不伪造已发布 nanopub 的 Trusty URI 或外部可解析链接（本技能只做本地导出）。

## 异常与降级（详细规则见 references/pdf-handling.md）

| 情况 | 处置 |
|---|---|
| 无文本层（扫描件） | OCR 路径；锚点降级页级；`extraction="ocr"` |
| 加密/损坏 PDF | `status=failed` + 原因，不绕过权限 |
| 双栏错序 | 列序核对；无法确认处标 `uncertain` |
| 超长文 | 证据预算内覆盖核心章节，其余列入 skipped 并说明 |
| 非中文论文 | 引文保留原文；`assertion` 语言跟随 task.md |
| 图/表缺失 | 记录「原文引用 X，材料未见」，不猜内容，相关断言降级 |
| 断言找不到支撑片段 | 降级 `uncertain`/`not_reported`，不写 `verified` |
| 断言与证据冲突 | `conflict`，列双方出处 |
| 预算将尽 | 停写新断言，按 output-contract.md §5 收尾 |

## 文档索引

- `references/field-schema.md` — 字段字典、锚点格式、状态词、去重规则
- `references/nanopub-model.md` — 四图模型、词表、TriG 映射
- `references/relation-vocabulary.md` — 受控关系词表用法与归一化
- `references/decomposition-rules.md` — 粒度/证据/去重/质量判定依据
- `references/pdf-handling.md` — 提取路径、双栏/OCR/加密/超长文/图表处理
- `references/output-contract.md` — 运行环境、result.json 组装、预算记账
- `references/example-run.md` — 最小调用示例（标注为示例）
- `assets/relation_vocab.json` — 受控关系词表（机器可读，脚本唯一事实来源）
- `assets/assertion_record_template.json` — 单条断言记录模板
- `assets/result_json_template.json` — result.json 信封模板
- `assets/nanopub_template.md` — TriG 纳米出版物模板（四图结构，供参考）
- `scripts/build_manifest.py` — 页文本规范化 + 章节/图表索引 + 证据包
- `scripts/scaffold_contract.py` — 读 case.json 契约 → contract.json + result_skeleton.json
- `scripts/split_claims.py` — 拆句脚手架（复合句标志提示）
- `scripts/normalize_relation.py` — 谓词短语 → 受控关系归一化
- `scripts/evidence_locate.py` — 证据片段确定性定位（page/paragraph）
- `scripts/validate_assertions.py` — 断言字段/锚点/关系/去重/方向校验
- `scripts/export_trig.py` — 断言 → TriG 纳米出版物导出
