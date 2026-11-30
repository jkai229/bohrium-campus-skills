"""Recover captioned tables whose top, header and bottom rules enclose aligned text."""

from bisect import bisect_right
from math import ceil
import re
from statistics import median

TABLE_LABEL = re.compile(
    r"^(?:(?i:supplementary|supplemental)\s+|[续續]\s*(?=表))?(?P<kind>(?i:table|tab)\.?|表)\s*"
    r"(?P<number>(?:[Ss][-\.]?)?\d+(?:[.-]\d+)*[a-zA-Z]?|[IVXLCDM]+)(?![\da-zA-Z])"
)
PROSE_REFERENCE = re.compile(
    r"^\s*(?:[)）\]]|(?:显示|列出|展示|表明))|"
    r"^\s+(?:shows?|lists?|gives?|summari[sz]es?|presents?|illustrates?|"
    r"reports?|provides?|compares?|are|is|was|were|contains?)\b",
    re.I,
)


def word_box(words):
    return (
        min(w["x0"] for w in words),
        min(w["top"] for w in words),
        max(w["x1"] for w in words),
        max(w["bottom"] for w in words),
    )


def baseline_rows(words):
    rows = []
    # Bottoms align more closely than tops when a sign uses a different font.
    for word in sorted(words, key=lambda w: w["bottom"]):
        tolerance = max(1.1, 0.32 * (word["bottom"] - word["top"]))
        if not rows or word["bottom"] - rows[-1][0]["bottom"] > tolerance:
            rows.append([])
        rows[-1].append(word)
    for row in rows:
        row.sort(key=lambda w: w["x0"])
    return rows


def horizontal_rules(page):
    # Filled hairlines have two near-coincident edges. The header rule can also
    # consist of adjacent or overlapping paths, one per typeset cell.
    edges = sorted(
        (edge for edge in page.edges if edge.get("orientation") == "h" and edge["width"] >= 2),
        key=lambda e: e["top"],
    )
    bands = []
    for edge in edges:
        if not bands or edge["top"] - bands[-1][0]["top"] > 2.5:
            bands.append([])
        bands[-1].append(edge)
    spans = []
    for band in bands:
        merged = []
        for edge in sorted(band, key=lambda e: e["x0"]):
            if merged and edge["x0"] <= merged[-1][1] + 2.5:
                merged[-1][1] = max(merged[-1][1], edge["x1"])
                merged[-1][2] = min(merged[-1][2], edge["top"])
                merged[-1][3] = max(merged[-1][3], edge["bottom"])
            else:
                merged.append([edge["x0"], edge["x1"], edge["top"], edge["bottom"]])
        spans.extend(s for s in merged if s[1] - s[0] >= max(28, 0.06 * page.width))
    return spans


def rule_families(page):
    # Match endpoints rather than assuming a fixed page column width.
    families = []
    for span in horizontal_rules(page):
        tolerance = max(2, 0.012 * (span[1] - span[0]))
        family = next(
            (
                f
                for f in families
                if abs(f[0][0] - span[0]) <= tolerance and abs(f[0][1] - span[1]) <= tolerance
            ),
            None,
        )
        if family is None:
            families.append([span])
        else:
            family.append(span)
    return families


def rule_triples(page):
    for family in rule_families(page):
        for i, (top, middle, base) in enumerate(zip(family, family[1:], family[2:])):
            if middle[2] - top[3] >= 4 and base[2] - middle[3] >= 4:
                adjacent = []
                if i > 0:
                    adjacent.append((family[i - 1][3], top[2]))
                if i + 3 < len(family):
                    adjacent.append((base[3], family[i + 3][2]))
                yield (
                    (min(top[0], base[0]), top[2], max(top[1], base[1]), base[3]),
                    (middle[2] + middle[3]) / 2,
                    adjacent,
                )


def caption_near(words, box, size):
    x0, y0, x1, y1 = box
    # The caption often occupies the same column as the table; some journals
    # center a narrow table and left-align its caption a little outside it.
    margin = min(22, 0.12 * (x1 - x0))
    lane = [w for w in words if x0 - margin <= w["x0"] < x1 and w["x1"] <= x1 + margin]
    for above in (True, False):
        nearby = (
            [w for w in lane if y0 - 9 * size <= w["top"] and w["bottom"] <= y0 + 1]
            if above
            else [w for w in lane if y1 - 1 <= w["top"] and w["bottom"] <= y1 + 9 * size]
        )
        rows = baseline_rows(nearby)
        for index in range(len(rows) - 1, -1, -1) if above else range(len(rows)):
            row = rows[index]
            text = " ".join(w["text"] for w in row)
            label = TABLE_LABEL.match(text)
            if not label or PROSE_REFERENCE.match(text[label.end() :]):
                continue
            if above:
                caption = rows[index:]
                if y0 - max(w["bottom"] for w in caption[-1]) > 2.5 * size:
                    continue
                if any(b[0]["top"] - a[0]["bottom"] > 1.5 * size for a, b in zip(caption, caption[1:])):
                    continue
            else:
                if row[0]["top"] - y1 > 2.5 * size:
                    continue
                caption = [row]
                # A bare label may put the caption on the next baseline.
                if not text[label.end() :].strip(" .:：–—") and index + 1 < len(rows):
                    following = rows[index + 1]
                    if (
                        following[0]["top"] - row[0]["bottom"] < size
                        and abs(following[0]["x0"] - row[0]["x0"]) < 2 * size
                    ):
                        caption.append(following)
            return word_box([word for line in caption for word in line])
    return None


def occupied_intervals(words, size):
    # Only persistent whitespace wider than a normal inter-word gap can
    # separate columns. Both header and data constrain the boundaries.
    spans = []
    for word in sorted(words, key=lambda w: w["x0"]):
        if spans and word["x0"] - spans[-1][1] < max(2.5, 0.55 * size):
            spans[-1][1] = max(spans[-1][1], word["x1"])
        else:
            spans.append([word["x0"], word["x1"]])
    return spans


def column_rows(words, cuts):
    lines = []
    for row in baseline_rows(words):
        cells = ["" for _ in range(len(cuts) + 1)]
        previous = [None] * len(cells)
        for word in row:
            col = bisect_right(cuts, (word["x0"] + word["x1"]) / 2)
            last = previous[col]
            if last and word["x0"] - last["x1"] > 0.10 * min(
                word["bottom"] - word["top"], last["bottom"] - last["top"]
            ):
                cells[col] += " "
            cells[col] += word["text"]
            previous[col] = word
        lines.append((word_box(row), cells))
    return lines


def centered_records(lines, occupied, size):
    # Some tables vertically center the stub (row name) between lines of
    # values. The surrounding baselines must support that alignment for every
    # record before using nearest-stub assignment.
    stubs = [i for i, cols in enumerate(occupied) if 0 in cols]
    if len(stubs) < 2 or any(occupied[i] != {0} for i in stubs):
        return None
    centers = [(box[1] + box[3]) / 2 for box, _ in lines]
    cuts = [(centers[a] + centers[b]) / 2 for a, b in zip(stubs, stubs[1:])]
    indexes = [[] for _ in stubs]
    for i, y in enumerate(centers):
        indexes[bisect_right(cuts, y)].append(i)
    for stub, group in zip(stubs, indexes):
        if group[0] >= stub or group[-1] <= stub:
            return None
        midpoint = (centers[group[0]] + centers[group[-1]]) / 2
        if abs(midpoint - centers[stub]) > 0.55 * size:
            return None
    return [[lines[i] for i in group] for group in indexes]


def records(lines, size):
    occupied = [{j for j, text in enumerate(cells) if text} for _, cells in lines]
    centered = centered_records(lines, occupied, size)
    if centered:
        return centered
    peak = max(map(len, occupied))
    if peak < 2:
        return []

    # For top-aligned records use shared baselines, a recurring row key, or a
    # new paragraph gap. Non-key columns may wrap on the following baseline.
    dense = [len(cols) >= max(2, ceil(0.7 * peak)) for cols in occupied]
    compact = re.compile(r"(?:[A-Za-z]{0,4}[-.]?)?[-+<≥≤>−]?\d[\d.,%–−+/-]*")
    key_columns = [
        j
        for j in set.intersection(*(cols for i, cols in enumerate(occupied) if dense[i]))
        if all(compact.fullmatch(cells[j]) for i, (_, cells) in enumerate(lines) if dense[i])
    ]
    groups = []
    for i, ((box, cells), cols) in enumerate(zip(lines, occupied)):
        separated = i > 0 and box[1] - lines[i - 1][0][3] > 0.75 * size
        has_key = any(compact.fullmatch(cells[j]) for j in key_columns)
        if not groups or dense[i] or has_key or (0 in cols and len(cols) >= 2) or separated:
            groups.append([])
        groups[-1].append((box, cells))
    # A numerator or a superscript can be painted slightly above its row's
    # aligned text. It then sorts as a continuation of the preceding record.
    # Reassign it only when its ink overlaps the next record more strongly.
    for previous, following in zip(groups, groups[1:]):
        anchor = following[0][0]
        while len(previous) > 1:
            tail = previous[-1][0]
            before = previous[-2][0]
            overlap = min(anchor[3], tail[3]) - max(anchor[1], tail[1])
            previous_overlap = min(before[3], tail[3]) - max(before[1], tail[1])
            if overlap <= max(previous_overlap, .4 * min(tail[3]-tail[1], anchor[3]-anchor[1])):
                break
            following.insert(0, previous.pop())
    return groups


def joined_cells(group, ncols):
    return [" ".join(cells[col] for _, cells in group if cells[col]) for col in range(ncols)]


def stacked_cells(groups):
    """Locate text drawn on overlapping baselines within the same cell."""
    review = []
    for row, group in enumerate(groups, 1):
        columns = set()
        for i, (box, values) in enumerate(group):
            for other, texts in group[i+1:]:
                overlap = min(box[3], other[3]) - max(box[1], other[1])
                if overlap > .22 * min(box[3]-box[1], other[3]-other[1]):
                    columns.update(c for c, (a, b) in enumerate(zip(values, texts), 1) if a and b)
        review.extend({"row": row, "column": c, "reason": "stacked_text"} for c in sorted(columns))
    return review


def reconstruct(words, box, divider, adjacent):
    x0, y0, x1, y1 = box
    inside = [
        w
        for w in words
        if x0 - 0.75 <= w["x0"] and w["x1"] <= x1 + 0.75 and y0 <= (w["top"] + w["bottom"]) / 2 <= y1
    ]
    header = [w for w in inside if (w["top"] + w["bottom"]) / 2 < divider]
    data = [w for w in inside if (w["top"] + w["bottom"]) / 2 >= divider]
    if not header or not data:
        return None
    size = median(w["bottom"] - w["top"] for w in inside)
    caption = caption_near(words, box, size)
    if caption is None:
        return None
    spans = occupied_intervals(inside, size)
    if len(spans) < 2:
        return None
    cuts = [(a[1] + b[0]) / 2 for a, b in zip(spans, spans[1:])]
    # An adjacent band of cells behind a fourth matching rule means a divider
    # may have been mistaken for the bottom or top of the table. In that case
    # keep the ordinary page text and caption for review instead of exporting
    # a plausible-looking partial matrix.
    for top, bottom in adjacent:
        band = [
            w
            for w in words
            if x0 - 0.75 <= w["x0"]
            and w["x1"] <= x1 + 0.75
            and top < (w["top"] + w["bottom"]) / 2 < bottom
        ]
        if not band:
            continue
        _, text_top, _, text_bottom = word_box(band)
        if text_top - top > 3 * size or bottom - text_bottom > 3 * size:
            continue
        if any(TABLE_LABEL.match(" ".join(w["text"] for w in row)) for row in baseline_rows(band)):
            continue
        if any(w["x0"] < cut + 0.2 * size and w["x1"] > cut - 0.2 * size for w in band for cut in cuts):
            continue
        if any(sum(bool(cell) for cell in cells) >= 2 for _, cells in column_rows(band, cuts)):
            return None
    header_lines = column_rows(header, cuts)
    data_lines = column_rows(data, cuts)
    head = joined_cells(header_lines, len(spans))
    if sum(bool(c) for c in head) < 2:
        return None
    groups = records(data_lines, size)
    if not groups:
        return None
    rows = [head] + [joined_cells(group, len(spans)) for group in groups]
    # Use the actual header rule and whitespace halfway between records for the
    # row boundaries. A blank cell still has an addressable region.
    ycuts = [y0, divider]
    ycuts.extend(
        (max(line[0][3] for line in a) + min(line[0][1] for line in b)) / 2
        for a, b in zip(groups, groups[1:])
    )
    ycuts.append(y1)
    xcuts = [x0, *cuts, x1]
    boxes = [
        [[left, top, right, bottom] for left, right in zip(xcuts, xcuts[1:])]
        for top, bottom in zip(ycuts, ycuts[1:])
    ]
    return {"bbox": box, "rows": rows, "cell_bboxes": boxes, "caption_bbox": caption,
            "cells_to_review": stacked_cells([header_lines, *groups])}


def find_three_line_tables(page, existing_boxes):
    """Return body, caption and cell regions in native top-left PDF page coordinates."""
    candidates = list(rule_triples(page))
    if not candidates:
        return []
    occupied = list(existing_boxes)
    words = page.dedupe_chars().extract_words(x_tolerance_ratio=0.15, y_tolerance=2)
    found = []
    for box, divider, adjacent in candidates:
        if any(
            min(box[2], b[2]) - max(box[0], b[0]) > 1 and min(box[3], b[3]) - max(box[1], b[1]) > 1
            for b in occupied
        ):
            continue
        table = reconstruct(words, box, divider, adjacent)
        if table:
            occupied.append(box)
            found.append(table)
    return found
