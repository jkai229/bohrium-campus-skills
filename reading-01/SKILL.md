---
name: research-pdf-reading-order
description: 解析带文字层的科研论文 PDF，恢复单栏、双栏和跨栏标题的阅读顺序，输出带原页位置的章节、正文、表格、公式候选与插图。用户提供论文并要求结构化提取、核对读序或定位原文证据时使用。
---

# 科研论文 PDF 结构化解析

## 用途与触发条件

用户给出一篇科研论文 PDF，希望按正确顺序读正文、提取可供程序使用的 JSON，或回到原页核对某个标题、单元格、公式或图注时，使用此技能。优先用于有文字层、横向排版的单栏或双栏论文。主文和补充材料分别解析，保留各自的文件名和物理页码。

## 输入与输出

| 文件 | 内容与用法 |
| --- | --- |
| 输入 PDF | 一次传入一份可读文件。带封面时保留原文件，第 1 页始终是 PDF 的第一张物理页，论文首页见 `article_start_page`。 |
| `structure.json` | 块级证据。`pages[].blocks` 按推荐读序排列，每块有 ID、文本类型和位置。可用它检查两栏是否串读。 |
| `paper.json` | 结构化结果。`sections` 与 `body` 通过章节 ID 关联；`tables`、`equations`、`figures` 分别保存表格、公式候选和图。另列题名、摘要、作者、单位、通讯作者及待核项。 |
| `review.html`（可选） | 可离线打开的原页预览。点击文字块或已定位的单元格可查看其在原页的位置。 |

语义对象的 `source.page` 从 1 开始，`source.bbox` 为左上角起算的 PDF 点坐标 `[左, 上, 右, 下]`，`source.block_ids` 可回查同一物理页的证据块。只有图注时，图框可以为空。完整字段见[结构化结果说明](references/structured-result.md)。

## 在玻尔题目环境中调用

1. 由官方 DeepSeek Harness 在已提供的环境中执行。先读 `/input/case.json`、随附的 `task.md` 和题面指定的 `environment/resources.yaml`。清单内的相对资源路径以清单所在目录为基准。读取 `execution-contract`、`scientific-tools-provenance` 确认本次资源和接口。
2. 用 `scientific-python` 给出的解释器。Skill 的核心脚本使用 Python 3.9 及以上的标准库。沿 `pdf-text-tool`、`pdf-render-tool` 找到实际提供的工具或 API。扫描页可用 `ocr-tool`。直接使用已有解释器和工具，无需安装依赖、创建虚拟环境或构建镜像。
3. 若清单给出 Poppler 兼容命令，将文字提取器的真实可执行路径放入 `READING01_PDF_TEXT_TOOL`，将可选的 pdftoppm 兼容渲染器放入 `READING01_PDF_RENDER_TOOL`。逐词框可由 pdftotext 提供，字体和嵌入图框可由 pdftohtml 提供。如清单提供其他接口，依[资源接入说明](references/platform-tools.md)将**这份 PDF** 的实测词框或 OCR 结果交给 `--layout`，页面渲染结果交给 `--render-manifest`。这些选项属于本 Skill，可在运行时设置。

以下命令中的 `python3` 指本次清单的解释器，`PDF` 由当次案例材料路径赋值。在官方安装目录运行。若环境已将兼容的 `pdftotext` 放入 PATH，文字提取可直接调用。查看原页或定位三线表时，一并传入已核实的渲染工具或渲染清单。

```sh
cd /skills/weekly-skill
mkdir -p /app/work /app/output
export TMPDIR=/app/work
python3 -B scripts/parse_pdf.py "$PDF" /app/work/structure.json
python3 -B scripts/structured_result.py /app/work/structure.json /app/work/paper.json
python3 -B scripts/preview.py "$PDF" /app/work/structure.json /app/work/review.html --pages 1
```

只需结构化结果时，也可直接运行 `python3 -B scripts/structured_result.py "$PDF" /app/work/paper.json`。需要公式原式时追加 `--embed-equations`，并提供同一原页的渲染工具或清单。坐标均基于旋转后显示的完整 PDF MediaBox。

## 处理与核对流程

1. **恢复页内读序。** 先用 `parse_pdf.py` 获取文字块和版面位置。跨栏标题将页面分成上下两个区域。先读标题上方的左栏、右栏，再读标题，随后从下方左栏继续。核对标题前后的块，尤其留意右栏起点高于左栏、短标题以及局部单栏的版面。
2. **划分题名、署名、章节和正文。** 在 `paper.json` 沿 `title_source` 核对题名各行，结合字号、对齐、行距和下方署名区分题名续行。分别读取 `authors` 和 `affiliations`。通讯作者须有署名标记、脚注或点名声明等证据；邮箱无法唯一对应时保留空姓名。跨页摘要按每个块的来源页拼读。
3. **提取表格、公式和图。** 带文字层的三线表利用横线与列间留白恢复行列，`rows[r][c]` 和 `cell_bboxes[r][c]` 对应同一格，行列均从 0 起算。跨页表用 `row_sources` 核对所属物理页。公式的线性文字可能丢失上下标或分式关系，可查 `fragments` 和原式裁图。图框见 `source.bbox`，图注见 `caption_source`；核对多行图注的末句和紧接着的正文首句。
4. **交付带证据的结果。** 检查 `status` 和 `uncertainties`，针对可疑页生成预览。转述数值时同时核实表头、单位和格框。交付已确认部分，并指出仍需核对的页、块和原因。不要用空数组推断原文一定没有该类内容。

## 限制与失败处理

- **扫描页或缺少文字层。** 查看 `no_readable_text_layer` 的物理页码。用案例的 `pdf-render-tool` 渲染整页，并用 `ocr-tool` 读取同一方向下的文字和词框。按[OCR 接入约定](references/platform-tools.md)保留页号、尺寸和 OCR 来源，再次运行结构化导出。缺少识别证据时保留缺项。
- **文字、图像或渲染证据不足。** 只有文字而没有位置时，可按页交付文字，注明坐标缺失。只有图注时保留图号、图注和所在页，图框留空。三线表使用实测词框和表线；表格未定位或公式裁图不可用时，保留已确认的字段，结合原页复核。
- **材料损坏、受密码保护或路径有误。** 先读 `structure.json` 的 `status` 和 `uncertainties[].detail`。块级解析遇到读取错误会写入 `failed` 并以退出码 1 结束；`partial` 或 `unable_to_determine` 也可能以 0 退出。部分结果的可用性应按字段与原页证据判断。
- **竖排、多栏、复杂合并表头或叠印。** 保存能够定位的部分，其余在原页逐项复核。仅有图题或表题时按实际定位状态报告。

## 最小示例

输入由 `examples/make_demo.py` 在工作目录生成。先按上节选择题目已提供的工具。从安装目录执行：

```sh
cd /skills/weekly-skill
mkdir -p /app/work/demo
export TMPDIR=/app/work
python3 -B examples/make_demo.py /app/work/demo/paper.pdf
python3 -B scripts/parse_pdf.py /app/work/demo/paper.pdf /app/work/demo/structure.json
python3 -B scripts/structured_result.py /app/work/demo/structure.json /app/work/demo/paper.json
python3 -B scripts/preview.py /app/work/demo/paper.pdf /app/work/demo/structure.json /app/work/demo/review.html --pages 1
```

**示例输出（教学页实测节选）**。第 1 页共 26 个块，以下三个块在 `pages[0].blocks` 中连续出现：

| 读序 | 块 ID | 原文 |
| --- | --- | --- |
| 13 | `p1-b13` | Upper right observation number 6. |
| 14 | `p1-b14` | Combined Results from the Two Experimental Groups |
| 15 | `p1-b15` | Lower left observation number 1. |

打开 `/app/work/demo/review.html`，依次点选这三个块，高亮应从上方右栏末行移到跨栏标题，再到下方左栏首行。教学页省略了作者、单位和摘要，`paper.json` 因此返回 `status: partial`，并在 `uncertainties` 中列出这三项。

## 玻尔案例的交付

在竞赛环境先读 `/input/case.json`、随附的 `task.md` 和实际材料路径，保留原 `case_id` 与 `output_contract`。从实际安装的 Skill 目录调用上述脚本，中间文件可放在 `/app/work`。按当次合同将解析结果和要求的交付物写入 `/app/output`，再从 Skill 根目录运行结构检查：

```sh
python3 scripts/check_result.py /input/case.json /app/output/result.json
```

按[案例输出约定](references/contract.md)逐项核对必填字段、文件和证据。打包 Skill 时收录本文件、`requirements.txt`、`scripts/`、`references/` 和示例生成器；本地生成的 PDF、解析结果和预览留在工作目录。真实开发会话日志单独保留，依赛事要求作为提交轨迹提供。

公开题面与资源名见[玻尔阅读 01](https://play.bohrium.com/api/challenges/product-arena-08-3027d350)。本技能沿用原版的页码与坐标证据设计，按页分流和保留复核位置的做法参考了 [memtomem/pdf-parser](https://github.com/memtomem/agent-skills-public/tree/main/skills/pdf-parser)。
