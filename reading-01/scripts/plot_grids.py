"""Distinguish native chart axes and series from ruled table cells."""
import re


TICK = re.compile(r"[+−-]?(?:\d+(?:[.,]\d+)?|[.,]\d+)(?:[%kK])?")


def is_url_banner(page, bbox, rows):
    """Recognize ruled, page-wide publisher strips containing only web addresses."""
    x, y, right, bottom = bbox
    if (right-x < .85*page.width or bottom-y > .065*page.height or
            min(bottom-page.bbox[1], page.bbox[3]-y) > .075*page.height):
        return False
    cells = [value.strip() for row in rows for value in row if value and value.strip()]
    return bool(cells) and all(re.fullmatch(r"(?:https?://|www\.)\S+", value, re.I) for value in cells)


def has_plot_axes(page, bbox, rows):
    """Require sloping traces inside a sparse grid and aligned numeric ticks outside it."""
    width = bbox[2] - bbox[0]
    height = bbox[3] - bbox[1]
    populated_columns = [sum(bool(cell and cell.strip()) for cell in row) for row in rows]
    data_rows = sum(count >= 2 for count in populated_columns)
    if min(width, height) < 15 or data_rows >= max(2, .65 * len(rows)):
        return False
    x, y, right, bottom = bbox
    traces = []
    for obj in page.curves + page.lines:
        if (obj.get("stroke") is False or obj["x0"] < x-2 or obj["x1"] > right+2
                or obj["top"] < y-2 or obj["bottom"] > bottom+2):
            continue
        points = obj.get("pts") or []
        if any(abs(a-c) > .3 and abs(b-d) > .3 for (a, b), (c, d) in zip(points, points[1:])):
            traces.append(obj)
    if (not traces or max(o["x1"] for o in traces) - min(o["x0"] for o in traces) < .45*width
            or max(o["bottom"] for o in traces) - min(o["top"] for o in traces) < .1*height):
        return False

    bounds = page.bbox
    # Axis labels are outside the frame; values in adjacent table cells are not enough.
    for strip, vertical in [((max(bounds[0], x-28), y-2, x+.5, bottom+2), True),
                            ((x-2, bottom-.5, right+2, min(bounds[3], bottom+17)), False)]:
        strip = (max(bounds[0], strip[0]), max(bounds[1], strip[1]),
                 min(bounds[2], strip[2]), min(bounds[3], strip[3]))
        if strip[2] <= strip[0] or strip[3] <= strip[1]:
            continue
        ticks = []
        for word in page.crop(strip).extract_words():
            if TICK.fullmatch(word["text"]):
                size = word["bottom"]-word["top"]
                if vertical and abs(word["x1"]-x) <= 1.2*size:
                    ticks.append((word["x1"], word["top"]))
                elif not vertical and 0 <= word["top"]-bottom <= 1.2*size:
                    ticks.append((word["top"], word["x0"]))
        extent = height if vertical else width
        for alignment, _ in ticks:
            positions = sorted({round(pos, 1) for align, pos in ticks if abs(align-alignment) <= 2})
            if len(positions) >= 3 and positions[-1]-positions[0] >= .28*extent:
                return True
    return False
