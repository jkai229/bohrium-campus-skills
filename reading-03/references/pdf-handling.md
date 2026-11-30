# PDF 与材料处置 (pdf-handling)

## 1. 提取路径

1. `pdftotext -layout -enc UTF-8 <pdf> raw.txt` (平台 pdf-text-tool); 失败或无输出按下方决策。
2. 扫描件 (无文本层): 重跑脚手架加 `--ocr` → `pdftoppm -r 200 -gray -png` 出图
   (平台 pdf-render-tool) + `tesseract` 逐页识别 (平台 ocr-tool, 自动启用 eng+chi_sim);
   证据只有页级, 识别质量差处标 uncertain。
3. `.txt` / `.md` / `.markdown` 材料直接读取 (仍走分段/保护/批次流程)。
4. 多份材料: 对每份单独跑 build_scaffold.py, 产物加序号前缀区分, 分别翻译, 最后合并进 result.json。

## 2. 决策表

| 情况 | 判定 | 处置 |
|---|---|---|
| pdftotext 输出为空 | 无文本层 (扫描件) | `--ocr` 重跑 (pdftoppm + tesseract); 证据降级页级; extraction="ocr"; OCR 质量差处标 uncertain |
| pdftotext 报错 (加密/损坏) | 加密或损坏 | status=failed + 原因, 不绕过权限, 不猜测内容 |
| 双栏页 | 同行拆列(间隙聚集≥25%)或分列独占行(前导空白中位), 且宽度/连贯性/多间隙三重门槛通过 | 脚手架按固定拆列位切分 (左列块在前); 整页表格、公式页、图页不会误拆; 核对原文时按列序; 跨栏段落若被切开, 前后段标 uncertain |
| 表格为图片 | 表格内容不可抽取 | 表注/图注照译; 表内内容标 未提取 (不猜); 若 task.md 要求表格内容, OCR 该页表格区域 |
| 公式渲染为图片 | 公式不可抽取 | 对应位置标 未提取 (不猜); 周边文字照译 |
| 参考文献混入正文 | 读序误判 | 以 REF_LINE_RE 归类; 参考文献默认不译 (kind=reference 跳过), task.md 要求时 --only "reference" |

## 3. 超长文策略

- 默认范围: 全文除参考文献; 批次上限 `--max-batches N` (建议 ≤ 20, 视预算)。
- 任务限定范围: `--only "Methods|Results"` 按章节 zone 过滤, 或 `--only "caption|heading"` 只译图注/标题。
- 范围外段全部列入 skipped 并在 result.json 说明, **不静默丢弃**。

## 4. 双栏与跨页

- 双栏页: 脚手架按左栏块、右栏块顺序组织; 段 id 带 col (L/R), 页码 pNN。
- 跨页段落: pdftotext 按页切分, 跨页段落会在页边界断开; 合并翻译时如发现上一页段尾
  与下一页段首连续 (无句号), 在译文 note 记录 "跨页接续 pNN→pNN+1", 不自行合并段号。

## 5. 原文残缺与语言混杂

- 原文残缺 (缺页/乱码): 可翻译部分照译, 残缺处标 未提取, status 相应降级。
- 语言混杂 (正文含两种语言): 按 task.md 目标语言处理主要语言, 混入内容如实记录。
- 提取文本与实际版面明显不符: 以 pdftoppm 渲染页核对 (pdf-render-tool), 差异记录 uncertainty。

## 6. 时间与预算

- 900 秒 / 64 请求内: 每批翻译约 40–70 秒, 分批落盘, 剩余 <120 秒即收尾。
- 任何脚本失败: 读错误输出定位; 连续两次同法失败换方案 (如 pdftotext -layout 改无 -layout),
  不再重复第三次。
