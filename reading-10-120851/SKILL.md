---
name: structured-paper-notes
description: 在给定真实论文 PDF 与任务说明时，按论文自身章节顺序产出字段化论文卡片、章节摘要与知识点清单，每条关键断言附可核验原文锚点（页码+段落+逐字引文），并诚实标注未报告/不确定/冲突。用于文献总结、结构化笔记、论文卡片、章节摘要、知识点提取等科研阅读任务；不用于与给定论文无关的写作、整稿翻译或代码调试任务。
---

# 结构化论文笔记 (structured-paper-notes)

把一篇真实论文变成「对得上、留得住、找得回、用得上」的结构化笔记。
核心原则: **断言必须回到原文** —— 每条关键结论都带页码、段落与逐字引文;
拿不到的证据标 `未报告`, 拿不准的标 `不确定`, 自相矛盾的标 `冲突` 并列双方出处。

## 何时使用

- 触发: 任务要求对给定论文产出文献总结、结构化笔记、论文卡片、章节摘要、
  知识点提取、参数/字段抽取且要求给出依据; 材料为 PDF 或文本。
- 不触发: 与给定论文无关的写作任务; 整篇投稿翻译/润色; 纯代码调试。
  若任务只要求一段通读摘要、明确不要锚点, 不必启用本技能全流程。

## 输入 / 输出

- 输入: `/input/case.json` (case_id、output_contract、材料路径)、`/input/task.md`。
- 工作目录: `/app/work`; 最终产物: `/app/output`。
- 产物: `paper_card.md`、`chapter_summaries.md`、`knowledge_points.md`、
  `evidence_index.jsonl`、`anchor_report.json`、`result.json`。
- 本技能文件以 `<SKILL>` 代指安装路径 (评测环境为 `/skills/weekly-skill`)。

## 工作流 (按顺序执行; 预算与落盘纪律见 references/output-contract.md)

### 阶段 0 — 读任务 (1 次请求)

读 `/input/case.json` 与 `/input/task.md`, 记下: case_id、output_contract
的全部字段、材料路径 (可能多份)、输出语言要求。定位实际材料文件:
按 case.json 字段找, 找不到则在 `/input` 目录列举。**以实际文件为准,
不依据标签猜测内容。**

### 阶段 1 — 提取与证据包 (脚本, 1~2 次请求)

```bash
mkdir -p /app/work
python3 <SKILL>/scripts/build_manifest.py <材料> /app/work
```

- 失败/报错 → 按 references/pdf-handling.md 决策: 扫描件已自动 OCR、
  加密/损坏报 failed (exit 2 并给原因)。
- 读 `manifest.json`: 页数、章节索引、图表公式位置、`column_warning_pages`、
  `extraction` (pdftotext-layout / ocr / txt)。
- 脚本已自动恢复阅读顺序: 双栏页按左列后右列组织, 章节索引即为逻辑顺序;
  仅当 `column_warning_pages` 非空且某章标题异常时再人工核对列序。

### 阶段 2 — 读证据包 (≤6 次请求)

按块读 `/app/work/evidence.part*.md` (或 evidence.md)。每次读一整块,
先记章节索引与页码, 再记数值行。需要更细的原文时, 从 pages.txt 切出目标页精读
(每精读 1~2 页/章为一次请求)。超长文策略见 pdf-handling.md 第 5 节。

### 阶段 3 — 撰写三件套 (≤25 次请求; 每写完一节立即落盘)

按 `assets/paper_card_template.md` 与 `references/field-schema.md` 撰写:

1. `paper_card.md` — 字段化论文卡片 (研究问题/数据/方法/主要发现/结论/局限/
   术语/章节地图), 每字段带锚点与逐字引文。
2. `chapter_summaries.md` — 按论文**自身章节顺序**逐章: 目的、内容要点、
   结果、承接关系; 禁止套用通用摘要模板顺序。
3. `knowledge_points.md` — 知识点条目 (概念/变量/方法/结论), 同义合并、
   缩写全称归并、矛盾互指 (规则见 field-schema.md 第 4 节)。
4. 每条断言同时追加一行到 `/app/work/evidence_index.jsonl`
   (格式见 field-schema.md 第 6 节; quote 必须逐字复制自 pages.txt)。

撰写纪律: 数值与单位照抄; 引文用原文语言; 状态词只按
field-schema.md 第 2 节的定义使用; 摘要内容不冒充章节结论。

### 阶段 4 — 锚点校验 (脚本 + ≤8 次请求)

```bash
python3 <SKILL>/scripts/validate_anchors.py \
  /app/work/evidence_index.jsonl /app/work/pages.txt \
  --report /app/work/anchor_report.json
```

按 references/verification-protocol.md 第 1 节处置结果:
not_found 的断言一律降级或删除; page_mismatch 改正页码; fuzzy 复核后定夺。

### 阶段 5 — 组装 result.json (≤6 次请求)

按 `assets/result_json_template.json` 与 references/output-contract.md 组装
`/app/output/result.json`: 包含 output_contract 的**全部字段** + case_id +
status + status_detail + sources + artifacts + uncertainty + changes。
复制其余产物到 `/app/output`。契约字段拿不到值写 null 并注明原因。

### 阶段 6 — 自检 (1~2 次请求)

逐条执行 references/verification-protocol.md 第 2 节清单; 修正后重跑校验。
完成标准: not_found=0 (或全部降级), 清单全勾。

## 诚实规则 (任何阶段不得违反)

1. 不编造页码、段落、数字、引文; 引文必须从 pages.txt 逐字复制。
2. 材料没有的 → `未报告`; 拿不准的 → `不确定`; 矛盾的 → `冲突` (双方锚点)。
3. 推断的内容标 `inferred` 并写明推理依据。
4. 提取失败的部分不猜; 错误原因写入 status_detail 与 uncertainty。
5. 标签与文件内容不符时, 以文件内容为准并记录差异。

## 异常与降级 (详细规则见 references/pdf-handling.md)

| 情况 | 处置 |
|---|---|
| 无文本层 (扫描件) | 自动 OCR (ocr-tool/tesseract); 锚点降级页级; extraction="ocr"; 只认编号/关键词标题 |
| 加密/损坏 PDF | status=failed + 原因, 不绕过权限 |
| 双栏错序 | 脚本已按左列后右列恢复顺序; 仍存疑处标 uncertain |
| 超长文 | 证据预算内覆盖核心章节, 其余列入 skipped 并说明 |
| 非中文论文 | 引文保留原文; 笔记语言跟随 task.md |
| 图/表缺失 | 记录 "原文引用 X, 材料未见", 不猜内容 |
| 预算将尽 | 停写新内容, 按 verification-protocol.md 第 4 节收尾 |

## 文档索引

- `references/field-schema.md` — 字段字典、锚点格式、状态词、知识点规则
- `references/pdf-handling.md` — 提取路径、双栏/OCR/加密/超长文/非中文处理
- `references/verification-protocol.md` — 锚点校验、自检清单、矛盾处理、收尾标准
- `references/output-contract.md` — 运行环境、result.json 组装、预算记账、契约映射
- `references/example-run.md` — 最小调用示例 (标注为示例)
- `assets/paper_card_template.md` — 论文卡片模板
- `assets/result_json_template.json` — result.json 信封模板
- `scripts/build_manifest.py` — 页文本规范化 + 章节/图表索引 + 证据包
- `scripts/validate_anchors.py` — 锚点引文校验
