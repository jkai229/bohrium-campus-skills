"""Recover full-width composite artwork immediately above its own figure caption."""
import re

if __package__:
    from .vector_diagrams import bounds, inside
else:
    from vector_diagrams import bounds, inside


FIG = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*(?:S?\d+)", re.I)
TABLE = re.compile(r"^(?:table|tab\.|表)\s*S?\d+", re.I)
PANEL = re.compile(r"^\(?([a-z])\)?[.)]?$", re.I)


def native_marks(page):
    ox, oy = page.mediabox[:2]
    for kind, objects in (("image", page.images), ("line", page.lines),
                          ("curve", page.curves), ("rect", page.rects)):
        for index, o in enumerate(objects):
            if not (kind == "image" or o.get("stroke") or o.get("fill")):
                continue
            if max(o["width"], o["height"]) < 1:
                continue
            box = [round(v, 2) for v in (o["x0"]-ox, o["top"]-oy, o["x1"]-ox, o["bottom"]-oy)]
            yield {"kind": kind, "index": index, "bbox": box}


def figure_region(caption, blocks, marks, page, tables):
    left, top, right, _ = caption["bbox"]
    size = caption.get("font_size") or 9
    # A single-column caption does not authorize merging graphics across the gutter.
    if right-left < .58*page.width or left > .27*page.width or right < .7*page.width:
        return None
    # A caption line can end well short of the page's outer text margin.
    x0 = max(0, left-2*size)
    x1 = min(page.width, max(right+3*size, page.width-left+size))
    ceiling = 0
    for b in blocks:
        x, y, xx, yy = b["bbox"]
        if xx <= x0 or x >= x1:
            continue
        if b is not caption and b["kind"] == "caption" and FIG.match(b["text"]) and abs(y-top) < 2.5*size:
            return None
        if yy >= top:
            continue
        text = b["text"]
        is_paragraph = len(text.split()) >= 8 and (b.get("font_size") or 0) >= .94*size
        if b["kind"] in {"caption", "title", "author", "affiliation", "header"} or is_paragraph or TABLE.match(text):
            ceiling = max(ceiling, yy)
    # Journal banners, top rules and column-spanning separators delimit artwork.
    for m in marks:
        x, y, xx, yy = m["bbox"]
        if (m["kind"] != "image" and xx-x >= .75*page.width and yy < top and
                (yy-y <= 1.5 or (y < .10*page.height and yy-y < 4*size))):
            ceiling = max(ceiling, yy)
    if top-ceiling < 6*size:
        return None
    band = [x0, ceiling+.2, x1, top-.2]
    in_band = [m for m in marks if inside(m["bbox"], band, 0)]
    labels = [b for b in blocks if b["text"] and inside(b["bbox"], band, 0)]
    # Walk upwards from the caption along rows containing ink. A large clear
    # strip separates an unrelated preceding illustration or column of prose.
    parts = sorted([m["bbox"] for m in in_band]+[b["bbox"] for b in labels],
                   key=lambda b: b[3], reverse=True)
    start = top
    for box in parts:
        if start-box[3] > 2.7*size:
            break
        start = min(start, box[1])
    primitives = [m for m in in_band if m["bbox"][1] >= start]
    labels = [b for b in labels if b["bbox"][1] >= start]
    if not primitives:
        return None
    images = [m["bbox"] for m in primitives if m["kind"] == "image"]
    # Several small inline symbols or a single bitmap alongside an unrelated
    # label are insufficient. Accept separated raster panels, or independently
    # lettered native-vector panels whose caption discusses those panels.
    substantial = [box for box in images if min(box[2]-box[0], box[3]-box[1]) >= 2*size]
    raster_panels = any(not inside(a, b) and not inside(b, a) and
                        max(abs(a[0]-b[0]), abs(a[1]-b[1])) > 4*size
                        for i, a in enumerate(substantial) for b in substantial[i+1:])
    letters = {match[1].lower() for b in labels if (match := PANEL.fullmatch(b["text"].strip()))}
    if not raster_panels and not ({"a", "b"} <= letters and
                                  re.search(r"(?:^|[\s.(])a\s*[,.)]", caption["text"], re.I)):
        return None
    # Require drawing evidence spread across both sides, beyond a single
    # cropped image, in the same band as the caption.
    boxes = [m["bbox"] for m in primitives]
    graphic = bounds(boxes)
    region = bounds([graphic]+[b["bbox"] for b in labels])
    if (graphic[2]-graphic[0] < .58*page.width or graphic[3]-graphic[1] < 5*size or
            not 0 < top-region[3] <= 2.7*size or
            any(inside(region, old, size) for old in images) or
            any(t.get("method") and inside(t["bbox"], region, size) for t in tables)):
        return None
    # Existing anchored vector diagrams carry more specific graph topology.
    members = [b for b in blocks if inside(b["bbox"], region, .02) and
               (b["text"] or b["kind"] == "image")]
    if any(b.get("vector_evidence") or b["kind"] == "caption" for b in members):
        return None
    return {"method": "captioned_panel_region", "caption_block_id": caption["id"],
            "bbox": region, "member_block_ids": [b["id"] for b in members], "components": primitives}


def add_panel_artwork(page, parsed, tables):
    blocks = parsed["blocks"]
    captions = [b for b in blocks if b["kind"] == "caption" and FIG.match(b["text"])
                and b["bbox"][2]-b["bbox"][0] >= .58*page.width]
    if not captions:
        return
    marks = list(native_marks(page))
    for i, caption in enumerate(captions, 1):
        art = figure_region(caption, blocks, marks, page, tables)
        if not art:
            continue
        members = set(art["member_block_ids"])
        at = next((i for i, b in enumerate(blocks) if b["id"] in members), blocks.index(caption))
        blocks.insert(at, {"id": f"p{parsed['page']}-art{i}", "page": parsed["page"],
                           "kind": "image", "text": "", "column": "full",
                           "bbox": art["bbox"], "vector_evidence": art})
        recover_split_labels(page, blocks, tables, art)


def recover_split_labels(page, blocks, tables, art):
    """A diagram edge can cut one printed word across two apparent table cells."""
    ox, oy = page.mediabox[:2]
    for grid in tables[:]:
        if (grid.get("method") or len(grid["rows"]) != 1 or len(grid["rows"][0]) < 2
                or not inside(grid["bbox"], art["bbox"], 0)):
            continue
        linked = [b for b in blocks if b.get("table_id") == grid["id"]]
        if len(linked) != 1 or linked[0]["kind"] != "table":
            continue
        bbox = tuple(v+offset for v, offset in zip(grid["bbox"], (ox, oy, ox, oy)))
        crop = page.crop(bbox)
        words = {w["text"] for w in crop.extract_words()}
        cells = [(c or "").splitlines() for c in grid["rows"][0]]
        cut_word = any(a.isalpha() and b.isalpha() and a+b in words
                       for left, right in zip(cells, cells[1:]) for a, b in zip(left, right))
        if cut_word:
            block = linked[0]
            block.pop("table_id")
            block.update(kind="figure_label", text=crop.extract_text() or "")
            art["member_block_ids"].append(block["id"])
            art.setdefault("reclassified_grids", []).append({"id": grid["id"], "bbox": grid["bbox"],
                                                            "rows": grid["rows"], "block_id": block["id"]})
            tables.remove(grid)
