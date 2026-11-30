"""Recover numbered rows when a three-rule table breaks across two physical pages."""
import re
from statistics import median

if __package__:
    from .three_line_tables import TABLE_LABEL, PROSE_REFERENCE, baseline_rows, horizontal_rules, word_box
else:
    from three_line_tables import TABLE_LABEL, PROSE_REFERENCE, baseline_rows, horizontal_rules, word_box


NUMBER = re.compile(r"[+−-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][+−-]?\d+)?%?")


def same_span(a, b, dx=0):
    tolerance = max(2, .015 * (a[1] - a[0]))
    return abs(a[0] + dx - b[0]) <= tolerance and abs(a[1] + dx - b[1]) <= tolerance


def body_rows(words, rule, top, bottom):
    lane = [w for w in words if rule[0] - 1 <= w["x0"] and w["x1"] <= rule[1] + 1
            and top <= (w["top"] + w["bottom"]) / 2 <= bottom]
    return baseline_rows(lane)


def numbered(row):
    return (len(row) >= 2 and row[0]["text"].isascii() and row[0]["text"].isdigit()
            and all(NUMBER.fullmatch(w["text"]) for w in row[1:]))


def nearby_caption(words, rule, size):
    left, right, top, _ = rule
    margin = .22 * (right - left)
    above = [w for w in words if left - margin <= w["x0"] < right + margin
             and top - 25 * size <= w["top"] and w["bottom"] <= top + 1]
    parts = []
    previous = top
    for row in reversed(baseline_rows(above)):
        box = word_box(row)
        if previous - box[3] > 2.6 * size:
            break
        parts.extend(row)
        text = " ".join(w["text"] for w in row)
        label = TABLE_LABEL.match(text)
        if label and not PROSE_REFERENCE.match(text[label.end():]):
            area = word_box(parts)
            if min(right, area[2]) - max(left, area[0]) > 0 and box[0] <= (left + right) / 2:
                return area
        previous = box[1]
    return None


def header_cell(words, size):
    # Small footnote and subscript glyphs share the printed line with larger
    # letters. Baseline sorting alone can place a superscript before its label.
    lines = []
    for w in sorted(words, key=lambda w: (w["top"] + w["bottom"]) / 2):
        cy = (w["top"] + w["bottom"]) / 2
        if not lines or cy - lines[-1][0] > .66 * size:
            lines.append((cy, []))
        lines[-1][1].append(w)
    text = []
    for _, line in lines:
        line.sort(key=lambda w: w["x0"])
        value = line[0]["text"]
        for a, b in zip(line, line[1:]):
            value += (" " if b["x0"] - a["x1"] > .1 * size else "") + b["text"]
        text.append(value)
    return " ".join(text)


def cell_grid(xcuts, ycuts):
    return [[[x0, y0, x1, y1] for x0, x1 in zip(xcuts, xcuts[1:])]
            for y0, y1 in zip(ycuts, ycuts[1:])]


def data_boundaries(rows):
    boxes = [word_box(row) for row in rows]
    return [(a[3] + b[1]) / 2 for a, b in zip(boxes, boxes[1:])]


def reconstruct(first, second, rules, words_a, words_b):
    top, divider, base = rules
    end = first.mediabox[1] + first.height
    start = second.mediabox[1]
    dx = second.mediabox[0] - first.mediabox[0]
    a = body_rows(words_a, divider, divider[3], end)
    b = body_rows(words_b, base, start, base[2])
    # An isolated running page number may fall within the table's lane.
    if a and len(a[-1]) == 1 and a[-1][0]["text"].isdigit() and a[-1][0]["top"] > end - .08 * first.height:
        a.pop()
    if b and len(b[0]) == 1 and b[0][0]["text"].isdigit() and b[0][0]["bottom"] < start + .08 * second.height:
        b.pop(0)
    if not a or not b or len(a) + len(b) < 3:
        return None
    rows = a + b
    ncols = len(a[0])
    if not all(numbered(row) and len(row) == ncols for row in rows):
        return None
    sequence = [int(row[0]["text"]) for row in rows]
    if any(right != left + 1 for left, right in zip(sequence, sequence[1:])):
        return None
    size = median(w["bottom"] - w["top"] for row in rows for w in row)
    if (word_box(a[-1])[3] < end - .25 * first.height or word_box(b[0])[1] > start + .25 * second.height
            or word_box(a[0])[1] - divider[3] > 3 * size or base[2] - word_box(b[-1])[3] > 3 * size):
        return None
    caption = nearby_caption(words_a, top, size)
    if caption is None:
        return None
    # Use a common empty gutter and a stable left or right edge for each
    # column. Page-local offsets are applied only for coordinate comparisons.
    intervals = []
    for j in range(ncols):
        lefts = [w[j]["x0"] for w in a] + [w[j]["x0"] - dx for w in b]
        rights = [w[j]["x1"] for w in a] + [w[j]["x1"] - dx for w in b]
        if min(max(lefts)-min(lefts), max(rights)-min(rights)) > .65 * size:
            return None
        intervals.append((min(lefts), max(rights)))
    if any(right[0]-left[1] < .6 * size for left, right in zip(intervals, intervals[1:])):
        return None
    cuts = [top[0], *(col[0] - .35 * size for col in intervals[1:]), top[1]]
    header = [w for row in body_rows(words_a, top, top[3], divider[2]) for w in row]
    if any(w["x0"] + 1 < cut < w["x1"] - 1 for w in header for cut in cuts[1:-1]):
        return None
    cells = [header_cell([w for w in header if x <= (w["x0"] + w["x1"])/2 < xx], size)
             for x, xx in zip(cuts, cuts[1:])]
    if any(not cell for cell in cells):
        return None
    a_end = word_box(a[-1])[3]
    b_start = word_box(b[0])[1]
    cuts_b = [base[0], *(x + dx for x in cuts[1:-1]), base[1]]
    rows_a = [[w["text"] for w in row] for row in a]
    rows_b = [[w["text"] for w in row] for row in b]
    return (
        {"bbox": (top[0], top[2], top[1], a_end), "rows": [cells, *rows_a], "caption_bbox": caption,
         "cell_bboxes": cell_grid(cuts, [top[2], divider[2], *data_boundaries(a), a_end])},
        {"bbox": (base[0], b_start, base[1], base[3]), "rows": rows_b,
         "cell_bboxes": cell_grid(cuts_b, [b_start, *data_boundaries(b), base[3]])},
    )


def split_candidates(first, second):
    """Require two matching rules near one page end and a bottom rule on the next."""
    end = first.mediabox[1] + first.height
    rules_a = [r for r in horizontal_rules(first) if r[2] >= end - .5 * first.height]
    if len(rules_a) < 2:
        return []
    rules_b = [r for r in horizontal_rules(second) if r[2] <= second.mediabox[1] + .6 * second.height]
    dx = second.mediabox[0] - first.mediabox[0]
    triples = []
    for i, top in enumerate(rules_a):
        later = [r for r in rules_a[i + 1:] if same_span(top, r)]
        bases = [r for r in rules_b if same_span(top, r, dx)]
        if len(later) == len(bases) == 1 and later[0][2] - top[3] > 3:
            triples.append((top, later[0], bases[0]))
    if not triples:
        return []
    a, b = (p.dedupe_chars().extract_words(x_tolerance_ratio=.15, y_tolerance=2) for p in (first, second))
    found = []
    for rules in triples:
        result = reconstruct(first, second, rules, a, b)
        if result:
            found.append(result)
    return found
