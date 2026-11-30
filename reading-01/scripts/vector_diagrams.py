"""Locate captioned diagrams whose separated rectangular nodes have drawn connections."""
from collections import defaultdict
import re


def bounds(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def inside(inner, outer, tolerance=2):
    return (inner[0] >= outer[0]-tolerance and inner[1] >= outer[1]-tolerance
            and inner[2] <= outer[2]+tolerance and inner[3] <= outer[3]+tolerance)


def touches(point, box):
    x, y = point
    left, top, right, bottom = box
    return (inside((x, y, x, y), box) and
            min(abs(x-left), abs(x-right), abs(y-top), abs(y-bottom)) <= 2)


def boxes_apart(a, b):
    return max(a[0]-b[2], b[0]-a[2], a[1]-b[3], b[1]-a[3]) >= 4


def vector_diagrams(page, captions, lines):
    """Require at least three connected nodes and a physically adjacent figure caption.

    PDF primitive indices are zero-based within each pdfplumber object type on this page.
    Ignore shared cell borders, disconnected panels and surrounding page furniture.
    """
    if not captions or len(page.rects) < 3:
        return []
    xoff, yoff = page.mediabox[:2]

    def bbox(obj):
        return [round(obj["x0"]-xoff, 2), round(obj["top"]-yoff, 2),
                round(obj["x1"]-xoff, 2), round(obj["bottom"]-yoff, 2)]

    # A node may have a stack of fills for its header and fields. Only stack
    # touching rows with the same lateral edges, never by general proximity.
    rows = defaultdict(list)
    for index, rect in enumerate(page.rects):
        if not (12 <= rect["width"] <= .85*page.width and 5 <= rect["height"] <= .85*page.height):
            continue
        box = bbox(rect)
        rows[round(box[0]), round(box[2])].append((box, index))
    nodes = []
    for column in rows.values():
        node = None
        for box, index in sorted(column, key=lambda pair: pair[0][1]):
            if node is None or abs(node["bbox"][3]-box[1]) > 1:
                node = {"bbox": box.copy(), "rectangles": []}
                nodes.append(node)
            node["bbox"] = bounds([node["bbox"], box])
            node["rectangles"].append({"index": index, "bbox": box})
    if len(nodes) < 3:
        return []

    links = []
    graph = defaultdict(set)
    for kind, objects in (("curve", page.curves), ("line", page.lines)):
        for index, obj in enumerate(objects):
            points = obj.get("pts", [])
            if not obj.get("stroke") or obj.get("fill") or len(points) < 2 or points[0] == points[-1]:
                continue
            ends = [[round(p[0]-xoff, 2), round(p[1]-yoff, 2)] for p in (points[0], points[-1])]
            adjacent = [[i for i, n in enumerate(nodes) if touches(p, n["bbox"])] for p in ends]
            if any(len(side) != 1 for side in adjacent):
                continue
            a, b = adjacent[0][0], adjacent[1][0]
            edge_box = bbox(obj)
            if a == b:
                if inside(edge_box, nodes[a]["bbox"], 3):
                    continue
            else:
                if not boxes_apart(nodes[a]["bbox"], nodes[b]["bbox"]):
                    continue
                graph[a].add(b)
                graph[b].add(a)
            links.append((a, b, {"kind": kind, "index": index, "bbox": edge_box, "endpoints": ends}))

    by_caption = defaultdict(list)
    remaining = set(graph)
    while remaining:
        queue = [min(remaining)]
        component = set(queue)
        while queue:
            unseen = graph[queue.pop()] - component
            queue.extend(unseen)
            component.update(unseen)
        remaining.difference_update(component)
        if len(component) < 3:
            continue
        members = [nodes[i] for i in sorted(component)]
        connectors = [obj for a, b, obj in links if a in component and b in component]
        box = bounds([o["bbox"] for o in members+connectors])
        # Require overlap across the caption width and very little intervening whitespace.
        near = [l for l in captions if
                min(box[2], l.box[2])-max(box[0], l.box[0]) >= .35*min(box[2]-box[0], l.box[2]-l.box[0])
                and -2 <= max(l.box[1]-box[3], box[1]-l.box[3]) <= min(38, 3*l.size)]
        if len(near) != 1:
            continue
        cap = near[0]
        gap_top, gap_bottom = sorted((box[3], cap.box[1]) if box[3] <= cap.box[1] else (cap.box[3], box[1]))
        if any(l is not cap and gap_top <= l.box[1] and l.box[3] <= gap_bottom
               and l.box[2] > box[0] and l.box[0] < box[2] and len(l.text.split()) > 3 for l in lines):
            continue
        # Do not enclose an independent paragraph flowing through the diagram's
        # whitespace. Large components can straddle two otherwise unrelated columns.
        if any(l.kind == "text" and inside(l.box, box) and
               (len(l.text.split()) >= 5 or len(re.findall(r"[\u3400-\u9fff]", l.text)) >= 12)
               and not any(inside(l.box, n["bbox"]) for n in members) for l in lines):
            continue
        # Art labels that fall inside nodes can be recovered even when pdfplumber's
        # table finder had removed all their glyphs from the ordinary line stream.
        for node in members:
            left, top, right, bottom = node["bbox"]
            crop = (left+xoff, top+yoff, right+xoff, bottom+yoff)
            node["text"] = page.crop(crop, strict=False).extract_text() or ""
        by_caption[id(cap)].append({"method": "connected_vector_nodes", "bbox": box,
                                    "nodes": members, "connectors": connectors})
    return [candidates[0] for candidates in by_caption.values() if len(candidates) == 1]


def diagram_label(line, diagram):
    if any(inside(line.box, n["bbox"]) for n in diagram["nodes"]):
        return True
    if re.fullmatch(r"[\d*.:…\s]{1,8}", line.text) and inside(line.box, diagram["bbox"]):
        # Multiplicity labels sit just outside the node at a connector endpoint.
        return any(inside(line.box, (x, y, x, y), 14)
                   for link in diagram["connectors"] for x, y in link["endpoints"])
    return False
