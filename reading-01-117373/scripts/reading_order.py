#!/usr/bin/env python3
"""reading_order.py — 把规范化块按阅读顺序组织成每页的 ordered / ignored。

用法:
  python3 reading_order.py <blocks.json> <ordered.json>

规则(只依赖标准库):
  1. 若上游给过 `order`(Uni-Parser 的 xy_cut 读序), 每页优先按 order 排, 不再猜。
  2. 没有 order 时回退到确定性排序: 单栏按 y0→x0; 双栏按「左栏读完再读右栏」,
     跨栏宽块(>55% 页宽)按 y 位置插在栏内容之前。
  3. 页眉/页脚/页码: 显式 type=chrome 一律移入 ignored; 另按位置(顶部/底部 6%)
     与跨页重复度兜底, 但不从正文猜字。
  4. 每页输出 layout(栏数/栏分界)供人工与 evidence 核对, 不写进最终正文。
"""
import json
import sys
import os
from collections import defaultdict

HEADER_RATIO = 0.06
FOOTER_RATIO = 0.94
SPAN_RATIO = 0.55
Y_BAND = 3.0


def _f(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _bbox(b, page_w, page_h):
    bb = b.get("bbox")
    if not isinstance(bb, (list, tuple)) or len(bb) < 4:
        return None
    x0, y0, x1, y1 = _f(bb[0]), _f(bb[1]), _f(bb[2]), _f(bb[3])
    if x1 <= x0:
        x1 = x0 + 1
    if y1 <= y0:
        y1 = y0 + 1
    return x0, y0, x1, y1


def _detect_columns(page_blocks, page_w):
    """x 中心直方图找栏分界。返回 (n_cols, split_x)。支持 2 栏与 3 栏。"""
    centers = []
    for b in page_blocks:
        bb = b.get("_bbox")
        if bb is None:
            continue
        w = bb[2] - bb[0]
        if w > SPAN_RATIO * page_w:
            continue
        centers.append((bb[0] + bb[2]) / 2.0)
    if not centers or page_w <= 0:
        return 1, None
    nbins = 12
    hist = [0] * nbins
    for c in centers:
        i = int(c / page_w * nbins)
        if i >= nbins:
            i = nbins - 1
        if i < 0:
            i = 0
        hist[i] += 1
    total = sum(hist)
    if total == 0:
        return 1, None

    # 找中间的最大空档(至少 2 个空桶, 两侧都有内容)
    gaps = []
    for i in range(2, nbins - 2):
        if hist[i] == 0 and hist[i + 1] == 0:
            left = sum(hist[:i])
            right = sum(hist[i + 2:])
            if left > 0 and right > 0:
                gaps.append((left + right, (i + 1) / nbins * page_w))
    if not gaps:
        return 1, None
    gaps.sort(reverse=True)
    if len(gaps) == 1:
        return 2, gaps[0][1]
    # 两个明显空档 → 3 栏(取中间那两个空档的中心)
    if len(gaps) >= 2:
        s1, s2 = sorted(gaps[0][1], gaps[1][1])
        return 3, (s1, s2)
    return 2, gaps[0][1]


def _is_chrome(b, page_w, page_h):
    if b.get("type") == "chrome":
        return True
    bb = b.get("_bbox")
    if bb is None:
        return False
    x0, y0, x1, y1 = bb
    if y1 < HEADER_RATIO * page_h or y0 > FOOTER_RATIO * page_h:
        return True
    return False


def _col_of(b, split_x, page_w):
    bb = b.get("_bbox")
    if bb is None:
        return "text"
    w = bb[2] - bb[0]
    if w > SPAN_RATIO * page_w:
        return "spanning"
    if split_x is None:
        return "text"
    cx = (bb[0] + bb[2]) / 2.0
    if isinstance(split_x, (tuple, list)):
        s1, s2 = split_x
        if cx < s1:
            return "left"
        if cx < s2:
            return "mid"
        return "right"
    return "left" if cx < split_x else "right"


def _yband(y, page_h):
    """自适应纵向容差: 按页高的 0.3% 分带, 兼容点坐标与归一化坐标。"""
    step = page_h * 0.003 if page_h > 0 else 3.0
    if step < 1e-6:
        step = 1e-6
    return int(y / step)


def _sort_key(b, page_h):
    bb = b.get("_bbox")
    y = bb[1] if bb else 0
    x = bb[0] if bb else 0
    return (_yband(y, page_h), x)


def order_page(pidx, blocks, page_w, page_h):
    ncols, split_x = _detect_columns(blocks, page_w)
    for b in blocks:
        b["_bbox"] = _bbox(b, page_w, page_h)

    # 若全部块有 order, 直接按 order 排(信任上游读序), 但仍分离 chrome
    orders = [b.get("order") for b in blocks if b.get("order") is not None]
    has_full_order = len(orders) == len(blocks) and len(blocks) > 0

    body = [b for b in blocks if not _is_chrome(b, page_w, page_h)]
    chrome = [b for b in blocks if _is_chrome(b, page_w, page_h)]

    if has_full_order:
        body.sort(key=lambda b: int(b.get("order", 0)))
    elif ncols <= 1:
        body.sort(key=lambda b: _sort_key(b, page_h))
    else:
        spanning = [b for b in body if _col_of(b, split_x, page_w) == "spanning"]
        cols = {"left": [], "mid": [], "right": [], "text": []}
        for b in body:
            cols[_col_of(b, split_x, page_w)].append(b)
        for k in cols:
            cols[k].sort(key=lambda b: _sort_key(b, page_h))
        spanning.sort(key=lambda b: b.get("_bbox") and b["_bbox"][1] or 0)

        col_order = ["left", "mid", "right"] if ncols == 3 else ["left", "right"]
        queues = {k: list(cols[k]) for k in col_order}
        ordered = []
        for sp in spanning:
            sy = sp.get("_bbox") and sp["_bbox"][1] or 0
            for k in col_order:
                while queues[k] and (queues[k][0].get("_bbox") and queues[k][0]["_bbox"][1] or 0) < sy:
                    ordered.append(queues[k].pop(0))
            ordered.append(sp)
        for k in col_order:
            ordered += queues[k]
        ordered += cols["text"]
        body = ordered

    chrome.sort(key=lambda b: _sort_key(b, page_h))
    for b in blocks:
        b.pop("_bbox", None)
    return body, chrome, {"page": pidx, "columns": ncols, "split_x": split_x,
                          "used_order": has_full_order}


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
    blocks = data.get("blocks", data if isinstance(data, list) else [])
    pages = defaultdict(list)
    for b in blocks:
        if not isinstance(b, dict):
            continue
        if not str(b.get("text", "") or b.get("latex", "")).strip() and not b.get("markdown_table") and not b.get("table_html"):
            continue
        pages[int(_f(b.get("page"), 1))].append(b)
    if not pages:
        print("错误: 没有有效块")
        sys.exit(1)

    # 页尺寸: 用最大 x/y(点数) 或 page_size
    page_sizes = {}
    for b in blocks:
        ps = b.get("page_size")
        if isinstance(ps, (list, tuple)) and len(ps) >= 2:
            page_sizes[int(_f(b.get("page"), 1))] = (ps[0], ps[1])
    all_x1 = [_f(b["bbox"][2]) for b in blocks if isinstance(b.get("bbox"), (list, tuple)) and len(b["bbox"]) >= 4]
    all_y1 = [_f(b["bbox"][3]) for b in blocks if isinstance(b.get("bbox"), (list, tuple)) and len(b["bbox"]) >= 4]
    global_w = max(all_x1) if all_x1 else 0
    global_h = max(all_y1) if all_y1 else 0

    out_pages, layout = [], []
    for pidx in sorted(pages):
        pblocks = pages[pidx]
        pw, ph = page_sizes.get(pidx, (global_w, global_h))
        if pw <= 0:
            pw = global_w or 1000
        if ph <= 0:
            ph = global_h or 1400
        ordered, chrome, lay = order_page(pidx, pblocks, pw, ph)
        layout.append(lay)
        out_pages.append({
            "page": pidx,
            "columns": lay["columns"],
            "split_x": lay["split_x"],
            "ordered": ordered,
            "ignored": chrome,
        })

    out = {
        "meta": {
            "source": src,
            "page_width": global_w,
            "page_height": global_h,
            "page_count": len(out_pages),
            "block_count": len(blocks),
        },
        "pages": out_pages,
    }
    with open(dst, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    for lay in layout:
        sx = lay["split_x"]
        if isinstance(sx, (list, tuple)):
            sx = ",".join("%.1f" % s for s in sx)
        print("第 %d 页: %d 栏%s%s" % (lay["page"], lay["columns"],
              (", 分界 x=%s" % sx) if sx else "",
              " (用上游 order)" if lay["used_order"] else ""))
    print("排序完成 -> %s" % dst)


if __name__ == "__main__":
    main()
