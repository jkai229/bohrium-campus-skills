"""Find bounded, caption-adjacent groups of raster images, vector marks and art labels."""
from collections import defaultdict
import re

if __package__:
    from .vector_diagrams import bounds, inside
else:
    from vector_diagrams import bounds, inside


def close(a, b, padding):
    return max(a[0]-b[2], b[0]-a[2], a[1]-b[3], b[1]-a[3]) <= padding


def components(marks, padding):
    """Sweep physical boxes and join only mutually touching or nearby marks."""
    parents = list(range(len(marks)))
    def root(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    active = []
    for i in sorted(parents, key=lambda j: marks[j]["bbox"][0]):
        box = marks[i]["bbox"]
        active = [j for j in active if marks[j]["bbox"][2]+padding >= box[0]]
        for j in active:
            if close(box, marks[j]["bbox"], padding):
                parents[root(j)] = root(i)
        active.append(i)
    groups = defaultdict(list)
    for i, mark in enumerate(marks):
        groups[root(i)].append(mark)
    return groups.values()


def mixed_artwork(page, captions, lines, tables):
    """Use a long horizontal separator as a boundary, never as part of the image box."""
    if not captions or not page.images:
        return []
    xoff, yoff = page.mediabox[:2]
    marks, rules = [], []
    for kind, objects in (("image", page.images), ("rect", page.rects), ("curve", page.curves), ("line", page.lines)):
        for index, obj in enumerate(objects):
            box = [round(obj["x0"]-xoff, 2), round(obj["top"]-yoff, 2),
                   round(obj["x1"]-xoff, 2), round(obj["bottom"]-yoff, 2)]
            mark = {"kind": kind, "index": index, "bbox": box}
            if kind != "image" and obj["width"] >= .65*page.width and obj["height"] <= 1.5:
                rules.append(mark)
            elif kind == "image" or (obj.get("stroke") or obj.get("fill")) and max(obj["width"], obj["height"]) >= 1:
                marks.append(mark)
    if not rules:
        return []
    results = []
    for caption in captions:
        box, size = caption.box, caption.size
        above = [r for r in rules if r["bbox"][3] < box[1] and r["bbox"][0] <= box[0]+size
                 and r["bbox"][2] >= box[2]-size]
        if not above:
            continue
        boundary = max(above, key=lambda r: r["bbox"][3])
        ceiling = boundary["bbox"][3]
        band = [m for m in marks if ceiling+2 <= m["bbox"][1] and m["bbox"][3] < box[1]-.5]
        if not any(m["kind"] == "image" for m in band):
            continue
        groups = [g for g in components(band, max(5, 1.35*size)) if any(m["kind"] == "image" for m in g)]
        if len(groups) != 1:
            continue
        group = groups[0]
        rasters = [m["bbox"] for m in group if m["kind"] == "image"]
        footprint = bounds([m["bbox"] for m in group])
        raster_box = bounds(rasters)
        extended = [m for m in group if m["kind"] != "image" and not inside(m["bbox"], raster_box, size)
                    and max(m["bbox"][2]-m["bbox"][0], m["bbox"][3]-m["bbox"][1]) >= size]
        if (len(extended) < 3 or not .15*size <= box[1]-footprint[3] <= 2.7*size
                or min(footprint[2], box[2])-max(footprint[0], box[0]) < .3*min(footprint[2]-footprint[0], box[2]-box[0])
                or any(close(t["bbox"], footprint, 0) for t in tables)):
            continue
        # Shared bands containing normal paragraphs, other captions or detached
        # panels cannot establish one composite. Short adjacent art labels can.
        text = [l for l in lines if l.kind == "text" and ceiling < l.box[1] and l.box[3] < box[1]-.5]
        if any(len(l.text.split()) >= 8 or len(re.findall(r"[\u3400-\u9fff]", l.text)) >= 18 or
               not any(close(l.box, m["bbox"], size) for m in group) for l in text):
            continue
        selected = {(m["kind"], m["index"]) for m in group}
        if any((m["kind"], m["index"]) not in selected and
               max(m["bbox"][2]-m["bbox"][0], m["bbox"][3]-m["bbox"][1]) >= 2*size for m in band):
            continue
        labels = [{"text": l.text, "bbox": [round(v, 2) for v in l.box]} for l in text]
        results.append({"method": "raster_vector_cluster", "bbox": bounds([footprint]+[l["bbox"] for l in labels]),
                        "components": group, "labels": labels, "upper_separator": boundary})
    return results
