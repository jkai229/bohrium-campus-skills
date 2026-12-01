# PDF 与材料处理 (pdf-handling)

## 1. 提取路径决策 (build_manifest.py 自动完成)

| # | 条件 | 动作 |
|---|---|---|
| 1 | 文件为 .txt/.md | 直接作为页文本, extraction="txt" |
| 2 | pdftotext -layout 成功且平均每页 ≥ 60 字符 | 采用, extraction="pdftotext-layout" |
| 3 | 文本层过薄 (平均 < 60 字符/页) | 自动判定扫描件: pdftoppm 渲染 + ocr-tool/tesseract 识别, extraction="ocr" |
| 4 | pdftotext 报错 (加密/损坏) | exit 2, status=failed, 记录错误文本, 不猜测内容 |

- OCR 语言用环境变量 `SPN_OCR_LANG` (默认 eng); 渲染分辨率用 `SPN_OCR_DPI` (默认 200);
  平台 ocr-tool 语言由平台决定。
- 无 OCR 引擎时脚本已渲染好每页 PNG (workdir/ocr_pages/), 并给出人工接管指引。

## 2. 双栏与错序

- 脚本自动按"左列自上而下 → 右列自上而下"恢复阅读顺序, 使同一节的正文块
  归到本节标题之下; 第 1 页正文标题之前的内容按行序作前置元信息。
- 双栏判定: 优先用"左右两列各检出章节标题"; 无标题的续页再用"沟位 x 一致"
  兜底 (各拆分行右列起点 x 稳定且中段拆分行占比足够)。
- manifest.json 的 `column_warning_pages` 列出判定为双栏的页; 块号带 [L]/[R]。
- 跨栏段落 (标题行、宽表格) 不作左/右列段落首行。
- 段落被拆散 (前半在左列底部、后半在右列顶部) 且无法确认顺序 → 该段标 uncertain。
- 章节标题检测异常 (标题出现在列中而非通栏) → 以检测到的页码为准, 该章锚点加 uncertain。

## 3. OCR 路径 (扫描件)

1. build_manifest.py 自动判定文本层过薄后, 用 `pdftoppm -r 200 -png` 渲染每页。
2. 依次尝试 `ocr-tool` (平台)、`tesseract` (兜底) 逐页识别; 结果按页重组为 pages.txt。
3. 所有锚点降级为页级 `p<N>`; status 允许 uncertain; manifest.extraction="ocr"。
4. OCR 结果与引文必须逐字核对, 低置信行 (乱码、公式、表格行列) 不写入断言, 记入 uncertainty。
5. **OCR 模式不识别 title-case 标题** (表格行列、识别噪声高), 只认编号/关键词标题;
   这避免了把表格表头误判成章节。无编号英文标题在扫描件上可能漏检, 属预期取舍。
6. 无 OCR 引擎: 用视觉阅读关键页 (首页、每章首尾、含表格/公式页), 再按页写回 pages.txt。

## 4. 加密 / 损坏 / 权限受限

- pdftotext 返回非零: 读取其 stderr, 把错误原因写入 result.json 的 status_detail。
- 不允许尝试破解密码或绕过权限; 直接报 failed 并说明可人工接管位置 (如 "需人工提供解密后的 PDF")。

## 5. 超长文 (>60 页)

- 证据包预算默认 60,000 字符, 超出部分在 evidence.skipped.md。
- 必覆盖: 摘要、引言、方法、结果、讨论、结论、限制、章节索引全文。
- 其余章节按需精读: 每次精读 1~2 章, 用 sed/awk 从 pages.txt 切出目标页。
- 卡片中标注 "长文模式: 以下章节未精读" 清单。

## 6. 非中文论文

- 引文一律保留原文语言, 逐字。
- 笔记语言: 跟随 task.md 要求; 未指定时用中文撰写笔记, 术语首次出现附原文。
- 数字、单位、符号照抄, 不做单位换算 (换算了必须标注并写依据)。

## 7. 图表与公式

- manifest.json 的 tables/figures/equations 给出图、表、公式号所在页。
- 表格: 关键行列入证据包; 卡片引用表格用 `Table N (pM)` 锚点, 并在 quote 中带表内关键行文字。
- 公式: 编号 (Eq. N, pM) 作锚点; 公式语义无法从文本层确认时标 uncertain。
- 正文引用图/表但材料未附图 (如仅文字层) → 记录 "原文引用 Fig. N, 材料未见该图", 不猜图内容。

## 8. 多文件材料

- case.json 可能给出多份材料 (主论文 + 附录/补充)。每份单独跑 build_manifest.py, 锚点加来源前缀 `[S1]p3-b2` (S1=主材料, S2=补充), sources 中登记每份材料的页数与提取方式。
