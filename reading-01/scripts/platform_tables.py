"""Recover captioned tables from measured PDF word boxes and rendered horizontal rules."""
from math import isfinite
from types import SimpleNamespace

if __package__:
    from .banded_tables import family_tables
    from .three_line_tables import reconstruct, rule_families, rule_triples
else:
    from banded_tables import family_tables
    from three_line_tables import reconstruct, rule_families, rule_triples


def infer_tables(words, rules, width, height, page_number):
    """Return physical table records in top-left PDF points on the supplied page.

    Each word has text, x0, x1, top and bottom. Each rule is (x0, x1, y).
    Matching rule endpoints, a nearby table caption and column whitespace are
    required. A cell box represents the estimated cell extent between rules or
    text columns, including when the printed cell is empty.
    """
    edges = []
    for left, right, y in rules:
        if all(map(isfinite, (left, right, y))) and 0 <= y <= height:
            left, right = max(0, left), min(right, width)
            if right - left >= 2:
                edges.append(dict(x0=left, x1=right, top=y, bottom=y,
                                  width=right-left, orientation="h"))
    if len(edges) < 3:
        return []

    tokens = []
    for word in words:
        left, right, top, bottom = (word[k] for k in ("x0", "x1", "top", "bottom"))
        if (word["text"].strip() and all(map(isfinite, (left, right, top, bottom)))
                and right > left and bottom > top):
            # The banded-table reader accepts positioned text runs. Keep an
            # entire measured word together; its internal glyph boxes are unknown.
            run = {"text": word["text"], "x0": left, "x1": right, "top": top,
                   "bottom": bottom, "size": bottom-top}
            tokens.append({**run, "chars": [run]})
    if not tokens:
        return []

    page = SimpleNamespace(width=width, edges=edges)
    candidates = [("rendered_horizontal_rules", table) for family in rule_families(page)
                  if len(family) >= 4 for table in family_tables(family, tokens)]
    occupied = [table["bbox"] for _, table in candidates]
    for box, divider, adjacent in rule_triples(page):
        if any(min(box[2], other[2])-max(box[0], other[0]) > 1
               and min(box[3], other[3])-max(box[1], other[1]) > 1
               for other in occupied):
            continue
        table = reconstruct(tokens, box, divider, adjacent)
        if table:
            candidates.append(("rendered_three_line", table))
            occupied.append(box)

    def box_coords(box):
        return [round(max(0, min(value, limit)), 2)
                for value, limit in zip(box, (width, height, width, height))]

    results = []
    for method, table in sorted(candidates, key=lambda entry: (entry[1]["bbox"][1], entry[1]["bbox"][0])):
        result = {"id": f"p{page_number}-t{len(results)+1}", "page": page_number,
                  "method": method, "bbox": box_coords(table["bbox"]), "rows": table["rows"],
                  "caption_bbox": box_coords(table["caption_bbox"]),
                  "cell_bboxes": [[box_coords(box) for box in row] for row in table["cell_bboxes"]]}
        if table.get("cells_to_review"):
            result["cells_to_review"] = table["cells_to_review"]
        if table.get("footnotes"):
            result["footnotes"] = [{**note, "page": page_number, "bbox": box_coords(note["bbox"])}
                                   for note in table["footnotes"]]
        results.append(result)
    return results
