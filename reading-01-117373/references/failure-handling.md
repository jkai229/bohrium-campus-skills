# 异常与失败处理

任何异常都要**如实标注并交 partial/failed**，绝不靠猜补齐文字或编造软件状态。

## 1. 工具不可用

- `pdf-text-tool` 不可用 → 试 `ocr-tool`；两者都不可用 → 试 `bohr pdf parse`（若有 CLI）。
- 都无法获得文字 → `status: failed`，result.json 写原因（如 `pdf-text-tool unavailable`），
  附已完成的任何中间产物。**不编造正文。**

## 2. 无文字层 / 扫描件

- 用 `ocr-tool` 逐页识别；每页记录 `confidence`，低置信页写进 uncertainties。
- OCR 错字不做"合理猜测"改写；保留原识别结果，标 `confidence` 与"需人工核对"。

## 3. 加密 PDF / 缺文件

- 加密或损坏 → `status: failed`，写明具体错误（如 `encrypted`、`corrupt`）。
- 材料路径在 `/input` 找不到 → 先列举 `/input` 目录找实际文件；仍找不到 → failed + 原因。

## 4. 乱码字体 / 符号失真

- 公式上下标、希腊字母、特殊符号失真 → 原样保留，标 `uncertainties`，不"修"成通顺公式。
- 段落文字乱码 → 保留原块 + 页码，标注"该块文字层乱码，需人工/OCR 复核"。

## 5. 双栏 / 表格 / 公式识别不可靠

- 双栏判定存疑 → 保留两种候选读序，写进 uncertainties。
- 表格行列/单元格归属不确定 → 保留原始单元格坐标，`confidence` 调低。
- 公式识别不可靠 → 保留原块与编号，标注依据不足。

## 6. 超时 / 预算耗尽

- 每阶段完成后立刻落盘 `/app/work` 与 `/app/output`。
- 预算将尽时停止新解析，把已完成的 partial 结果整理成 result.json 交上去；
  uncertainties 写明"因预算截止，剩余页/对象未完成"。
