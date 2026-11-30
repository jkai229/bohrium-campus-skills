---
name: literature-translation
description: 在给定真实论文 PDF 与任务说明时，把论文翻译成段落级对齐、术语一致、公式与编号可核验的双语对照结果。先用 pdftotext 与纯标准库脚本建脚手架（段落切分与页/栏证据、公式/数字单位/文献编号占位符保护、术语候选表、分批翻译提示词），锁定术语译名后由 Agent 逐批翻译并逐批落盘，机器校验占位符完整性与术语一致性后严格回填，最后按 output_contract 全字段组装 result.json；译不准处明确标注，不猜测。用于文献翻译、双语对照、段落级对齐翻译、术语表驱动翻译、译文核验等科研阅读任务；不用于与给定材料无关的写作、整稿润色或代码调试任务。
---

# 文献翻译 (literature-translation)

把一篇真实论文翻译成「术语稳、段落全、关系准、可核验」的双语对照结果。
四条核心机制:

1. **公式与编号先隔离后回填** — 公式/化学式/符号/数字单位/文献编号先替换成 `{vN}` 占位符,
   模型只能翻译占位符周围文字; 译后机器核验占位符完整性, 严格回填, 公式与编号无法被改坏。
   (化学式 CO2/H2O/Fe2O3 按原文保留, 不译写成"二氧化碳", 下标不丢。)
2. **术语表锁定并机器回验** — 术语译名锁定后写入**每一个**翻译批次的提示词,
   译后由脚本核验锁定译名是否出现、禁用译名是否混入; 不是写在说明里就算了。
3. **段落级一一对应** — 每段译文带段号、页码与栏位, 与原文一一映射; 漏段、重段、
   错位由脚本查出, 每段译文可指回原文位置。
4. **契约优先组装** — result.json 覆盖 output_contract 的**全部字段** (逐字照抄字段名),
   状态、未翻译部分与不确定处诚实标注。

## 何时使用

- 触发: 任务要求把给定论文/材料翻译成另一语言, 或要求双语对照、段落级对齐翻译、
  术语表驱动翻译、译文核验、回译检查; 材料为 PDF 或文本。
- 不触发: 与给定材料无关的写作; 整稿投稿润色 (非翻译); 纯代码调试。
  若任务只要求一段大意转述、明确不要逐段对照, 不必启用本技能全流程。

## 输入 / 输出

- 输入: `/input/case.json` (case_id、output_contract、材料路径)、`/input/task.md` (范围、语言方向、特殊要求)。
- 工作目录: `/app/work` (中间产物); 最终产物: `/app/output`。
- 产物: `result.json` (必交)、`bilingual.json`、`bilingual.md`、`glossary.json`、`verification.json`。
- 本技能文件以 `<SKILL>` 代指安装路径 (评测环境为 `/skills/weekly-skill`)。

## 工作流 (按顺序执行; 预算与落盘纪律见 references/runtime-contract.md)

### 阶段 0 — 读题 (1 次请求)

读 `/input/case.json` 与 `/input/task.md`, 逐字记下:

- `case_id` 与 `output_contract` 的**全部字段名** (组装 result.json 时必须照抄);
  case.json 未给出契约字段时, 按 task.md 的输出要求自定最少字段 (如 translation /
  bilingual_document / glossary), 并在 result.json 的 uncertainty 注明;
- 材料路径 (可能多份); 按 case.json 字段找实际文件, 找不到则在 `/input` 目录列举。
  **以实际文件内容为准, 不依据标签猜测内容**;
- 语言方向 (英→中 / 中→英 / 其他) 与翻译范围 (全文 / 指定章节 / 摘要 / 图注表头等)。

### 阶段 1 — 建脚手架 (脚本, ≤2 次请求)

```bash
mkdir -p /app/work
python3 <SKILL>/scripts/build_scaffold.py <材料> /app/work --lang-in en --lang-out zh
```

读 `/app/work/summary.md` (1 次请求): 页数、段数、批次计划、受保护跨度数、
术语候选数、双栏警告。任务限定范围时重跑并加 `--only "章节名正则"` 与
`--max-batches N` (见 pdf-handling.md 第 4 节)。扫描件 (无文本层) 用 `--ocr`
(pdftoppm + tesseract, 平台 pdf-render-tool + ocr-tool)。脚本失败 → 按
pdf-handling.md 处置 (加密 failed), 不猜测内容。

### 阶段 2 — 锁定术语表 (1~2 次请求)

读 `/app/work/glossary_candidates.json`, 确定译名并写 `/app/work/glossary.json`
(格式见 `assets/glossary_template.json`):

- 每个候选词给一个译名 (学科惯例优先); 拿不准的领域术语留空并标 `needs_review`, **不要乱译**;
- 同一术语只允许一个译名; 已知的常见错译写入 `forbidden_variants`;
- 关键/易混术语补 `note` (译法依据) 与可选 `context` (原文语境句): 会写进该术语出现的
  批次提示词, 并汇总进 result.json 的 `translation_notes` (可核验性评分点);
- 任务自带术语表/术语要求时, 合并进 glossary.json 并置 `status: "locked"`。

然后重新规划批次 (把锁定术语嵌入每个批次提示词, **只含本批出现的术语**, 全表在
glossary.json; 保证"写在提示里且可执行"):

```bash
python3 <SKILL>/scripts/build_scaffold.py <材料> /app/work --lang-in en --lang-out zh \
  --glossary /app/work/glossary.json [--only "..." ] [--max-batches N]
```

### 阶段 3 — 逐批翻译 (主预算, ≤38 次请求)

- 读 `prompts/part_NN.md` (含本批受保护原文 + 本批出现的锁定术语 + 翻译规则; 每段带
  页码/栏位/**章节归属**, 长段切开处标「接上段」, 保持章节语境一致);
- 在**下一次回复**中输出本批译文, 保存到 `/app/work/translations/batch_NN.json`:
  格式 `{"<seg_id>": "<译文>", ...}`; 只含本批段, 段号与原文一一对应;
- 保存本批的同一轮, 顺手读取 `part_NN+1.md` (下一轮直接翻译, 每批省一次往返);
- 批次超过 38 个时 summary.md 会警告 (加 `--max-batches 38` 或加大 `--batch-chars`);
  参考文献列表默认照抄不译 (已在 skipped), 预算优先给正文/图表/公式编号;
- 译文规则 (batch 提示词里也印有): `{vN}` 原样保留、不增不减; 术语一律用锁定译名;
  否定、限定 (only/except/unless/不超过等)、因果与让步关系不得丢失或反转;
  数字与原文一致; 译不准处标 `〔待核:原因〕`, 不要猜测掩盖;
- 每批落盘即该批段状态置 translated/uncertain (写进 batch 文件的 `_status` 字段);
- **预算将尽** (剩余请求 < 8 或剩余时间 < 120 秒): 停止翻译新批,
  按 runtime-contract.md 第 5 节收尾, 未译段列入 skipped。

### 阶段 4 — 合并、回填、核验 (≤10 次请求)

```bash
python3 <SKILL>/scripts/merge_batches.py /app/work
python3 <SKILL>/scripts/protect_formulas.py restore /app/work/bilingual.json /app/work/bilingual_restored.json --strict
python3 <SKILL>/scripts/verify_translation.py /app/work/bilingual_restored.json /app/output/verification.json --glossary /app/work/glossary.json
```

- `restore --strict` 在存在占位符缺失/重复/自造时**拒绝回填** (exit≠0): 公式宁可留在
  占位符状态也不能丢; 对应段在 `/app/work/bilingual.json` 里仍带 `_protected_source`,
  直接照其重译该段 (把新译文写回 `translations/fix_NN.json` 再重跑合并), 不得绕过严格回填;
- 核验 `failed` 项 (漏段、占位符缺失/自造、禁用译名、文献编号丢失、数字缺失、
  译文与原文完全相同) **必须修复**;
- `needs_review` 项 (near_copy 疑似未完整翻译、wrong_language 疑似译错语言、
  repeated_target 连续重复、数字单位缺失、术语出现次数不齐、否定/限定标记缺失、
  〔待核〕标记) 复核后**如实保留**进 result.json 的 uncertainty, 不硬改成通过。

### 阶段 5 — 产出与组装 (≤8 次请求)

```bash
python3 <SKILL>/scripts/make_bilingual_md.py /app/work/bilingual_restored.json \
  /app/output/bilingual.md --glossary /app/work/glossary.json
python3 <SKILL>/scripts/make_result.py --case /input/case.json \
  --contract-values /app/work/contract_values.json \
  --bilingual /app/work/bilingual_restored.json \
  --glossary /app/work/glossary.json \
  --verification /app/output/verification.json \
  --status success|partial|failed --status-detail "..." \
  --out /app/output/result.json
```

- 先按 output_contract 逐字段填 `/app/work/contract_values.json` (字段名照抄契约;
  值填译文/双语文档/术语表/核验结果等; 拿不到的写 null 并注明原因)。
  `make_result.py` 会对未填的常见字段名 (translation/bilingual_document/glossary/
  verification_report/paragraphs 等) 自动填充并记入 changes;
- `make_result.py` 自动计算 `quality_metrics` (段落完整率/占位符保持率/术语一致率/
  机器核验 failed·needs_review 计数) 并汇总 glossary 的 `note/context` 为
  `translation_notes`, 写进 result.json 的 `translation_summary` (供评审直接看增益);
- 复制 `bilingual.json`、`glossary.json`、`verification.json` 等到 `/app/output`;
- 状态词: `success` = 要求范围内全部翻译且核验通过; `partial` = 部分完成 (skipped 列出);
  `failed` = 材料不可用或无法继续 (写明原因)。

### 阶段 6 — 自检 (1~2 次请求)

按 runtime-contract.md 第 7 节清单逐条核对: 契约字段齐全、双语段一一对应、
不确定项如实标注、skipped 有说明。

## 诚实规则 (任何阶段不得违反)

1. 不编造页码、段落、译文、数字; 原文没有的内容不写。
2. 拿不准的译法标 `〔待核:原因〕` 并计入 uncertainty, 不硬译。
3. 提取失败的部分不猜; 错误原因写入 status_detail 与 uncertainty。
4. 标签与文件内容不符时, 以实际文件内容为准并记录差异。
5. 术语表必须实际执行: 锁定译名嵌入每个批次提示词, 译后被脚本核验。

## 异常与降级 (详细规则见 references/pdf-handling.md)

| 情况 | 处置 |
|---|---|
| 无文本层 (扫描件) | 重跑脚手架加 `--ocr` (pdftoppm + tesseract); 证据降级页级; extraction="ocr" |
| 加密/损坏 PDF | status=failed + 原因, 不绕过权限 |
| 双栏错序 | 脚手架已按列切分 (一致性+宽度+短行三重门槛); 无法确认处标 uncertain |
| 超长文 | --max-batches 限定核心范围, 其余列入 skipped 并说明 |
| 表格/公式为图片 | 图注/表注照译, 图内内容标 未提取, 不猜 |
| 原文残缺/语言混杂 | 按 task.md 语言要求处理; 混入内容如实记录 |
| 预算将尽 | 停译新内容, 按 runtime-contract.md 收尾 (partial) |

## 文档索引

- `references/runtime-contract.md` — 环境事实、预算记账、result.json 组装、契约映射、收尾清单
- `references/translation-protocol.md` — 占位符保护规则、术语锁定、批次协议、核验语义、标注词表
- `references/pdf-handling.md` — 提取路径、双栏/OCR/加密/超长文/多材料处置
- `references/example-run.md` — 最小调用示例 (标注为示例)
- `assets/result_json_template.json` — result.json 信封模板
- `assets/glossary_template.json` — 术语表模板
- `scripts/build_scaffold.py` — 提取/双模式双栏拆列/切段/占位符保护/术语候选/批次提示词 (支持 --ocr)
- `scripts/protect_formulas.py` — 占位符保护与严格回填
- `scripts/merge_batches.py` — 批次译文合并
- `scripts/verify_translation.py` — 完整性/占位符/术语/数字单位/文献编号核验
- `scripts/make_bilingual_md.py` — 双语对照文档
- `scripts/make_result.py` — result.json 组装
