"""Reconstruct captioned tables with a horizontal separator for every record."""
from bisect import bisect_right
from statistics import median

if __package__:
    from .three_line_tables import TABLE_LABEL, baseline_rows, caption_near, occupied_intervals, rule_families, word_box
else:
    from three_line_tables import TABLE_LABEL, baseline_rows, caption_near, occupied_intervals, rule_families, word_box


UP = str.maketrans("0123456789+-−=()abcdefghijklmnoprstuvwxyz",
                   "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ")
DOWN = str.maketrans("0123456789+-−=()", "₀₁₂₃₄₅₆₇₈₉₊₋₋₌₍₎")


def cell_text(chars):
    """Read by visual line then x. A small shifted digit belongs to its inline formula."""
    lines = []
    for c in sorted(chars, key=lambda c: (c["top"] + c["bottom"]) / 2):
        center = (c["top"] + c["bottom"]) / 2
        if not lines or center - lines[-1][0] > .54 * max(lines[-1][1], c["size"]):
            lines.append([center, c["size"], []])
        lines[-1][1] = max(lines[-1][1], c["size"])
        lines[-1][2].append(c)
    texts = []
    marks = set()
    for _, size, line in lines:
        main = [c for c in line if c["size"] >= .85*size]
        # Glyph boxes from two font families can have different descenders.
        # Upright text matrices share a physical baseline even in that case.
        native = all(c.get("matrix") and c["matrix"][3] > 0 and c["matrix"][1] == 0 for c in line)
        def baseline(c):
            return c["matrix"][5] if native else -(c["top"]+c["bottom"])/2
        base = median(baseline(c) for c in main)
        parts = []
        right = None
        for c in sorted(line, key=lambda c: c["x0"]):
            if right is not None and c["x0"] - right > .16 * size:
                parts.append(" ")
            value = c["text"]
            if c["size"] < .82 * size:
                if baseline(c) > base + .11*size:
                    if value.isalnum() or value in "*†‡":
                        marks.add(value)
                    value = value.translate(UP)
                elif baseline(c) < base - .11*size:
                    value = value.translate(DOWN)
            parts.append(value)
            right = c["x1"]
        texts.append("".join(parts).strip())
    return " ".join(" ".join(texts).split()), marks


def notes_after(words, box, size, markers):
    left, _, right, end = box
    lane = [w for w in words if left-1 <= w["x0"] and w["x1"] <= right+1 and w["top"] >= end-.5]
    notes = []
    for row in baseline_rows(lane):
        start = row[0]["chars"][0]
        text = "".join(c["text"] for c in row[0]["chars"][1:]) + " " + " ".join(w["text"] for w in row[1:])
        larger = [c for w in row for c in w["chars"] if c["size"] > start["size"]*1.18]
        raised = larger and start["bottom"] < median(c["bottom"] for c in larger) - start["size"]*.2
        bounds = word_box(row)
        if (bounds[1]-end > 1.35*size or abs(bounds[0]-left) > 1.25*size
                or not raised or start["text"] not in markers or not text.strip()):
            break
        notes.append({"marker": start["text"], "text": text.strip(), "bbox": bounds})
        end = bounds[3]
    return notes


def aligned_column(boxes, size):
    # Support left-, right- or centre-aligned values, including mixed alignment.
    tolerance = max(1.5, .45*size)
    for xs in ([b[0] for b in boxes], [b[2] for b in boxes], [(b[0]+b[2])/2 for b in boxes]):
        if max(sum(abs(x-y) <= tolerance for y in xs) for x in xs) >= max(2, .5*len(xs)):
            return True
    return False


def ruled_matrix(bands, words, left, right):
    if len(bands) < 3:
        return None
    box = (left, bands[0][0], right, bands[-1][1])
    all_words = [w for _, _, band in bands for w in band]
    size = median(w["bottom"]-w["top"] for w in all_words)
    caption = caption_near(words, box, size)
    if not caption:
        return None
    spans = occupied_intervals(all_words, size)
    cuts = [(a[1]+b[0])/2 for a, b in zip(spans, spans[1:])]
    if not cuts:
        return None
    xs = [left, *cuts, right]
    rows, bounds, markers = [], [], set()
    evidence = [[] for _ in spans]
    for r, (top, bottom, band) in enumerate(bands):
        cells = [[] for _ in spans]
        for w in band:
            cells[bisect_right(cuts, (w["x0"]+w["x1"])/2)].append(w)
        occupied = sum(bool(c) for c in cells)
        if (r == 0 and occupied != len(spans)) or (r and occupied < 2):
            return None
        # A rule between groups can enclose several full data records. Avoid
        # merging two complete baselines into a single row of the matrix.
        if r and len(baseline_rows(band)) > 1:
            dense = [len({bisect_right(cuts, (w["x0"]+w["x1"])/2) for w in line}) >= max(2, .65*occupied)
                     for line in baseline_rows(band)]
            if sum(dense) > 1:
                return None
        values = []
        for col, cell in enumerate(cells):
            value, raised = cell_text([c for w in cell for c in w["chars"]])
            values.append(value)
            markers.update(raised)
            if r and cell:
                evidence[col].append(word_box(cell))
        rows.append(values)
        bounds.append([[a, top, b, bottom] for a, b in zip(xs, xs[1:])])
    if not all(len(col) >= 2 and aligned_column(col, size) for col in evidence):
        return None
    return {"bbox": box, "rows": rows, "cell_bboxes": bounds, "caption_bbox": caption,
            "footnotes": notes_after(words, box, size, markers)}


def family_tables(family, words):
    left, right = family[0][:2]
    lane = [w for w in words if left-.75 <= w["x0"] and w["x1"] <= right+.75]
    if not lane:
        return
    # Some shaded backgrounds contain a full-width path through a line of
    # text. A separator cannot cut through the middle of several printed words.
    ys = []
    for s in family:
        y = (s[2]+s[3])/2
        crossed = sum(w["top"]+.2*(w["bottom"]-w["top"]) < y < w["bottom"]-.2*(w["bottom"]-w["top"])
                      for w in lane)
        if crossed < 2:
            ys.append(y)
    bands = []
    for top, bottom in zip(ys, ys[1:]):
        band = [w for w in lane if top <= (w["top"]+w["bottom"])/2 < bottom]
        valid = False
        if band:
            lines = baseline_rows(band)
            boxes = [word_box(line) for line in lines]
            size = median(w["bottom"]-w["top"] for w in band)
            gaps = [boxes[0][1]-top, bottom-boxes[-1][3]] + [b[1]-a[3] for a,b in zip(boxes,boxes[1:])]
            has_label = any(TABLE_LABEL.match(" ".join(w["text"] for w in line)) for line in lines)
            valid = max(gaps) < 2.5*size and not has_label
        if valid:
            bands.append((top, bottom, band))
        else:
            table = ruled_matrix(bands, words, left, right)
            if table:
                yield table
            bands = []
    table = ruled_matrix(bands, words, left, right)
    if table:
        yield table


def horizontal_tables(page):
    families = [f for f in rule_families(page) if len(f) >= 4]
    if not families:
        return []
    words = page.dedupe_chars().extract_words(x_tolerance_ratio=.15, y_tolerance=2, return_chars=True)
    return [t for family in families for t in family_tables(family, words)]


def reconcile_grids(native, candidates):
    """Prefer native grids unless their cells pack proven horizontal columns together."""
    replaced = set()
    accepted = []
    for table in candidates:
        a, b, aa, bb = table["bbox"]
        populated = median(sum(bool(s) for s in row) for row in table["rows"])
        weaker = []
        for i, ((x, y, xx, yy), rows) in enumerate(native):
            overlap = max(0, min(xx, aa)-max(x, a))*max(0, min(yy, bb)-max(y, b))
            if not overlap:
                continue
            packed = median(sum(bool(s and s.strip()) for s in row) for row in rows)
            if (overlap < .9*(xx-x)*(yy-y) or
                    (len(rows[0]) >= len(table["rows"][0]) and packed >= .6*populated)):
                break
            weaker.append(i)
        else:
            replaced.update(weaker)
            accepted.append(table)
    return [grid for i, grid in enumerate(native) if i not in replaced], accepted
