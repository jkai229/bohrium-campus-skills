# 使用论文结构化 JSON

按[资源接入说明](platform-tools.md)选好本次案例提供的文字和渲染接口，然后在 Skill 目录运行 `python3 -B scripts/structured_result.py paper.pdf paper.json`。若已有含 `pages[].blocks` 的证据文件，可将它作为输入直接转换。需要保留公式原貌时追加 `--embed-equations`，并提供同一 PDF 的渲染器或渲染清单。以块级 JSON 为输入且使用渲染命令时，还需传 `--source-pdf 原文件.pdf`。渲染成功的公式附有裁图，无法渲染的公式保留已读取的内容和原因。

逐词定位接口配合表线可产生 `rendered_three_line` 或 `rendered_horizontal_rules`。它们的单元格边界由实测文字位置和横线推断。表题、表体和单元格坐标分别保存。OCR 文字的页、块及相应语义来源标记为 `text_source: ocr`。不同文字工具提供的字体、字形或图元证据不同，下面字段仅在原材料和所选工具支持时有值。

| 字段 | 如何读取 |
| --- | --- |
| `article_start_page` | 所识别论文首页的 PDF 物理页码，从 1 开始。无法定位题名时为 `null`。机构封面可能使这个值大于 1。`title_source` 指向所选页的题名原文块，前置页仍可在块级文件中查阅。 |
| `corresponding_authors` | 从结构化格式 1.2 起，按原始署名顺序列出有角色证据的作者。`name` 是署名中的姓名，`source` 定位该署名，各项 `evidence[].basis` 与 `evidence[].source` 给出判定依据及所在物理页、块 ID 和坐标。例如，文末声明可以与首页署名位于不同页。 |
| `contacts` | `email` 为提取到的联系邮箱，`author_name` 为有依据的邮箱归属。一个作者可以有多条邮箱记录。可按姓名与通讯作者名单关联。邮箱归属无法唯一确认时保留邮箱，`author_name` 为 `null`。已确认通讯角色但尚无已归属邮箱时可出现 `email: null` 的记录。 |
| `sections` | 每个分节有唯一 `id`、原文标题、`role`、`parent_id` 和按阅读顺序排列的 `content` 引用。编号或字号可支持层级判断，依据见 `level_basis`。无标题的内容区域保留空标题。 |
| `body` | 正文段落含 `id`、`section_id`、`text` 和 `source`。根据 `section_id` 关联分节，同名小节也能区分。版式换栏、换页时，原文的一段可能分成几条带独立坐标的记录。 |
| `tables` | 读取 `rows` 获取二维单元格值，`caption_text` 为表题。`captioned_grid` 表示网格有配对表题，`grid_candidate` 表示待核网格，`possible_figure_grid` 提示网格可能来自绘图。`caption_only` 保留缺少网格的表题。统计实体表格时应核对这些状态。 |
| `equations` | `number` 为可定位的原编号。`text` 是文字层的线性转写，`fragments` 保存片段及各自坐标。分子分母、上下标或化学计量数需以原页或嵌入的 `image` 为准。 |
| `figures` | 图框在 `source.bbox`，图题在 `caption_source`。相连的矩形节点图使用 `asset_type=vector_diagram`，节点、文字和连接线在 `vector_evidence.nodes/connectors`。位图与矢量标记组成的混合图若有明确的上方分隔线、独立图形组和邻近图题，使用 `asset_type=mixed_artwork`，`vector_evidence.components/labels` 记录图元与文字。分隔线另存于 `upper_separator`。索引从 0 开始，按该页 pdfplumber 的 `images`、`rects`、`curves` 或 `lines` 回查。仅找到图题时，图像框为 `null`，`localization_reason` 给出原因。 |

对于同页通栏多面板图，`asset_type="multi_panel_artwork"` 的 `source.bbox` 覆盖已定位的整幅图，`caption_source` 单列图注。沿 `vector_evidence.member_block_ids` 可追溯图内的文字和位图，`components` 给出实际参与定位的原生图元。绘图框有时会穿过单词而产生假单元格，`reclassified_grids` 记录这种情况的原网格和恢复出的图中文字块。需要整图证据或垂直页边文字方向时，请从原 PDF 重新生成块级结果。

跨栏参考文献可沿 `references[].source` 复核页码和原块。遇到无标题摘要，`unlabelled_abstract_inferred` 标记依据版面推定的摘要。摘要有标头而引言缺少标头时，`unheaded_body_start_inferred` 指向版式发生转换的文字。日期、DOI 等引用侧栏与摘要分别保留来源。原文对补充表的引用可以分散在相邻行，块上的 `table_reference: true` 表示这段文字属于引用所在的正文或图注。

通讯作者的 `basis` 可指向署名旁的信封字符（`byline_envelope`）或信封图标（`byline_envelope_icon`）、署名标记对应的通讯脚注（`correspondence_marker`、`contact_note`），也可指向点名的通讯声明（`named_statement`）或明确通讯标签下与署名唯一匹配的姓名邮箱（`correspondence_email`）。

邮箱的 `match_basis` 反映归属证据。`printed_owner` 表示从原文配对，`name_in_address` 表示邮箱用户名与姓名唯一匹配。`name_and_institution` 和 `given_name_and_institution` 均利用地址域名与单位的对应关系，前者还要求邮箱中有姓氏和名字变体，后者使用名字线索。`unresolved` 表示归属仍需核对。

某些期刊把邮箱排在单位脚注中，另在相应署名上加星。脚注可对应到带星作者的单位，且邮箱可唯一对应到该姓名时，会产生 `starred_affiliation_email` 这一推定依据。同一单位脚注中，邮箱用户名恰为署名中唯一的姓氏时，邮箱的 `match_basis` 为 `surname_and_affiliation`。原文另有共同贡献等星号说明时，会保留这层歧义。

期刊也可能逐一公布全部作者的邮箱。跨行的邮箱名单按原文顺序保存在 `contacts`，紧贴邮箱的括号姓名可以用于配对。查询通讯身份时仍须读取 `corresponding_authors`，其脚注来源保留印刷星号及相应说明所在的块。

旧版块级 JSON 保存的是当时选定的题名和署名，可以继续生成预览。需要重新识别封面后的论文首页或提取通讯角色证据时，请将原 PDF 传给 `structured_result.py`，或重新运行 `parse_pdf.py` 后再转换。直接转换缺少角色字段的旧 JSON 时，`legacy_blocks_without_correspondence_roles` 提示该名单需要重算。

同页三线表的 `method` 为 `three_line`。跨页分布的顶线、表头线和底线可标记为 `split_three_line`。`source.bbox` 圈出表体，`caption_source` 指向独立的表题。`rows` 包含表头和数据行。和 `rows` 同形的 `cell_bboxes` 给出逐格推断的原页区域，空格也保留位置。例如 `rows[1][2]` 是第一条数据的第三列。格内出现上下叠排或字形缺失时，`cells_to_review` 提供从 1 起算的行和列，以及 `stacked_text` 或 `unmapped_glyphs` 原因。可用对应的格框裁剪原页，核对分式与上下标。

每条数据之间都有横线且文字能对齐成列时，`method=horizontal_rules`。此时行边界取自原页横线，列边界由各行持续留白推断。字符的字号和基线可用于还原可表示为 Unicode 的上下标，例如 C₄H₁₀O₂ 和 mL⁻¹。表底紧邻的带标号脚注与表内上标对应时，`footnotes` 单列标号 `marker`、说明 `text`、物理页 `page` 和坐标 `bbox`。跨页表可在各物理页的 `parts` 查这些脚注。

从结构化格式 1.1 开始，一条 `tables` 记录可覆盖多页。读取逻辑 `rows` 可得到去除重复表头后的整表。`parts` 按物理页保留原网格、表题、行列、可用的格框及所属章节。顶层 `source` 指向第一页；找第 `r` 行（数组下标从 0 起算）的实际位置，用 `row_sources[r].page` 和 `cell_bboxes[r][c]`。其中 `part_id` 指向物理网格，`row` 是该页网格从 1 起算的行号。单页表直接用 `source.page`。相邻页若存在唯一相符的编号、续表标记和表头，可合并；有明确续表标记但行列证据冲突时，两段分别保留，并记录 `unresolved_table_continuation`。无标记时，两段须位于页底与下页页首、横向重合并属于同一章节。重复表头可用于比对；续页直接从数据开始时，还须有一致的列边界、连续的首列序号和相符的数值列。扫描表、多层合并表头、跨页拆开的单行需回原页确认。

`source.page` 使用从 1 开始的 PDF 物理页码。`bbox` 用 PDF 点，以左上角为原点，依次为左、上、右、下。每个 `block_ids` 都能回到同一 PDF 的块级证据文件。正文之外还单列 `abstract`、`references`、`other_text`，并保留作者、单位和通讯信息。跨页摘要中每条记录保留自己的页码与原文块。空列表表示本次未提取到该类条目。查看文档级 `status` 与 `uncertainties`，已定位论文首页但缺少作者、单位或摘要，以及明确的续表未能归入前表，均可使结果标记为 `partial`。邮箱缺少唯一可证实的署名对应时，查看 `contact_author_unresolved`。各对象还有自己的 `status` 和质量标记；报告结果时按字段说明可核对的部分。

例如，取某个章节下的正文：

```python
import json
from pathlib import Path

paper = json.loads(Path("paper.json").read_text(encoding="utf-8"))
for section in paper["sections"]:
    if section["title"] == "Introduction":
        for para in paper["body"]:
            if para["section_id"] == section["id"]:
                print(para["source"]["page"], para["text"])
```
