"""Render selected original pages beside their ordered evidence blocks in one offline HTML."""
import argparse
import base64
import html
import json
from pathlib import Path
import os

if __package__:
    from .platform_render import PageRenderer, add_render_args, guard_output
else:
    from platform_render import PageRenderer, add_render_args, guard_output


KIND_NAMES = {"title": "题名", "heading": "标题", "text": "正文", "table": "表格", "figure_label": "图内文字",
              "author": "作者", "affiliation": "作者单位", "correspondence": "通讯信息",
              "caption": "题注", "numeric_label": "数字标签", "image": "图像",
              "equation_candidate": "疑似公式", "header": "页眉", "footer": "页脚",
              "watermark": "水印", "line_number": "手稿行号"}
ISSUE_NAMES = {"overlapping_text": "原页文字框重叠，请核对被覆盖的文字",
               "unresolved_author_byline": "署名和上标交错，请对照原页确认姓名与单位编号",
               "unresolved_affiliation_marker": "署名上标未匹配到唯一的单位条目",
               "authors_not_extracted": "作者栏尚未提取，请核对原页署名区",
               "affiliations_not_extracted": "尚未提取作者单位，请从署名区核对原页",
               "abstract_not_extracted": "尚未提取摘要，请核对论文首页及其续页",
               "contact_author_unresolved": "已定位邮箱，所属作者待核对",
               "corresponding_author_name_unresolved": "已定位通讯说明，姓名未能唯一匹配到署名",
               "legacy_blocks_without_correspondence_roles": "这份旧版块级结果缺少通讯角色证据，可从原 PDF 重新解析",
               "text_outside_page": "文字层有内容越出页面，可见原页只能验证框内的部分",
               "no_readable_text_layer": "未找到可读文字层，可用原页图核对或转 OCR",
               "object_outside_page": "部分对象越出页面",
               "table_extraction_failed": "提取表格失败，请核对原页",
               "three_line_table_extraction_failed": "三线表解析失败，请核对原页"}

BASIS_NAMES = {
    "byline_envelope": "署名旁的信封字符", "byline_envelope_icon": "署名旁的信封图标",
    "correspondence_marker": "署名标记与通讯脚注对应", "contact_note": "通讯脚注",
    "named_statement": "通讯声明点名", "printed_owner": "原文标明邮箱归属",
    "correspondence_email": "通讯说明中的邮箱与署名唯一匹配",
    "starred_affiliation_email": "带星署名与该作者单位脚注中的邮箱相符（推定）",
    "surname_and_affiliation": "邮箱用户名与唯一姓氏相符，地址印在该作者单位脚注中",
    "name_and_institution": "邮箱中的姓名变体与作者单位共同匹配",
    "name_in_address": "邮箱用户名与姓名唯一匹配", "given_name_and_institution": "名字与单位域名共同匹配",
    "unresolved": "邮箱归属待核对",
}


STYLE = """
*{box-sizing:border-box}body{margin:0;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",sans-serif;color:#1e3036;background:#f4f6f3}
main{max-width:1350px;margin:auto;padding:32px clamp(16px,3vw,44px) 60px}h1{font-size:clamp(22px,3vw,34px);line-height:1.25;overflow-wrap:anywhere}h2{font-size:22px;margin-bottom:.3em}
.note,small{color:#495e61}.page{margin:22px 0 38px}.columns{display:grid;grid-template-columns:minmax(0,1.12fr) minmax(0,1fr);gap:18px;align-items:start}
.canvas{position:relative;line-height:0;border:1px solid #c6d1cb;background:white}.canvas img{width:100%;height:auto}
.box{position:absolute;border:2px solid #157765;background:rgba(21,119,101,.16);opacity:0;pointer-events:none}.box.active{opacity:1}
.list{background:#fff;border:1px solid #c6d1cb;padding:8px 12px;max-height:80vh;overflow:auto;scrollbar-gutter:stable}
.item{display:block;width:100%;text-align:left;background:#fff;color:inherit;border:0;border-bottom:1px solid #e1e7e1;padding:10px 7px;font:inherit;cursor:pointer}
.item small{display:block;font-size:12px;font-weight:650}.item.active,.item:hover,.item:focus-visible{background:#e7f3ee}.item span{display:block;white-space:pre-wrap;overflow-wrap:anywhere}
.cells{overflow:auto;margin:4px 0 12px}.cells table{border-collapse:collapse;font-size:13px;line-height:1.35}
.cells td,.cells th{border:1px solid #dae3de;padding:0}.cells th{background:#edf3ef}
.cell{font:inherit;color:inherit;background:transparent;border:0;text-align:left;cursor:pointer;padding:5px;min-width:2em;min-height:2em}.cell.active{background:#d5ede2}
.table-links{margin:0 0 .5em}.table-links a{color:#125e54;margin-right:1em}
.warn{background:#fff5d9;padding:6px 12px;border-left:3px solid #b58420;margin-bottom:8px}.warn p{margin:4px 0}
.byline{background:white;border:1px solid #c6d1cb;padding:10px 14px;margin:12px 0}.byline summary{font-weight:650;cursor:pointer}
.byline dl{margin:6px 0}.byline dt{font-weight:650;margin-top:7px}.byline dd{margin-left:0}.byline a{color:#125e54;text-underline-offset:3px}
@media(max-width:760px){main{padding:14px}.columns{grid-template-columns:1fr}.list{max-height:50vh}}
@media print{.list{max-height:none}.page{break-before:page}}
"""
SCRIPT = """
function highlight(buttons, extraBox) {
  const page = buttons[0].closest('.page');
  for (const active of page.querySelectorAll('.active')) active.classList.remove('active');
  for (const button of buttons) {
    button.classList.add('active');
    document.getElementById(button.dataset.box)?.classList.add('active');
  }
  if (extraBox) document.getElementById(extraBox)?.classList.add('active');
}
for (const page of document.querySelectorAll('.page')) {
  const buttons = page.querySelectorAll('button[data-box]');
  for (const button of buttons) {
    for (const event of ['mouseenter','focus','click']) {
      button.addEventListener(event, () => highlight([button]));
    }
  }
  for (const link of page.querySelectorAll('.byline a[data-sources]')) {
    link.addEventListener('click', event => {
      const rows = link.dataset.sources.split(' ').map(id => document.getElementById('source-' + id)).filter(Boolean);
      if (!rows.length) return;
      event.preventDefault();
      rows[0].focus();
      highlight(rows, link.dataset.evidenceBox);
    });
  }
  if (buttons.length) highlight([buttons[0]]);
}
"""


def byline_summary(doc, selected, block_pages):
    def source_link(entry, label, extra_box=""):
        text = html.escape(label)
        ids = [i for i in entry.get("block_ids", []) if block_pages.get(i) in selected]
        if not ids:
            return text
        target = html.escape(ids[0], quote=True)
        sources = html.escape(" ".join(ids), quote=True)
        return f'<a href="#source-{target}" data-sources="{sources}" data-evidence-box="{extra_box}">{text}</a>'

    rows = []
    authors = []
    for author in doc.get("authors", []):
        markers = ", ".join(map(str, author.get("affiliation_markers", [])))
        authors.append(source_link(author, author["name"]) + f'<sup>{html.escape(markers)}</sup>')
    if authors:
        rows.append('<dt>作者</dt><dd>' + "　·　".join(authors) + '</dd>')
    units = doc.get("affiliations", [])
    if units:
        rows.append('<dt>作者单位</dt>')
        for unit in units:
            marker = unit.get("marker") or ""
            rows.append('<dd>' + source_link(unit, f'{marker}　{unit["text"]}'.strip()) + '</dd>')
    roles = doc.get("corresponding_authors")
    if roles is not None and (authors or roles):
        rows.append('<dt>通讯作者</dt>')
        if not roles:
            rows.append('<dd>未从原文确认通讯作者</dd>')
        for i, role in enumerate(roles):
            rows.append('<dd>' + source_link(role, role["name"]))
            evidence_labels = []
            for j, evidence in enumerate(role.get("evidence", [])):
                page = evidence["page"]
                basis = evidence["basis"]
                label = f'{BASIS_NAMES.get(basis, basis)}（第 {page} 页）'
                box = f'evidence-{i}-{j}' if evidence.get("bbox") else ""
                evidence_labels.append(source_link(evidence, label, box))
            if evidence_labels:
                rows.append(' · ' + '、'.join(evidence_labels))
            rows.append('</dd>')
    contacts = doc.get("contacts", [])
    mailboxes = [c for c in contacts if c.get("email")] if roles is not None else contacts
    if mailboxes:
        rows.append('<dt>' + ('联系邮箱' if roles is not None else '通讯信息') + '</dt>')
        for contact in mailboxes:
            label = '　'.join(filter(None, (contact.get("email"), contact.get("author_name"))))
            basis = contact.get("match_basis")
            if basis:
                label += ' · ' + BASIS_NAMES.get(basis, basis)
            rows.append('<dd>' + source_link(contact, label) + '</dd>')
    return ('<details class="byline" open><summary>作者与单位</summary><dl>'
            + "".join(rows) + '</dl></details>') if rows else ""


def render_page(png, parsed, tables, issues, byline="", page_label="", evidence_boxes=()):
    number = parsed["page"]
    encoded = base64.b64encode(png).decode("ascii")
    boxes, rows, table_links = [], [], []
    def add_box(tag, bbox):
        x0, top, x1, bottom = bbox
        width, height = parsed["width"], parsed["height"]
        style = (f"left:{x0/width:.3%};top:{top/height:.3%};"
                 f"width:{(x1-x0)/width:.3%};height:{(bottom-top)/height:.3%}")
        boxes.append(f'<i class="box" id="{tag}" style="{style}"></i>')
    for tag, bbox in evidence_boxes:
        add_box(tag, bbox)
    for order, block in enumerate(parsed["blocks"], 1):
        tag = f"region-{number}-{order}"
        add_box(tag, block["bbox"])
        text = block.get("text", "")
        table = tables.get(block.get("table_id")) if block["kind"] == "table" else None
        if table and table.get("cell_bboxes"):
            text = f'{len(table["rows"])} 行 × {len(table["rows"][0])} 列 · 点选单元格可查看原页位置'
        elif table:
            text = "\n".join("  |  ".join("" if cell is None else str(cell) for cell in row)
                             for row in table["rows"])
        full = "单栏" if parsed["layout"] == "single-column" else "通栏"
        column = {"left":"左栏", "right":"右栏", "full":full}.get(block["column"], block["column"])
        kind = KIND_NAMES.get(block["kind"], block["kind"])
        label = f'{order:02d} · {column} · {kind} · {block["id"]}'
        source_id = html.escape(block["id"], quote=True)
        rows.append(f'<button id="source-{source_id}" class="item" data-box="{tag}"><small>{html.escape(label)}</small>'
                    f'<span>{html.escape(text)}</span></button>')
        if table and table.get("cell_bboxes"):
            caption = next((b["text"] for b in parsed["blocks"] if b.get("table_id") == table["id"]
                            and b["kind"] == "caption"), "表格")
            table_links.append(f'<a href="#source-{source_id}">{html.escape(caption)}</a>')
            rows.append('<div class="cells"><table>')
            for r, (values, positions) in enumerate(zip(table["rows"], table["cell_bboxes"]), 1):
                rows.append("<tr>")
                element = "th" if r == 1 else "td"
                for c, (value, box) in enumerate(zip(values, positions), 1):
                    cell_id = f"{tag}-r{r}-c{c}"
                    add_box(cell_id, box)
                    value = html.escape(str(value)) if value is not None else ""
                    rows.append(f'<{element}><button class="cell" data-box="{cell_id}" '
                                f'aria-label="第 {r} 行，第 {c} 列，{value or "空白"}">{value}</button></{element}>')
                rows.append("</tr>")
            rows.append("</table></div>")
    messages = []
    for issue in issues:
        reason = ISSUE_NAMES.get(issue["reason"], issue["reason"])
        locations = "、".join(issue.get("block_ids", []))
        messages.append(f"{reason}（{locations}）" if locations else reason)
    warnings = "".join(f'<p>{html.escape(message)}</p>' for message in messages)
    banner = f'<div class="warn">{warnings}</div>' if warnings else ""
    links = '<nav class="table-links">跳到单元格　' + "".join(table_links) + '</nav>' if table_links else ""
    return (f'<section class="page" id="page-{number}"><h2>第 {number} 页{page_label}</h2>{links}{byline}{banner}<div class="columns">'
            f'<div class="canvas"><img alt="PDF 原页 {number}" src="data:image/png;base64,{encoded}">'
            f'{"".join(boxes)}</div><div class="list">{"".join(rows) or "此页未提取到文本块。"}</div></div></section>')


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("pdf", type=Path)
    arg.add_argument("structure", type=Path)
    arg.add_argument("output", type=Path)
    arg.add_argument("--pages", type=int, nargs="+", help="physical pages, starting at 1 (default: first, article start, correspondence evidence)")
    add_render_args(arg)
    args = arg.parse_args()
    manifest = args.render_manifest or os.environ.get("READING01_RENDER_MANIFEST")
    try:
        guard_output(args.output, args.pdf, args.structure, render_manifest=manifest)
    except ValueError as exc:
        arg.error(str(exc))
    doc = json.loads(args.structure.read_text(encoding="utf-8"))
    if manifest and not doc.get("source_sha256"):
        arg.error("regenerate block JSON with the original PDF hash to use a render manifest")
    tables = {t["id"]: t for t in doc["tables"]}
    article_start = doc.get("article_start_page", 1)
    parsed = {p["page"]: p for p in doc["pages"]}
    block_pages = {b["id"]: page for page, p in parsed.items() for b in p["blocks"]}
    evidence_boxes = {}
    default_pages = {1, article_start or 1}
    for i, role in enumerate(doc.get("corresponding_authors", [])):
        for j, evidence in enumerate(role.get("evidence", [])):
            page = evidence["page"]
            default_pages.add(page)
            if evidence.get("bbox"):
                evidence_boxes.setdefault(page, []).append((f'evidence-{i}-{j}', evidence["bbox"]))
    if "corresponding_authors" in doc:
        default_pages.update(block_pages[i] for c in doc.get("contacts", []) for i in c.get("block_ids", [])
                             if i in block_pages)
    selected = list(dict.fromkeys(args.pages or sorted(default_pages)))
    sections = []
    try:
        renderer = PageRenderer(args.pdf, source_sha256=doc.get("source_sha256"),
                                render_tool=args.render_tool, render_manifest=args.render_manifest)
        for index in selected:
            if index not in parsed or not 1 <= index <= doc["page_count"]:
                arg.error(f"no parsed page {index}")
            issues = [u for u in doc["uncertainties"] if u.get("page") == index]
            label = ""
            if article_start and article_start > 1 and index <= article_start:
                label = " · 论文首页" if index == article_start else " · 前置页"
            summary = byline_summary(doc, selected, block_pages) if index == article_start else ""
            page = parsed[index]
            png = renderer.page_png(index, page["width"], page["height"])
            sections.append(render_page(png, page, tables, issues, summary, label, evidence_boxes.get(index, ())))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        arg.error(str(exc))
    title = html.escape(doc.get("title") or args.pdf.name)
    output = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
              '<meta name="viewport" content="width=device-width,initial-scale=1"><title>阅读顺序核对</title>'
              f'<style>{STYLE}</style><main><h1>{title}</h1>'
              '<p class="note">按编号阅读。点选或用键盘聚焦文本块，可在原页查看对应位置。</p>'
              f'{"".join(sections)}</main><script>{SCRIPT}</script></html>')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(output, encoding="utf-8")


if __name__ == "__main__":
    main()
