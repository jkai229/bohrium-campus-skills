# 对接固定案例的工具

玻尔公开资源表列出 scientific-python、official-deepseek-harness、pdf-text-tool、pdf-render-tool 和 ocr-tool。执行时以案例内的 `environment/resources.yaml` 为准，从其中的工具说明确认实际接口和版本。以下选项描述本 Skill 可接收的数据。

## 清单提供命令时

- `--text-tool PATH`（或 `READING01_PDF_TEXT_TOOL`）选择案例清单实际提供的文字工具。pdftotext 的 `-bbox-layout` 接口提供逐词框，适合核查表格单元格。pdftohtml 的 XML 接口额外提供字体与嵌入图像框，适合区分标题、署名和定位插图。XML 的一个文本框可含多个词，页上标记 `geometry_unit: text_run`。如两个接口均已提供，可交叉核对同一物理页。
- 工具名称为 `pdftohtml` 时自动选择 XML。包装命令使用其他名称时传 `--text-format xml` 或设置 `READING01_TEXT_FORMAT=xml`。逐词格式对应 `bbox`。若实际清单明确提供已预装的 pdfplumber 模块，也可显式传 `--text-tool pdfplumber` 获取字形与原生矢量图元。没有配置工具时脚本只查 PATH 上已有的 `pdftotext`。所有工具以本案例的资源声明为准。
- `--render-tool PATH`（或 `READING01_PDF_RENDER_TOOL`）接受清单里的 pdftoppm 兼容命令，用于原页预览、表线定位以及公式裁图。绑定命令时传可执行文件名或路径；选项参数由脚本传入。
- 若工具以 API 或其他命令形式提供，直接调用清单所列接口生成下面的中间文件。只收到纯文本时先报告已读文字、页码和定位限制，可用实际原页/OCR 补充坐标。

## 文字、原图和 OCR 接口

将清单中的工具对原 PDF 实际测得的数据写到 `/app/work/layout.json`，解析时传 `--layout /app/work/layout.json`，或设置 `READING01_LAYOUT`。以下为**接口示意**；哈希必须来自当前 PDF，示意值不可作为案例证据。

```json
{
  "source_sha256": "<原 PDF 的 SHA-256>",
  "coordinates": "displayed-mediabox-top-left-pt",
  "tool": "<实际产生证据的工具名称>",
  "pages": [{
    "page": 1, "width": 612, "height": 792,
    "lines": [{"words": [{"text": "Example", "bbox": [60, 70, 98, 80]}]}],
    "images": [[60, 120, 310, 250]],
    "horizontal_rules": [[60, 310, 300]]
  }]
}
```

- `page` 从 1 起算，每张物理页都应占一项，空页照样保留。使用旋转后显示的完整 MediaBox，单位为 PDF 点，原点在左上。图、词的 bbox 均为 [左,上,右,下]。字号、字族来自工具时可在该行写 `size`、`font`。图框只填写工具确认的实际图形范围。`horizontal_rules` 为 [左,右,纵坐标]。无相关证据时可省略。
- 工具若已产出整份文档的 Poppler `-bbox-layout` XHTML，可在顶层提供 `"bbox_xhtml":"document.xhtml"`，省略已经有文字的页。在 `pages` 只补充扫描页，或补充与原生页一致的图框、表线等证据。引用的文件以这个 JSON 的目录为基准。
- 单页 OCR 若能输出 Tesseract 兼容的词级 TSV，可将该页的 `lines` 替换为 `"ocr_tsv":"scan-page-4.tsv"`，可在页内给出实际 OCR 工具名。TSV 必须基于与 PDF 方向相同的整页图，含页像素尺寸；脚本会将像素词框换算成 PDF 点。如果 OCR API 返回别的格式，可提供按同一坐标系转换的 `lines`，并增加 `"text_source":"ocr"`。页、文字块和待核项保留 OCR 标记。先核对原图，再引用数值与上下标。

逐词 XHTML 对旋转页可能给出旋转前的页宽和页高，词框本身已随页面旋转。传入渲染器、同源渲染清单或该页实测的显示尺寸后，脚本可核对方向。仅采用 XHTML 页头时会在页上保留 `page_size_source: bbox_header_unverified`。XML 若返回零宽或反向的文字框，需改用逐词或 OCR 接口核对受影响的页。

## 渲染接口

用案例的 pdf-render-tool 导出按物理页编号的整页 PNG 或灰度 PGM，保持 MediaBox 边界与方向。将下面的文件交给 `--render-manifest /app/work/render.json`（或 `READING01_RENDER_MANIFEST`）。例如：

```json
{
  "source_sha256": "<原 PDF 的 SHA-256>",
  "pages": [{"page": 4, "width": 612, "height": 792, "png": "page-4.png", "pgm": "page-4.pgm"}]
}
```

只需列出实际渲染的页。宽高用 PDF 点，图像路径相对于清单文件。优先用原始灰度 PGM 定位表线；PNG 可供原页预览和公式裁图。放缩应保持纵横比，不能把裁切过的局部图当成整页。缺少原页位图时保留已有的文字、公式片段及来源坐标。

以 Python 标准库读取 PDF 字节并计算 `hashlib.sha256(...).hexdigest()`，即可获得以上两种清单所需的源哈希。对混合或较大的材料，可先处理任务指定的页，把受证据支持的字段及时写入 `/app/output/result.json`。
