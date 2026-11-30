# PDF 与材料处理（pdf-handling）

本技能**不调用 pdftotext/pdftoppm 等本地外部工具**。文字与版面从平台工具获取，
脚本只做确定性后处理（仅标准库）。

## 1. 提取路径决策

按顺序尝试，满足即停：

| # | 条件 | 动作 |
|---|---|---|
| 1 | 材料已为 .txt/.md | 直接作为页文本（脚本接受 .txt/.md） |
| 2 | 材料为 PDF | 用平台 `pdf-text-tool` 提取文字，保存为 `/app/work/raw.txt`（页间用 `\f` 分隔），`extraction="pdf-text-tool"`，再跑 `build_manifest.py` |
| 3 | `pdf-text-tool` 返回文字层过薄（多数页 < 120 字符） | 判定扫描件，走 OCR 路径（第 3 节） |
| 4 | 提取报错（加密/损坏） | `status=failed`，记录错误文本，不猜测内容 |

`build_manifest.py` 接受 .txt/.md；PDF 输入会提示先走 `pdf-text-tool`。备选路径：
若有 `bohr` CLI，可用 `bohr pdf parse --textual 2 --yes -o json` 后再 `bohr pdf result <token> --formatted markdown`，
把结果整理成 .txt（页间 `\f`）喂给脚本。

## 2. 双栏与错序

- `manifest.json` 的 `column_warning_pages` 列出疑似双栏页。
- 证据包已给出警告；阅读时按列序核对：左列自上而下再右列；段落连续性以行宽与缩进判断。
- 跨栏段落（标题行、宽表格）不作左/右列段落首行。
- 段落被拆散且无法确认顺序 → 该段内容标 `uncertain`，锚点降为页级。

## 3. OCR 路径（扫描件）

1. 用平台 `ocr-tool` 逐页识别（不可用则用 `pdf-render-tool` 渲染关键页后按图阅读）。
2. OCR 文本按页写入 `/app/work/raw.txt`（页间 `\f`），再走 `build_manifest.py` 的 .txt 入口。
3. 所有锚点降级页级；status 允许 `uncertain`；`extraction="ocr"`。
4. OCR 结果与引文逐字核对；低置信行（乱码、公式）不写进断言，记入 uncertainty。

## 4. 加密 / 损坏 / 权限受限

- 提取工具返回错误：读取错误文本，把原因写入 `status_detail`。
- 不破解、不绕过权限；直接 `status=failed`，写明可人工接管位置（如「需人工提供解密后的 PDF」）。

## 5. 超长文（>60 页）

- 证据包预算默认 60,000 字符（`NPE_EVIDENCE_BUDGET`），超出部分在 `evidence.skipped.md`。
- 必覆盖：摘要、引言、方法、结果、讨论、结论、限制、章节索引全文。
- 其余章节按需精读：每次 1~2 章，从 pages.txt 切出目标页。
- 结果中标注「长文模式：以下章节未精读」清单，未覆盖处不生成断言。

## 6. 非中文论文

- 引文一律保留原文语言，逐字；`predicate.text` 用原文谓词短语，`assertion` 用中文概述（若 task.md 要求中文）。
- 数字、单位、符号照抄；不做单位换算（换算了必须标注并写依据）。

## 7. 图表与公式

- manifest.json 的 tables/figures/equations 给出图、表、公式号所在页。
- 表格：关键行列入证据包；断言引表格用 `Table N (pM)` 定位，quote 带表内关键行文字。
- 公式：编号（Eq. N, pM）作锚点；公式语义无法从文字层确认时标 `uncertain`。
- 正文引用图/表但材料未附图（仅文字层）→ 记录「原文引用 Fig. N，材料未见该图」，不猜内容，
  相关断言降级 `uncertain`（证据跨图表且文字层缺失）。

## 8. 多文件材料

- case.json 可能给出多份材料（主论文 + 附录/补充）。每份单独跑 build_manifest.py，
  锚点加来源前缀 `[S1]p3-b2`（S1=主材料，S2=补充）；sources 登记每份材料的页数与提取方式。
- 每条断言只归属一个 `source`。
