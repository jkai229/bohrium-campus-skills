"""Identify vector envelopes by matching a printed email legend to the article byline."""
import re
import unicodedata


EMAIL_LABEL = re.compile(r"^\s*(?:e[\s\-‐‑–]?mails?\b|electronic\s+mail\b)", re.I)
EMAIL = re.compile(r"[\w.+%'-]+@[\w.-]+\.[^\W\d_]{2,}", re.I)


def _letters(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalpha())


def _box(obj):
    return obj["x0"], obj["top"], obj["x1"], obj["bottom"]


def _local_box(obj, ox, oy):
    return [round(v-offset, 2) for v, offset in zip(_box(obj), (ox, oy, ox, oy))]


def _legends(blocks):
    """Include labels split by PDF links as long as the address immediately follows on the line."""
    address_blocks = [b for b in blocks if EMAIL.match(b.get("text", "").lstrip())]
    for block in blocks:
        text = block.get("text", "")
        if EMAIL.match(text.lstrip()):
            yield block, [block["id"]]
        elif EMAIL_LABEL.match(text):
            if EMAIL.search(text):
                yield block, [block["id"]]
                continue
            x0, y0, x1, y1 = block["bbox"]
            height = y1-y0
            for address in address_blocks:
                left, top, _, bottom = address["bbox"]
                if (-.08*height <= left-x1 <= height and
                        abs((top+bottom-y0-y1)/2) <= .45*height):
                    yield block, [block["id"], address["id"]]
                    break


def _glyph_names(page, authors, blocks, ox, oy):
    """Locate each printed name within its sourced blocks, including shared bylines."""
    chars = page.chars
    blocks_by_id = {b["id"]: b for b in blocks}
    runs = {}
    names = []
    for author in authors:
        name = _letters(author["name"])
        if not name:
            continue
        for bid in author.get("block_ids", []):
            if bid not in blocks_by_id:
                continue
            if bid not in runs:
                x0, y0, x1, y1 = blocks_by_id[bid]["bbox"]
                glyphs = sorted((c for c in chars
                                 if x0+ox-.2 <= (c["x0"]+c["x1"])/2 <= x1+ox+.2
                                 and y0+oy-.2 <= (c["top"]+c["bottom"])/2 <= y1+oy+.2),
                                key=lambda c: c["x0"])
                letters = [(letter, c) for c in glyphs for letter in _letters(c["text"])]
                runs[bid] = "".join(letter for letter, _ in letters), letters
            text, letters = runs[bid]
            start = text.find(name)
            if start < 0 or text.find(name, start+1) >= 0:
                continue
            glyphs = [c for _, c in letters[start:start+len(name)]]
            box = (min(c["x0"] for c in glyphs), min(c["top"] for c in glyphs),
                   max(c["x1"] for c in glyphs), max(c["bottom"] for c in glyphs))
            names.append((author, bid, box))
    return names


def _signature(frame, nearby):
    """Capture the complete normalized paths and require a rectangular frame and V flap."""
    x0, y0, x1, y1 = _box(frame)
    w, h = x1-x0, y1-y0
    corners = set()
    flaps = [[], []]
    shapes = []
    for obj in nearby:
        a, b, c, d = _box(obj)
        if a < x0-.06*w or b < y0-.06*h or c > x1+.06*w or d > y1+.06*h:
            continue
        commands, values = [], []
        previous = None
        for cmd, *raw in obj.get("path", ()):
            points = [((px-x0)/w, (py-y0)/h) for px, py in raw]
            commands.append((cmd, len(points)))
            values.extend(v for pt in points for v in pt)
            if obj is frame:
                corners.update((u > .5, v > .5) for u, v in points
                               if (u < .22 or u > .78) and (v < .22 or v > .78))
            if cmd == "l" and previous and points:
                top, bottom = sorted([previous, points[-1]], key=lambda p: p[1])
                if top[1] <= .40 and .30 <= bottom[0] <= .70 and .33 <= bottom[1] <= .88:
                    if top[0] <= .28 and bottom[0]-top[0] > .19:
                        flaps[0].append(bottom)
                    if top[0] >= .72 and top[0]-bottom[0] > .19:
                        flaps[1].append(bottom)
            previous = points[-1] if points else None
        if commands:
            shapes.append((obj["object_type"], tuple(commands), tuple(values)))
    if len(corners) != 4 or not any(abs(a-c) < .13 and abs(b-d) < .13
                                   for a, b in flaps[0] for c, d in flaps[1]):
        return None
    return sorted(shapes)


def _match(first, second):
    return len(first) == len(second) and all(
        a[:2] == b[:2] and all(abs(x-y) <= .035 for x, y in zip(a[2], b[2]))
        for a, b in zip(first, second))


def _owner(frame, names):
    x0, y0, x1, y1 = _box(frame)
    cy = (y0+y1)/2
    choices = []
    for author, bid, (left, top, right, bottom) in names:
        em = bottom-top
        if (abs(cy-(top+bottom)/2) <= .65*em and -.12*em <= x0-right <= 3.1*em
                and x1-x0 <= 1.9*em):
            choices.append((x0-right, author, bid))
        # A mark inside a printed name cannot belong to a preceding author.
        if top <= cy <= bottom and left+.5 < (x0+x1)/2 < right-.5:
            return None
    choices.sort(key=lambda item: item[0])
    if choices and (len(choices) == 1 or choices[1][0]-choices[0][0] > 1.0):
        return choices[0][1:]
    return None


def find_envelope_marks(path, opening, authors, pdfplumber):
    """Return physical-page evidence for byline envelopes repeated next to a printed email label."""
    if not opening or not authors:
        return []
    labels = list(_legends(opening["blocks"]))
    if not labels:
        return []
    page_no = opening["page"]
    with pdfplumber.open(path, pages=[page_no]) as pdf:
        page = pdf.pages[0]
        ox, oy = page.mediabox[:2]
        names = _glyph_names(page, authors, opening["blocks"], ox, oy)
        if not names:
            return []
        label_boxes = []
        for block, ids in labels:
            x0, y0, _, y1 = block["bbox"]
            label_boxes.append((ids, x0+ox, (y0+y1)/2+oy, y1-y0))
        bands = [(mid-1.5*em, mid+1.5*em) for _, _, mid, em in label_boxes]
        bands.extend((box[1]-(box[3]-box[1]), box[3]+(box[3]-box[1])) for _, _, box in names)
        nearby = [o for o in page.curves+page.rects+page.lines
                  if any(lo <= o["top"] <= hi for lo, hi in bands)]
        frames = [o for o in nearby if o["object_type"] != "line" and o["height"] > 0
                  and 1.05 <= o["width"]/o["height"] <= 2.3]
        templates = []
        for ids, left, mid, em in label_boxes:
            for frame in frames:
                x0, y0, x1, y1 = _box(frame)
                if not (-.12*em <= left-x1 <= .85*em and abs((y0+y1)/2-mid) <= .60*em
                        and .35*em <= y1-y0 <= 1.65*em):
                    continue
                signature = _signature(frame, nearby)
                if signature:
                    templates.append((ids, frame, signature))
        result = []
        if not templates:
            return result
        for frame in frames:
            owner = _owner(frame, names)
            if not owner:
                continue
            signature = _signature(frame, nearby)
            if not signature:
                continue
            author, bid = owner
            for ids, template, ref in templates:
                if frame is template or abs(frame["width"]/frame["height"] -
                                            template["width"]/template["height"]) > .15:
                    continue
                if _match(signature, ref):
                    result.append({"name": author["name"], "page": page_no, "bbox": _local_box(frame, ox, oy),
                                   "block_ids": [bid, *ids], "template_bbox": _local_box(template, ox, oy),
                                   "template_block_id": ids[0], "kind": "vector_envelope_template"})
                    break
        return result
