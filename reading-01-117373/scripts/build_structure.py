#!/usr/bin/env python3
"""build_structure.py — 把阅读顺序块组装成章节/正文/表格/公式/图的结构化结果。

用法:
  python3 build_structure.py <ordered.json> <structure.json>

只依赖标准库。产出(比旧版更完整):
  title / authors / affiliations / abstract
  sections[{id,title,level,source}]
  body[{section_id,paragraphs[{text,first_sentence,source}]}]
  tables[{id,caption,header,rows,n_rows,n_cols,source}]
  equations[{id,latex,number,source}]
  figures[{id,caption,source}]
  references[] / footnotes[] / uncertainties[]

表格行列重建优先级: Markdown 管道表 > 表格 HTML(structure + contents) > 扁平 contents
按列数折行。公式编号从相邻 equation_number 块绑定; 图/表题注从相邻 caption 块绑定。
每个对象带 source.page / source.bbox / source.block_ids, 保证「核得回」。
"""
import json
import re
import sys
import os

NUM_HEADING = re.compile(r"^(\d+(\.\d+)*[\.\)、\s]+|[一二三四五六七八九十]+[、\.]|\([a-zA-Z]\)|\[[a-zA-Z]\])")
ABSTRACT_WORDS = re.compile(r"^(abstract|摘要|abstract of|synopsis)\b", re.IGNORECASE)
SENT_SPLIT = re.compile(r"(?<=[.!?。！？])\s+")


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _src(b):
    bb = b.get("bbox")
    return {
        "page": int(_f(b.get("page"), 1)),
        "bbox": [round(_f(bb[i]), 1) for i in range(4)] if isinstance(bb, (list, tuple)) and len(bb) >= 4 else None,
        "block_ids": [str(b.get("id", ""))],
    }


def _heading_level(text):
    m = NUM_HEADING.match(text)
    if m:
        num = m.group(1).strip()
        return num.count(".") + 1
    return 1


def _first_sentence(text):
    t = (text or "").strip()
    if not t:
        return ""
    parts = [p for p in SENT_SPLIT.split(t) if p.strip()]
    return parts[0].strip() if parts else t


def _parse_markdown_table(md):
    """解析 Markdown 管道表, 返回 (header, rows)。失败返回 None。"""
    if not md:
        return None
    lines = [ln.strip() for ln in md.splitlines() if "|" in ln]
    if len(lines) < 2:
        return None
    def cells(ln):
        ln = ln.strip()
        if ln.startswith("|"):
            ln = ln[1:]
        if ln.endswith("|"):
            ln = ln[:-1]
        return [c.strip() for c in ln.split("|")]
    header = cells(lines[0])
    # 分隔行 |:---|:---|
    if re.match(r"^\s*:?-{2,}", cells(lines[1])[0]) if cells(lines[1]) else False:
        data_lines = lines[2:]
    else:
        # 没有分隔行: 首行也可能是数据行
        data_lines = lines[1:]
    rows = [cells(ln) for ln in data_lines]
    rows = [r for r in rows if any(c for c in r)]
    if not header or not rows:
        return None
    ncols = len(header)
    rows = [r[:ncols] + [""] * (ncols - len(r)) for r in rows]
    return header, rows


def _parse_table_html(html, contents):
    """解析 <table><tr><td>[[VL_TABLE_n_m]]</td>...</table> 结构, 用 contents 替换占位符。
    返回 (header, rows)。"""
    if not html:
        return None
    trs = re.findall(r"<tr>(.*?)</tr>", html, re.DOTALL)
    grid = []
    for tr in trs:
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.DOTALL)
        row = []
        for td in tds:
            td = td.strip()
            m = re.match(r"\[\[VL_TABLE_(\d+)_(\d+)\]\]", td)
            if m and isinstance(contents, list):
                i = int(m.group(1))
                row.append(contents[i] if i < len(contents) else td)
            else:
                row.append(td)
        grid.append(row)
    grid = [r for r in grid if any(c for c in r)]
    if len(grid) < 2:
        return None
    return grid[0], grid[1:]


def _parse_table(b):
    """从块里重建表格 (header, rows)。"""
    header, rows = None, None
    md = b.get("markdown_table")
    if md:
        parsed = _parse_markdown_table(md)
        if parsed:
            header, rows = parsed
    if header is None:
        html = b.get("table_html")
        contents = b.get("table_contents")
        if html:
            parsed = _parse_table_html(html, contents)
            if parsed:
                header, rows = parsed
    if header is None:
        contents = b.get("table_contents")
        if isinstance(contents, list) and contents:
            # 扁平 contents: 从 html 猜列数, 否则按合理默认
            html = b.get("table_html")
            ncols = 0
            if html:
                trs = re.findall(r"<tr>", html)
                tds_first = re.search(r"<tr>(.*?)</tr>", html, re.DOTALL)
                if tds_first:
                    ncols = len(re.findall(r"<td", tds_first.group(1)))
            if ncols <= 0:
                ncols = 4
            header = contents[:ncols]
            rows = [contents[i:i + ncols] for i in range(ncols, len(contents), ncols)]
    if header is None:
        return None, None
    return header, rows


def _bind_caption(idx, flat, consume):
    """把 caption 块绑定到前面最近的 table/figure。返回 caption 文本(或 None)。"""
    if idx + 1 >= len(flat):
        return None
    nxt = flat[idx + 1]
    if nxt.get("type") == "caption":
        if consume is not None:
            consume.add(idx + 1)
        return nxt.get("text", "")
    return None


def _bind_eq_number(idx, flat, consume):
    if idx + 1 >= len(flat):
        return None
    nxt = flat[idx + 1]
    if nxt.get("type") == "equation_number":
        if consume is not None:
            consume.add(idx + 1)
        return nxt.get("text", "")
    return None


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    src, dst = sys.argv[1], sys.argv[2]
    if not os.path.exists(src):
        print("错误: 输入不存在: %s" % src)
        sys.exit(1)
    with open(src, "r", encoding="utf-8") as f:
        data = json.load(f)

    pages = data.get("pages", [])
    flat = []
    for pg in pages:
        for b in pg.get("ordered", []):
            flat.append(b)

    title = None
    authors = []
    affiliations = []
    abstract_blocks = []
    sections = []
    body_map = {}
    tables = []
    equations = []
    figures = []
    references = []
    footnotes = []
    uncertainties = []
    consumed = set()

    current_idx = -1
    in_abstract = False

    for i, b in enumerate(flat):
        if i in consumed:
            continue
        t = b.get("type")
        text = b.get("text", "") or ""

        if t == "title" and title is None:
            title = text
            continue

        if t == "author":
            authors.append(text)
            continue
        if t == "affiliation":
            affiliations.append(text)
            continue
        if t == "keywords":
            # 关键字单独记, 不并入正文
            references = references  # no-op; 记入 extra 由调用方决定
            continue

        if t == "heading":
            if ABSTRACT_WORDS.match(text.strip()):
                current_idx = -1
                in_abstract = True
                continue
            in_abstract = False
            current_idx = len(sections)
            sections.append({
                "id": "sec-%d" % current_idx,
                "title": text,
                "level": b.get("level") or _heading_level(text),
                "source": _src(b),
            })
            body_map[current_idx] = []
            continue

        if t == "abstract":
            in_abstract = True
            continue

        if in_abstract and t == "text":
            abstract_blocks.append({"text": text, "source": _src(b)})
            continue

        if t == "table":
            header, rows = _parse_table(b)
            caption = _bind_caption(i, flat, consumed)
            tables.append({
                "id": "tab-%d" % len(tables),
                "caption": caption or "",
                "header": header or [],
                "rows": rows or [],
                "n_rows": len(rows or []),
                "n_cols": len(header or []),
                "source": _src(b),
                "confidence": b.get("confidence"),
            })
            continue

        if t == "equation":
            latex = b.get("latex") or text
            number = _bind_eq_number(i, flat, consumed)
            equations.append({
                "id": "eq-%d" % len(equations),
                "latex": latex,
                "number": number or "",
                "source": _src(b),
                "confidence": b.get("confidence"),
            })
            continue

        if t == "equation_number":
            continue  # 已被绑定或孤立

        if t == "figure":
            caption = _bind_caption(i, flat, consumed)
            figures.append({
                "id": "fig-%d" % len(figures),
                "caption": caption or "",
                "source": _src(b),
                "confidence": b.get("confidence"),
            })
            continue

        if t == "caption":
            # 未绑定到前面 table/figure 的孤立题注: 按前缀归入图/表
            if re.match(r"^(fig\.?|figure|图)\b", text.strip(), re.IGNORECASE):
                figures.append({
                    "id": "fig-%d" % len(figures),
                    "caption": text,
                    "source": _src(b),
                    "confidence": b.get("confidence"),
                })
            elif re.match(r"^(table|表)\b", text.strip(), re.IGNORECASE):
                tables.append({
                    "id": "tab-%d" % len(tables),
                    "caption": text,
                    "header": [],
                    "rows": [],
                    "n_rows": 0,
                    "n_cols": 0,
                    "source": _src(b),
                    "confidence": b.get("confidence"),
                })
            continue

        if t == "reference":
            references.append({"text": text, "source": _src(b)})
            continue

        if t == "footnote":
            footnotes.append({"text": text, "source": _src(b)})
            continue

        if t == "chrome":
            continue

        # 默认: 正文
        if current_idx < 0 and not in_abstract:
            # 标题之后、首个章节之前的正文(如作者、单位、投稿信息)
            if title is not None and not authors and len(abstract_blocks) == 0:
                authors.append(text)
                continue
        body_map.setdefault(current_idx, []).append({"text": text, "source": _src(b)})

    # 未分节正文(章节之前)
    body = []
    if current_idx >= 0 and body_map.get(-1):
        body.append({"section_id": None,
                     "paragraphs": [{"text": p["text"], "first_sentence": _first_sentence(p["text"]),
                                     "source": p["source"]} for p in body_map[-1]]})
    for idx, sec in enumerate(sections):
        paras = body_map.get(idx, [])
        body.append({
            "section_id": sec["id"],
            "paragraphs": [{"text": p["text"], "first_sentence": _first_sentence(p["text"]),
                            "source": p["source"]} for p in paras],
        })

    # 摘要段落也补 first_sentence
    for a in abstract_blocks:
        a["first_sentence"] = _first_sentence(a["text"])

    out = {
        "meta": {
            "source": src,
            "page_count": len(pages),
            "section_count": len(sections),
            "table_count": len(tables),
            "equation_count": len(equations),
            "figure_count": len(figures),
            "reference_count": len(references),
            "footnote_count": len(footnotes),
        },
        "title": title,
        "authors": authors,
        "affiliations": affiliations,
        "abstract": abstract_blocks,
        "sections": sections,
        "body": body,
        "tables": tables,
        "equations": equations,
        "figures": figures,
        "references": references,
        "footnotes": footnotes,
        "uncertainties": uncertainties,
    }
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("结构组装完成: 标题=%s / %d 节 / %d 段 / %d 表 / %d 公式 / %d 图 / %d 参考文献 -> %s"
          % ("有" if title else "无", len(sections),
             sum(len(p["paragraphs"]) for p in body), len(tables), len(equations),
             len(figures), len(references), dst))


if __name__ == "__main__":
    main()
