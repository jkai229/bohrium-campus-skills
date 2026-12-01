---
name: research-pdf-parsing
description: 把一份科研论文 PDF 解析成可核验的结构化结果（正文读序、章节层级、表格、公式、图注与页/框证据）。用平台提供的 pdf-text-tool / ocr-tool / pdf-render-tool 提取文字与版面，再用纯标准库脚本做读序排序、结构与契约组装，不 pip install 任何外部包。用于双栏/多栏阅读顺序修正、章节与表格结构还原、公式与图注定位、扫描件 OCR 等文献文档解析任务；不用于与给定材料无关的写作、翻译或代码调试。
---

# 科研论文 PDF 结构化解析（无外部依赖版）

把一份 PDF 解析成「排得对、拆得清、核得回」的结构化 JSON。四条硬约束：

1. **不装任何外部包** — 全流程只用平台工具 + Python 标准库（`json`/`re`/`sys`/`os`/`collections`）。
   禁止 `pip install`、禁止依赖 `pdfplumber`/`fitz`/`pandas`。装不上就等于整题零分。
2. **文字只从平台工具拿** — 优先 `pdf-text-tool`（有文字层）与 `ocr-tool`（扫描件），
   用 `pdf-render-tool` 渲染页面核对读序；工具不可用时诚实降级，不靠猜补字。
3. **读序由脚本确定性排序** — 块按页码 → 栏位 → 纵向坐标 → 横向坐标排序，双栏不串栏，
   跨栏标题特殊处理，不把相邻段落拼成一句。
4. **契约优先组装** — `result.json` 覆盖 `output_contract` 的**全部字段**（逐字照抄字段名），
   带 `case_id`、状态、证据位置与不确定项；缺字段、缺文件、读不出都在结果里如实标注。

## 何时使用

- 触发：任务要求把给定论文/材料解析成结构化结果，重点在多栏读序、章节层级、表格行列与
  单元格归属、公式上下标与希腊字母、图注定位、扫描件 OCR、回到原页核对位置。
- 不触发：与给定材料无关的写作；整稿翻译；纯代码调试。
  若任务只是大意转述、明确不要结构化解析，不必启用全流程。

## 输入 / 输出

- 输入：`/input/case.json`（`case_id`、`output_contract`、材料路径）、`/input/task.md`（范围与特殊要求）。
- 工作目录：`/app/work`（中间产物）；最终产物：`/app/output`。
- 产物：`result.json`（必交）、`structure.json`（块级证据）、`blocks.json`（规范化提取块）、`evidence.md`（可读核对页）。
- 本技能文件以 `<SKILL>` 代指安装路径（评测环境为 `/skills/weekly-skill`）。

## 工作流（按顺序执行；预算与落盘纪律见 references/runtime-contract.md）

### 阶段 0 — 读题（1 次请求）

读 `/input/case.json` 与 `/input/task.md`，逐字记下：

- `case_id` 与 `output_contract` 的**全部字段名**（组装 result.json 时必须照抄）；
  case.json 未给出契约字段时，按 task.md 的输出要求自定最少字段（如 `document` / `sections` /
  `tables` / `equations` / `figures` / `uncertainties`），并在 result.json 的 uncertainty 注明；
- 材料路径（可能多份）；按 case.json 字段找实际文件，找不到则在 `/input` 目录列举。
  **以实际文件内容为准，不依据标签猜测内容**；
- 解析范围（全文 / 指定章节 / 指定页）与版式提示（是否双栏、是否有扫描页）。

### 阶段 1 — 提取文字与版面（工具调用，见 references/tools.md）

按 `references/tools.md` 的优先级，把 PDF 提成**规范化块**：

1. 有文字层 → 用 `pdf-text-tool` 取块，**原样保存**到 `/app/work/raw_tool.json`
   （保留 `order` 读序、归一化 `bbox`+`page_size`、公式 `latex_repr`、表格 `structure`/`contents`）；
2. 无文字层 / 扫描页 → 用 `ocr-tool`；
3. 用 `pdf-render-tool` 渲染 1–2 页确认栏数与读序，读序存疑的页逐页渲染核对；
4. 归一化：

```bash
mkdir -p /app/work
python3 <SKILL>/scripts/normalize_blocks.py /app/work/raw_tool.json /app/work/blocks.json
```

`normalize_blocks.py` 自动换算坐标、统一页码、保留公式 LaTeX 与表格结构；
打印 `status=unrecognized` 时按 `references/tools.md` 手工整理后重跑。

### 阶段 2 — 读序排序 + 结构组装（脚本，≤2 次请求）

```bash
python3 <SKILL>/scripts/reading_order.py /app/work/blocks.json /app/work/ordered.json
python3 <SKILL>/scripts/build_structure.py /app/work/ordered.json /app/work/structure.json
```

- `reading_order.py`：有上游 `order` 时优先信任（Uni-Parser 的 xy_cut 读序），
  否则按页 → 栏 → 纵向 → 横向排序；自动检测双栏/三栏；跨栏标题归位；页眉页脚/页码
  （`type=chrome` 或位置）移入 `ignored` 供核对。
- `build_structure.py` 输出**结构化结果**：
  `title`/`authors`/`affiliations`/`abstract`；
  `sections[{id,title,level,source}]`；
  `body[{section_id,paragraphs[{text,first_sentence,source}]}]`；
  `tables[{id,caption,header,rows,n_rows,n_cols,source}]`（行列与单元格重建）；
  `equations[{id,latex,number,source}]`（公式 LaTeX + 编号）；
  `figures[{id,caption,source}]`、`references`、`footnotes`。
  每个对象带 `source.page`/`source.bbox`/`source.block_ids`。

读 `/app/work/structure.json` 核对（1 次请求）：章节层级、表格行列、公式编号是否合理；
不对就回到阶段 1 调整，不要硬凑。

### 阶段 3 — 契约组装（脚本 + 回填，1~2 次请求）

```bash
python3 <SKILL>/scripts/scaffold_contract.py /input/case.json /app/work
python3 <SKILL>/scripts/make_result.py /app/work/structure.json /app/work/contract.json /app/output/result.json
python3 <SKILL>/scripts/validate_result.py /input/case.json /app/output/result.json
```

`scaffold_contract.py` 把 `output_contract` 的字段清单与骨架写到 `/app/work/contract.json`；
`make_result.py` 把 structure.json 映射进契约字段并逐字保留字段名；`validate_result.py`
校验字段齐全性、锚点（页码/段落/区块）与状态标注。校验报缺 → 按报错补字段后重跑。

### 阶段 4 — 落盘与自查

- 把 `result.json`、`structure.json`、`blocks.json`、`evidence.md` 放入 `/app/output`；
- 逐项核对 `references/runtime-contract.md` 末尾的交付清单；
- 状态写清：`success` / `partial`（写明缺了什么）/ `failed`（写明原因），
  不确定项写进 `uncertainties`，未报告/读不出的**如实标注，不猜测补齐**。

## 失败处理（摘要，见 references/failure-handling.md）

- 工具不可用：改用可用工具；文字层缺失走 OCR；都无法获得文字 → 输出 `status: failed` + 原因，
  绝不编造正文。
- 双栏检测存疑：保留两种读序候选并在 `uncertainties` 说明。
- 表格/公式识别不可靠：保留原文块与坐标，标注 `confidence` 与"需人工核对"。
- 中间产物尽早落盘，超时也能交出 partial 结果。

## 文档索引

- `references/tools.md` — 平台工具调用优先级、规范化 blocks 格式、Uni-Parser 用法。
- `references/reading-order.md` — 双栏/多栏读序规则、跨栏标题、页眉页脚判据。
- `references/runtime-contract.md` — 预算、路径、result.json 组装规则与交付清单。
- `references/failure-handling.md` — 加密/扫描/乱码/缺文件等异常的处置。
- `assets/blocks_schema.json` — 规范化块的字段说明（供脚本与人工核对）。
