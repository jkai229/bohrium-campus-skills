#!/usr/bin/env python3
"""normalize_blocks.py — 把平台 PDF 工具的提取结果归一化为规范化块格式。

用法:
  python3 normalize_blocks.py <工具输出.json> <blocks.json>

目的: 平台 `pdf-text-tool` / `bohr pdf` (Uni-Parser) 会吐出几种不同形态的结果:
  * pages_dict —— 每页一个块列表, 块带 type / bbox{x1,x2,y1,y2}(归一化) / page_size /
    order(读序) / text / contents / latex_repr / structure(表格HTML);
  * objects —— 平铺块列表, 块带 class / float_xyxy(归一化) / page / str(含 LaTeX 公式
    与 Markdown 表格) / confidence;
  * 传统 pages[].blocks 或平铺 blocks / items / lines。

本脚本把它们统一成 assets/blocks_schema.json 定义的格式, 供 reading_order.py 确定性
排序与 build_structure.py 结构组装。坐标统一换算成 PDF 点坐标 [左,上,右,下]; 页码统一
1-based。只依赖标准库, 识别失败原样透传并写 status=unrecognized。
"""
import json
import re
import sys
import os

# 类名/type -> 规范 type。上游可能给出 class 或 type, 命名不一。
TYPE_MAP = {
    # 标题/章节
    "documenttitle": "title", "doctitle": "title", "paper_title": "title", "title": "heading",
    "section_title": "heading", "section": "heading", "heading": "heading", "header_title": "heading",
    "subtitle": "heading", "subsection": "heading",
    # 摘要/正文
    "abstract": "abstract", "abstract_text": "abstract",
    "paragraph": "text", "text": "text", "body": "text", "line": "text", "para": "text",
    # 表格
    "table": "table", "tabular": "table", "grid": "table",
    "tablecaption": "caption", "table_caption": "caption", "caption": "caption",
    "figcaption": "caption", "figure_caption": "caption", "imagecaption": "caption", "image_caption": "caption",
    # 公式
    "equation": "equation", "formula": "equation", "math": "equation", "display": "equation",
    "equationid": "equation_number", "equation_number": "equation_number", "eqnid": "equation_number",
    # 图
    "figure": "figure", "image": "figure", "picture": "figure", "chart": "figure",
    "figurecaption": "caption",
    # 页眉页脚/页码
    "pagenumber": "chrome", "page_number": "chrome", "footer": "chrome", "header": "chrome",
    "pagenum": "chrome", "runninghead": "chrome",
    # 参考文献/脚注
    "reference": "reference", "referenceitem": "reference", "bibliography": "reference",
    "reference_entry": "reference", "ref": "reference",
    "footnote": "footnote", "footnotes": "footnote", "pagenote": "footnote", "page_note": "footnote",
    # 作者/单位
    "author": "author", "affiliation": "affiliation", "affil": "affiliation",
    "email": "author", "keyword": "keywords", "keywords": "keywords",
}

ENV_RE = re.compile(r"\\begin\{([a-z_0-9]+)\}\s*(.*?)\s*\\end\{\1\}", re.DOTALL)
LATEX_ENV_KEYS = {"equation", "align", "align*", "equation*", "displaymath", "gather", "table", "figure", "documenttitle", "title", "abstract"}


def _pick(d, *names, default=None):
    for n in names:
        if n in d and d[n] is not None:
            return d[n]
    return default


def _num(x, default=0.0):
    try:
        if isinstance(x, bool):
            return default
        if isinstance(x, (int, float)):
            return float(x)
        s = str(x).strip()
        if not s:
            return default
        return float(s)
    except (TypeError, ValueError):
        return default


def _map_type(cls):
    if cls is None:
        return "text"
    t = str(cls).strip().lower()
    if t in TYPE_MAP:
        return TYPE_MAP[t]
    # 子串兜底
    for k, v in TYPE_MAP.items():
        if k in t:
            return v
    return t


def _strip_env(s):
    """去掉 \\begin{class}...\\end{class} 包装, 返回 (inner_text, env_name)。"""
    if s is None:
        return "", None
    s = str(s)
    m = ENV_RE.search(s)
    if m:
        return m.group(2).strip(), m.group(1)
    return s.strip(), None


def _bbox_to_points(bbox, page_size):
    """把 [x0,y0,x1,y1] 或 {x1,x2,y1,y2} 归一化坐标换算成点坐标。
    page_size=[W,H] 给定时, 若坐标值都在 [0,2] 内则视为归一化坐标乘页宽高。"""
    if bbox is None:
        return None
    if isinstance(bbox, dict):
        # Uni-Parser 约定: x1=左, x2=右, y1=上, y2=下
        if "x2" in bbox and ("x1" in bbox or "y1" in bbox):
            x0 = bbox.get("x1", bbox.get("x0"))
            y0 = bbox.get("y1", bbox.get("y0"))
            x1 = bbox.get("x2", bbox.get("x1"))
            y1 = bbox.get("y2", bbox.get("y1"))
        else:
            x0 = _pick(bbox, "x0", "left", "l", "x")
            y0 = _pick(bbox, "y0", "top", "t", "y")
            x1 = _pick(bbox, "x1", "right", "r", "x2")
            y1 = _pick(bbox, "y1", "bottom", "b", "y2")
        if x0 is None or y0 is None or x1 is None or y1 is None:
            return None
        vals = [_num(x0), _num(y0), _num(x1), _num(y1)]
    elif isinstance(bbox, (list, tuple)):
        vals = [_num(x) for x in bbox]
        if len(vals) < 4:
            return None
        vals = vals[:4]
    else:
        return None
    if vals[2] <= vals[0]:
        vals[2] = vals[0] + 0.01
    if vals[3] <= vals[1]:
        vals[3] = vals[1] + 0.01
    if page_size and all(0 <= v <= 2.0 for v in vals) and max(vals) <= 1.5:
        W = _num(page_size[0], 0) if isinstance(page_size, (list, tuple)) else _num(page_size, 0)
        H = _num(page_size[1], 0) if isinstance(page_size, (list, tuple)) and len(page_size) > 1 else W
        if W > 0 and H > 0:
            return [round(vals[0] * W, 1), round(vals[1] * H, 1), round(vals[2] * W, 1), round(vals[3] * H, 1)]
    # 未换算(无 page_size 或已是点数): 保留足够精度, 归一化坐标不能四舍五入到 0.1
    return [round(v, 4) for v in vals]


def _page_shift(pages_seen):
    """判断页码是否 0-based 并返回偏移量。"""
    if not pages_seen:
        return 0
    return 1 if min(pages_seen) == 0 else 0


def _emit_from_block(blk, default_page, page_shift, page_size, blocks, idx_counter):
    """从单个上游块归一化成一条规范块。"""
    cls = _pick(blk, "type", "class", "category", "kind", "label", "block_type")
    ctype = _map_type(cls)

    # 文字: 优先 text / str / string / value
    raw_text = _pick(blk, "text", "str", "string", "value")
    if raw_text is None or (isinstance(raw_text, str) and not raw_text.strip()):
        kids = _pick(blk, "contents", "items", "children", "lines", "words", "spans")
        if isinstance(kids, list) and kids and all(isinstance(k, str) for k in kids):
            raw_text = "\n".join(kids)
    if raw_text is None or (isinstance(raw_text, str) and not raw_text.strip()):
        # 公式块: 文字可能为空, 内容在 latex_repr
        latex_only = _pick(blk, "latex_repr", "latex", "formula", "tex")
        if latex_only is not None:
            raw_text = str(latex_only)
    if raw_text is None:
        return None
    raw_text = str(raw_text)

    # 处理 \begin{...} 包装
    inner, env = _strip_env(raw_text)
    text = inner if inner else raw_text.strip()

    # 公式: 从 latex_repr 或 str 内的 LaTeX 取
    latex = _pick(blk, "latex_repr", "latex", "formula", "tex")
    if ctype == "equation" and not latex:
        if env in ("equation", "align", "align*", "equation*", "gather", "displaymath"):
            latex = text
        elif "\\begin{equation}" in raw_text:
            m = ENV_RE.search(raw_text)
            if m and m.group(1) == "equation":
                latex = m.group(2).strip()
    # 表格: 从 str 内的 Markdown 表格或 structure HTML 取
    markdown_table = None
    table_html = None
    table_contents = None
    if ctype == "table":
        if "|" in text and "-" in text:
            markdown_table = text
        table_html = _pick(blk, "structure")
        table_contents = _pick(blk, "contents")

    page0 = _pick(blk, "page", "page_number", "pageIndex", "page_idx", "page_num")
    page = int(_num(page0, default_page)) if page0 is not None else default_page
    page = page + page_shift

    # 坐标
    bbox_raw = _pick(blk, "bbox", "float_xyxy", "box", "rect", "coordinates", "coord", "bounds", "position")
    ps = page_size
    if ps is None:
        ps = _pick(blk, "page_size", "size", "pagesize")
    bbox = _bbox_to_points(bbox_raw, ps)

    blk_id = _pick(blk, "id", "block_id", "uid")
    if not blk_id:
        blk_id = "p%d-b%d" % (page, idx_counter["n"])
    idx_counter["n"] += 1

    order = _pick(blk, "order", "order_index", "reading_order", "seq", "index")
    conf = _pick(blk, "confidence", "conf", "score")

    out = {
        "id": str(blk_id),
        "text": text,
        "type": ctype,
        "page": page,
        "bbox": bbox,
    }
    if conf is not None:
        out["confidence"] = _num(conf, None)
    if order is not None:
        out["order"] = int(_num(order, -1))
    lvl = _pick(blk, "level", "heading_level", "depth", "hierarchy")
    if lvl is not None:
        out["level"] = int(_num(lvl, 1))
    if latex:
        out["latex"] = latex
    if markdown_table:
        out["markdown_table"] = markdown_table
    if table_html:
        out["table_html"] = table_html
    if table_contents:
        out["table_contents"] = table_contents
    if ps is not None:
        out["page_size"] = [round(_num(ps[0], 0), 1), round(_num(ps[1], 0), 1)] if isinstance(ps, (list, tuple)) and len(ps) > 1 else None
    # 保留原类名便于核对
    out["_raw_class"] = str(cls) if cls is not None else None
    return out


def normalize_blocks(obj):
    """返回 (blocks, meta)。"""
    blocks = []
    idx = {"n": 0}
    if not isinstance(obj, dict):
        return blocks, {"status": "unrecognized", "reason": "top-level not object"}

    # 兼容 {"data": {...}} 包装
    data = obj.get("data") if isinstance(obj.get("data"), dict) else obj

    # 先探测各形态
    pages_dict = _pick(data, "pages_dict", "pagesDict", "page_layouts", "layout")
    objects = _pick(data, "objects", "objs")
    pages = _pick(data, "pages", "page_list")

    # 收集全局页码用于判断 0/1-based
    all_pages = []
    def _collect_pages(x):
        if isinstance(x, dict):
            p = _pick(x, "page", "page_number", "pageIndex")
            if p is not None:
                all_pages.append(int(_num(p, 0)))
        elif isinstance(x, list):
            for i in x:
                _collect_pages(i)
    _collect_pages(pages_dict if pages_dict is not None else (objects if objects is not None else pages))
    page_shift = _page_shift(all_pages)

    # 默认页尺寸(可能来自顶层)
    default_ps = _pick(data, "page_size", "pageSize")

    emitted = False

    # 形态 1: pages_dict = [[block, ...], [block, ...]]
    if pages_dict is not None:
        if isinstance(pages_dict, list):
            for i, pg in enumerate(pages_dict):
                if isinstance(pg, list):
                    for blk in pg:
                        b = _emit_from_block(blk, i, page_shift, default_ps, blocks, idx)
                        if b:
                            blocks.append(b)
                elif isinstance(pg, dict):
                    b = _emit_from_block(pg, i, page_shift, default_ps, blocks, idx)
                    if b:
                        blocks.append(b)
            emitted = bool(blocks)
            if emitted:
                return blocks, {"status": "ok", "shape": "pages_dict", "page_shift": page_shift}

    # 形态 2: objects = [block, ...]
    if objects is not None:
        if isinstance(objects, list):
            for blk in objects:
                b = _emit_from_block(blk, 1, page_shift, default_ps, blocks, idx)
                if b:
                    blocks.append(b)
            emitted = bool(blocks)
            if emitted:
                return blocks, {"status": "ok", "shape": "objects", "page_shift": page_shift}

    # 形态 3: 传统 pages[].blocks / pages[].content
    if pages is not None and isinstance(pages, list):
        for i, pg in enumerate(pages, 1):
            if isinstance(pg, dict):
                pg_page = _pick(pg, "page", "page_number", "index", "pageIndex")
                pg_ps = _pick(pg, "page_size", "width") or default_ps
                kids = _pick(pg, "blocks", "items", "content", "lines", "elements", "objects")
                if isinstance(kids, list):
                    for blk in kids:
                        b = _emit_from_block(blk, pg_page if pg_page is not None else i, page_shift, pg_ps, blocks, idx)
                        if b:
                            blocks.append(b)
            elif isinstance(pg, list):
                for blk in pg:
                    b = _emit_from_block(blk, i, page_shift, default_ps, blocks, idx)
                    if b:
                        blocks.append(b)
        emitted = bool(blocks)
        if emitted:
            return blocks, {"status": "ok", "shape": "pages", "page_shift": page_shift}

    # 形态 4: 顶层直接是块列表
    direct = _pick(data, "blocks", "items", "lines", "elements", "results")
    if isinstance(direct, list):
        for blk in direct:
            b = _emit_from_block(blk, 1, page_shift, default_ps, blocks, idx)
            if b:
                blocks.append(b)
        emitted = bool(blocks)
        if emitted:
            return blocks, {"status": "ok", "shape": "list", "page_shift": page_shift}

    return blocks, {"status": "unrecognized", "reason": "no pages_dict/objects/pages/blocks found"}


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(2)
    src, dst = sys.argv[1], sys.argv[2]
    if not os.path.exists(src):
        print("错误: 输入不存在: %s" % src)
        sys.exit(1)
    with open(src, "r", encoding="utf-8") as f:
        obj = json.load(f)
    if isinstance(obj, list):
        blocks, meta = normalize_blocks({"blocks": obj})
    else:
        blocks, meta = normalize_blocks(obj)
    meta.setdefault("source", src)
    meta.setdefault("block_count", len(blocks))
    out = {"meta": meta, "blocks": blocks}
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print("归一化完成: %d 块 -> %s (shape=%s)" % (len(blocks), dst, meta.get("shape", "?")))
    if meta.get("status") != "ok":
        print("警告: %s" % meta.get("reason"))


if __name__ == "__main__":
    main()
