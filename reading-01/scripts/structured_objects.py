"""Index objects from the layout evidence, retaining physical-page coordinates in PDF points."""
from collections import defaultdict
import re
from statistics import median

if __package__:
    from .three_line_tables import TABLE_LABEL
else:
    from three_line_tables import TABLE_LABEL


FIGURE_LABEL = re.compile(r"^(?P<kind>fig(?:ure)?\.?|图)\s*(?P<number>S?\d+(?:[.-]\d+)*[a-z]?)\b", re.I)
NUMBER = re.compile(r"\(([A-Za-z]?\d+(?:[.-]\d+)*[a-z]?)\)\s*$")
INLINE_NUMBER = re.compile(r"(?<=\s)" + NUMBER.pattern)
RELATION = re.compile(r"[=≈≃≡≠≤≥⇄⇌⇋⇔↔→⇒∑∫√]")
MATH_SYMBOL = re.compile(r"[=≈≃≡≠≤≥⇄⇌⇋⇔↔→⇒∑∫√×+/−∕∆Δ𝜂∏\[\]^]")
WORDS = re.compile(r"[A-Za-z]{3,}")
PROSE = re.compile(r"\b(?:the|this|these|using|used|shown|where|which|indicate[sd]?|corresponds?|therefore|however|because)\b", re.I)
BAD_GLYPH = re.compile(r"\(cid:\s*\d+\)|\ufffd|[\x00-\x08\x0b\x0c\x0e-\x1f]", re.I)


def source(page, blocks, bbox=None):
    if bbox is None and blocks:
        boxes = [b["bbox"] for b in blocks]
        bbox = [min(b[0] for b in boxes), min(b[1] for b in boxes),
                max(b[2] for b in boxes), max(b[3] for b in boxes)]
    location = {"page": page, "bbox": bbox, "block_ids": [b["id"] for b in blocks]}
    if any(b.get("text_source") == "ocr" for b in blocks):
        location["text_source"] = "ocr"
    return location


def text_of(blocks):
    return " ".join(" ".join(b["text"].split()) for b in blocks).strip()


def caption_groups(blocks):
    groups = []
    group = []
    for b in blocks:
        if b.get("kind") == "caption":
            if (TABLE_LABEL.match(b["text"]) and not b.get("table_reference")) or FIGURE_LABEL.match(b["text"]):
                group = [b]
                groups.append(group)
            elif group:
                group.append(b)
        else:
            group = []
    return groups


def image_distance(image, caption, width):
    x, y, xx, yy = image["bbox"]
    a, b, aa, bb = caption
    overlap = min(xx, aa) - max(x, a)
    if overlap >= .35 * min(xx-x, aa-a):
        gap = max(y-bb, b-yy)
        if -3 <= gap <= 38:
            return max(gap, 0), "vertical"
    gap = max(x-aa, a-xx)
    if 0 <= gap <= .1*width and abs(b-y) <= 18 and yy >= bb:
        return gap, "side"
    return None


def side_caption(group, blocks, image):
    """A sidebar caption can span several lines beside the top of its picture."""
    x0, _, x1, bottom = image["bbox"]
    bx = group[0]["bbox"][0]
    size = group[0].get("font_size") or 9
    on_left = bx < x0
    end = group[-1]["bbox"][3]
    for b in blocks:
        a, top, aa, bb = b["bbox"]
        if top < end-1 or bb > bottom or (aa > x0+1 if on_left else a < x1-1):
            continue
        if (top-end > .75*size or abs(a-bx) > size or b["kind"] != "text"
                or abs(b.get("font_size", size)-size) > .12*size):
            break
        group.append(b)
        end = bb


def visual_objects(page, grids):
    n, blocks = page["page"], page.get("blocks", [])
    groups = caption_groups(blocks)
    images = [b for b in blocks if b["kind"] == "image"]
    panels = {b["vector_evidence"]["caption_block_id"]: b for b in images
              if b.get("vector_evidence", {}).get("method") == "captioned_panel_region"}
    panel_ids = {b["id"] for b in panels.values()}
    panel_members = {bid for b in panels.values() for bid in b["vector_evidence"]["member_block_ids"]}
    matched = set()
    excluded = set()
    figures, tables = [], []
    grids_by_id = {t["id"]: t for t in grids}
    for t in grids:
        evidence = [b for b in blocks if b.get("table_id") == t["id"] and b["kind"] == "table"]
        tables.append({"id": t["id"], "number": None, "status": "grid_candidate",
                       "rows": t["rows"], "source": source(n, evidence, t["bbox"]),
                       "caption_text": None, "caption_source": None})
        if "cell_bboxes" in t:
            tables[-1].update(method=t["method"], cell_bboxes=t["cell_bboxes"])
        if t.get("footnotes"):
            tables[-1]["footnotes"] = t["footnotes"]
        affected = [{"row": row_no, "column": col_no, "reason": "unmapped_glyphs"} for row_no, row in enumerate(t["rows"], 1)
                    for col_no, cell in enumerate(row, 1) if cell and BAD_GLYPH.search(str(cell))]
        review = list(t.get("cells_to_review", [])) + affected
        if review:
            tables[-1].update(text_quality="unmapped_glyphs" if affected else "stacked_text", cells_to_review=review)
        excluded.update(b["id"] for b in evidence)
    tables_by_id = {t["id"]: t for t in tables}
    for group in groups:
        first = group[0]
        label = TABLE_LABEL.match(first["text"]) or FIGURE_LABEL.match(first["text"])
        number = label["number"]
        area = source(n, group)["bbox"]
        if label["kind"].casefold().startswith(("tab", "表")):
            table = tables_by_id.get(first.get("table_id"))
            if table is None:
                table = {"id": f"table-caption-{first['id']}", "number": number,
                         "status": "caption_only", "rows": None, "source": source(n, [])}
                tables.append(table)
            else:
                table["status"] = "captioned_grid"
                table["number"] = number
            table.update(caption_text=text_of(group), caption_source=source(n, group))
        else:
            choices = []
            for b in images:
                if b["id"] in matched or b["id"] in panel_members or b["id"] in panel_ids:
                    continue
                fit = image_distance(b, area, page["width"])
                if fit is not None:
                    choices.append((fit[0], fit[1], b))
            choices.sort(key=lambda item: item[0])
            # Equally plausible panel images do not establish a unique figure box.
            evidence = []
            if first["id"] in panels:
                image = panels[first["id"]]
                evidence = [image]
                matched.add(image["id"])
                members = image["vector_evidence"]["member_block_ids"]
                matched.update(members)
                excluded.update(members)
            elif choices and (len(choices) == 1 or choices[1][0]-choices[0][0] > 3):
                _, layout, image = choices[0]
                matched.add(image["id"])
                evidence = [image]
                if layout == "side":
                    side_caption(group, blocks, image)
            fig_id = f"fig-{first['id']}"
            figures.append({"id": fig_id, "kind": "numbered_figure", "number": number,
                            "status": "image_and_caption" if evidence else "caption_only",
                            "source": source(n, evidence), "caption_text": text_of(group),
                            "caption_source": source(n, group)})
            if evidence and image.get("vector_evidence"):
                art = image["vector_evidence"]
                kinds = {"raster_vector_cluster": "mixed_artwork", "captioned_panel_region": "multi_panel_artwork"}
                figures[-1].update(asset_type=kinds.get(art["method"], "vector_diagram"), vector_evidence=art)
            if not evidence:
                figures[-1]["localization_reason"] = "no_unique_adjacent_graphic"
            # A ruled panel plot can look like a table to a grid detector. Surface the
            # competing figure evidence without presenting its extracted cells as data.
            for table in tables:
                if table["status"] != "grid_candidate":
                    continue
                fit = image_distance(grids_by_id[table["id"]], area, page["width"])
                if fit and fit[1] == "vertical":
                    table.update(status="possible_figure_grid", related_figure_id=fig_id)
        excluded.update(b["id"] for b in group)
    for image in images:
        excluded.add(image["id"])
        if image["id"] in matched:
            continue
        figures.append({"id": f"img-{image['id']}", "kind": "unclassified_image",
                        "number": None, "status": "embedded_image", "source": source(n, [image]),
                        "caption_text": None, "caption_source": None})
        if image.get("vector_evidence"):
            art = image["vector_evidence"]
            kind = "mixed_artwork" if art["method"] == "raster_vector_cluster" else "vector_diagram"
            figures[-1].update(status=f"unmatched_{kind}", asset_type=kind, vector_evidence=art)
    return tables, figures, excluded


def math_fragment(b):
    text = b["text"].strip()
    if b["kind"] not in ("text", "equation_candidate", "heading", "numeric_label") or not text:
        return False
    # A comma-separated vector can be split from its equals sign in the PDF.
    # Do not let its interior elements cut a display into separate equations.
    vector = re.fullmatch(r"\s*[\[(]?\s*(?:[^\W\d_][\d₀-₉]*|…|⋯)"
                          r"(?:\s*[,，]\s*(?:[^\W\d_][\d₀-₉]*|…|⋯))+\s*[)\]]?", text)
    if (PROSE.search(text) or (not vector and re.search(r"[。；，：]|[;,!?]\s|[a-z]{3,}\.$", text))
            or re.search(r"\b(?:eq(?:uation)?s?|fig(?:ure)?s?)\.?\s*\d", text, re.I)):
        return False
    if len(re.findall(r"[\u4e00-\u9fff]", text)) >= 7:
        return False
    words = WORDS.findall(text)
    return len(words) < 4 or (len(words) < 8 and bool(MATH_SYMBOL.search(text)))


def math_groups(blocks, font):
    """Group compact physical fragments within a column; prose lines delimit groups."""
    groups, group = [], []
    bottom = -1
    for b in sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0])):
        if not math_fragment(b):
            group = []
            continue
        if not group or b["bbox"][1] > bottom + .65*font:
            group = []
            groups.append(group)
            bottom = b["bbox"][3]
        group.append(b)
        bottom = max(bottom, b["bbox"][3])
    return groups


def split_numbered_displays(group, labels, font):
    """Use aligned printed numbers to find boundaries inside a close-packed math group."""
    x0 = min(b["bbox"][0] for b in group)
    top = min(b["bbox"][1] for b in group)
    right = max(b["bbox"][2] for b in group)
    bottom = max(b["bbox"][3] for b in group)
    anchors = []
    for b in labels:
        left, y0, _, y1 = b["bbox"]
        mid = (y0 + y1) / 2
        if top - .5 * font <= mid <= bottom + .5 * font and left >= right - .5 * font and left > x0 + 2 * font:
            anchors.append(mid)
    for b in group:
        if INLINE_NUMBER.search(b["text"].strip()) and RELATION.search(b["text"]):
            anchors.append((b["bbox"][1] + b["bbox"][3]) / 2)
    anchors.sort()
    if len(anchors) < 2:
        return [group]

    # Prefer a real ink-free gap between two numbers to an arbitrary midpoint.
    bands = []
    for b in sorted(group, key=lambda b: b["bbox"][1]):
        y0, y1 = b["bbox"][1::2]
        if bands and y0 <= bands[-1][1]:
            bands[-1][1] = max(bands[-1][1], y1)
        else:
            bands.append([y0, y1])
    cuts = []
    for first, second in zip(anchors, anchors[1:]):
        if second - first < .8 * font:
            continue
        halfway = (first + second) / 2
        gaps = [((hi + lo) / 2, lo - hi) for (_, hi), (lo, _) in zip(bands, bands[1:])
                if first < (hi + lo) / 2 < second]
        cut = max(gaps, key=lambda g: (g[1], -abs(g[0] - halfway)))[0] if gaps else halfway
        cuts.append(cut)
    pieces = [[] for _ in range(len(cuts) + 1)]
    for b in group:
        center = (b["bbox"][1] + b["bbox"][3]) / 2
        pieces[sum(cut < center for cut in cuts)].append(b)
    # Parenthesised labels on a diagram or inside a matrix are not enough.
    if all(any(RELATION.search(b["text"]) for b in piece) for piece in pieces):
        return pieces
    return [group]


def math_text(parts):
    """Order nearby baselines by x, retain the original boxes for stacked layout."""
    rows = []
    for b in sorted(parts, key=lambda b: (b["bbox"][1]+b["bbox"][3], b["bbox"][0])):
        y = (b["bbox"][1]+b["bbox"][3])/2
        if not rows or y-rows[-1][0] > .45*(b.get("font_size") or 10):
            rows.append((y, []))
        rows[-1][1].append(b)
    return [b for _, row in rows for b in sorted(row, key=lambda q: q["bbox"][0])]


def equations_on_page(page, taken):
    columns = defaultdict(list)
    for b in page.get("blocks", []):
        if b["id"] not in taken:
            columns[b.get("column", "full")].append(b)
    equations = []
    for blocks in columns.values():
        sizes = [b["font_size"] for b in blocks if b.get("font_size")]
        font = median(sizes) if sizes else 10
        labels = [b for b in blocks if NUMBER.fullmatch(b["text"].strip())]
        label_ids = {b["id"] for b in labels}
        clusters = math_groups([b for b in blocks if b["id"] not in label_ids], font)
        groups = [part for group in clusters for part in split_numbered_displays(group, labels, font)]
        # A free-standing label does not demonstrate that it belongs to an equation.
        candidates = []
        for group in groups:
            if not any(RELATION.search(b["text"]) for b in group):
                continue
            # Short formula-like snippets can sit against headings and isolated bits
            # of surrounding prose. Drop plain-word lines at the outside of the cluster.
            while len(group) > 1 and len(WORDS.findall(group[0]["text"])) >= 2 and not MATH_SYMBOL.search(group[0]["text"]):
                group = group[1:]
            while len(group) > 1 and len(WORDS.findall(group[-1]["text"])) >= 2 and not MATH_SYMBOL.search(group[-1]["text"]):
                group = group[:-1]
            candidates.append((group, source(page["page"], group)["bbox"]))
        assigned = {}
        for label in labels:
            lx, ly, _, lbottom = label["bbox"]
            fits = []
            for i, (_, (x, y, _, bottom)) in enumerate(candidates):
                if i not in assigned and lx-x > 2*font and ly <= bottom + 2.5*font and lbottom >= y-.4*font:
                    gap = max(0, ly-bottom, y-lbottom)
                    fits.append((gap, abs((ly+lbottom-y-bottom)/2), i))
            if fits:
                assigned[min(fits)[2]] = label
        for i, (group, _) in enumerate(candidates):
            ordered = math_text(group)
            text = text_of(ordered)
            label = assigned.get(i)
            number = NUMBER.fullmatch(label["text"].strip())[1] if label else None
            trailing = INLINE_NUMBER.search(text)
            if not label and trailing and text[:trailing.start()].strip():
                number = trailing[1]
                text = text[:trailing.start()].strip()
            if not number and (not any(c.isalpha() or c.isdigit() for c in text)
                               or (len(WORDS.findall(text)) >= 4 and PROSE.search(text))):
                continue
            # Repeated numeric ticks on one vertical axis distinguish an in-plot
            # label from an unnumbered display equation in the surrounding prose.
            if not number:
                ticks = [b for b in group if b["kind"] == "numeric_label"]
                if any(sum(b["kind"] == "numeric_label" and abs(b["bbox"][2] - tick["bbox"][2]) < font
                           and abs(b["bbox"][1]-tick["bbox"][1]) < 8*font for b in blocks) >= 3
                       for tick in ticks):
                    continue
            evidence = ordered + ([label] if label else [])
            centers = [(b["bbox"][1]+b["bbox"][3])/2 for b in group]
            representation = "positioned_fragments" if max(centers)-min(centers) > .7*font else "linear_text"
            equations.append({"id": f"eq-{group[0]['id']}", "number": number, "text": text,
                              "status": "text_layer_candidate", "representation": representation,
                              "source": source(page["page"], evidence),
                              "fragments": [{"block_id": b["id"], "bbox": b["bbox"], "text": b["text"]}
                                            for b in ordered]})
            if BAD_GLYPH.search(text):
                equations[-1]["text_quality"] = "unmapped_glyphs"
    position = {b["id"]: i for i, b in enumerate(page.get("blocks", []))}
    equations.sort(key=lambda eq: min(position[i] for i in eq["source"]["block_ids"]))
    return equations


def extract_objects(doc, article_start=None, reference_url_ids=frozenset()):
    """Return object lists and the source block IDs covered by them, without modifying doc."""
    grids = defaultdict(list)
    for table in doc.get("tables", []):
        grids[table["page"]].append(table)
    objects = {"tables": [], "figures": [], "equations": []}
    excluded = set()
    for page in doc.get("pages", []):
        if article_start is not None and page["page"] < article_start:
            continue
        tables, figures, used = visual_objects(page, grids[page["page"]])
        equations = equations_on_page(page, used | reference_url_ids)
        for eq in equations:
            used.update(eq["source"]["block_ids"])
        objects["tables"].extend(tables)
        objects["figures"].extend(figures)
        objects["equations"].extend(equations)
        excluded.update(used)
    return objects, excluded
