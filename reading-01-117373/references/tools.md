# 平台工具调用与规范化块格式

本技能**不装外部包**。文字与版面一律从平台工具获取，脚本只做确定性后处理（仅 Python 标准库）。

## 1. 工具优先级

| 场景 | 首选 | 备选 |
| --- | --- | --- |
| 有文字层 PDF | `pdf-text-tool`（带页码、归一化 `bbox`、`order` 读序、表格/公式结构的块） | `bohr pdf parse`（Uni-Parser，同一后端） |
| 扫描件/无文字层 | `ocr-tool` | `pdf-render-tool` 渲染页后按图识别 |
| 核对读序/栏数 | `pdf-render-tool`（渲染页面图） | 人工看块坐标 |
| 后处理 | `scientific-python`（标准库即可） | 本技能脚本 |

**一次拿整页/整篇的块，不要逐块多次调用。** 工具返回的结构块要**原样保存**，尤其是：
`order`（读序）、`bbox`（归一化坐标）+ `page_size`、`latex_repr`（公式 LaTeX）、
`structure`/`contents`（表格行列与单元格）。坐标与结构是"排得对、拆得清、核得回"的根据，
**不要只留纯文本**。

## 2. Uni-Parser / pdf-text-tool 真实输出形态

评测环境 `pdf-text-tool` 底层是 Bohrium Uni-Parser，常见返回以下任一种形态，
`normalize_blocks.py` 都能识别，把工具输出**原样存到 `/app/work/raw_tool.json`** 再喂给脚本即可。

### 2a. pages_dict（每页一个块列表，最常见）

```json
{
  "data": {
    "pages_dict": [
      [                          // 第 1 页（0-based 的第 0 页）
        {
          "type": "title",       // documenttitle / title / paragraph / equation /
                                 // equationid / table / tablecaption / figure /
                                 // figurecaption / pagenumber / header / footer ...
          "bbox": {"x1": 0.249, "x2": 0.752, "y1": 0.108, "y2": 0.130},
                                 // 归一化坐标，x1=左 x2=右 y1=上 y2=下
          "page_size": [1131, 1463],   // 实际页宽高（PDF 点）
          "page": 0,             // 0-based 物理页
          "order": 0,            // 该页内的阅读顺序
          "text": "A Two-Column ...",
          "confidence": 0.89
        }
      ],
      [ ... ]                    // 第 2 页
    ]
  }
}
```

公式块 `text` 可能为空，内容在 `latex_repr`；表格块 `text` 可能为空，内容在
`contents`（扁平单元格值）与 `structure`（`<table><tr><td>[[VL_TABLE_n_m]]</td>…` 行列骨架）。

### 2b. objects（平铺块列表）

```json
{ "data": { "objects": [
    { "class": "documenttitle", "float_xyxy": [0.249,0.108,0.752,0.130],
      "page": 0, "confidence": 0.90,
      "str": "\\begin{documenttitle}\nA Two-Column ...\n\\end{documenttitle}\n" }
] } }
```

`str` 对公式是 LaTeX（`\begin{equation}…\end{equation}`）、对表格是 Markdown 管道表、
对标题/正文是纯文本。`objects` 形态通常**不带 `page_size` 与 `order`**，此时脚本用
归一化坐标按确定性规则排序。

### 2c. 传统 pages[].blocks / 平铺 blocks

旧式工具输出（`pages[].blocks` 或平铺 `blocks`/`items`/`lines`）也兼容。

## 3. 归一化块格式（blocks.json）

所有工具输出先归一化成下面的格式，再交给 `reading_order.py`：

```json
{
  "meta": {"source": "pdf-text-tool", "shape": "pages_dict", "block_count": 21},
  "blocks": [
    {
      "id": "p1-b0",
      "text": "1 Introduction",
      "type": "heading",          // title|heading|abstract|text|table|caption|
                                  // equation|equation_number|figure|reference|
                                  // footnote|chrome|author|affiliation|keywords
      "page": 1,                  // 物理页码，从 1 开始
      "bbox": [104.6, 432.2, 314.0, 454.3],   // PDF 点坐标 [左,上,右,下]（有 page_size 时）
      "confidence": 0.89,
      "level": 1,
      "order": 4,
      "latex": "...",             // 公式块
      "markdown_table": "...",    // 表格块（objects 形态）
      "table_html": "<table>...", // 表格块（pages_dict 形态）
      "table_contents": ["Parameter","Value",...]
    }
  ]
}
```

归一化命令：

```bash
python3 <SKILL>/scripts/normalize_blocks.py /app/work/raw_tool.json /app/work/blocks.json
```

脚本自动：把归一化 `bbox` 乘 `page_size` 换算成点坐标、页码 0-based→1-based、
映射上游 type/class 到规范 type、保留公式 LaTeX 与表格结构。识别失败打印
`status=unrecognized`，此时按本文件字段把工具输出手工整理成上述格式再跑。

## 4. 官方 Uni-Parser（`bohr pdf`）用法（备选路径）

若评测环境提供 `bohr` CLI，可用同一后端：

```bash
bohr pdf parse --file ./paper.pdf --textual 2 --table 2 --equation 2 --chart 1 --yes -o json
bohr pdf result <token> --pages-dict -o json    # 页级平铺块（带 order/page_size）
bohr pdf result <token> --objects -o json       # 平铺块（str 含 LaTeX/Markdown 表格）
bohr pdf result <token> --formatted markdown -o json   # 全文 Markdown（可作核对基线）
```

- 结果保存为工具输出 JSON 后，仍走 `normalize_blocks.py` 归一化。
- 解析按页计费（0.05 元/页），非交互需 `--yes`；获取已有结果免费、可重试。
- 没有 `bohr` CLI 或没有网络/计费授权时**不要卡在这里**，退回 `pdf-text-tool`/`ocr-tool`。

## 5. 落盘与证据

- 工具原始输出存 `/app/work/raw_tool.json`，规范化块存 `/app/work/blocks.json`。
- 最终 `result.json` 里每个 section/table/equation/figure 带 `source.page`/`source.bbox`/
  `source.block_ids`，保证"每段文字、每张表、每条公式都能指回原页"。
