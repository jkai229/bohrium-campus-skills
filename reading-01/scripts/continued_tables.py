"""Join supported continuations while retaining each physical grid and its source."""
from collections import Counter, defaultdict
from itertools import chain
import re
import unicodedata

if __package__:
    from .three_line_tables import TABLE_LABEL
else:
    from three_line_tables import TABLE_LABEL


def caption_info(text):
    text = unicodedata.normalize("NFKC", text or "").strip()
    label = TABLE_LABEL.match(text)
    marked = bool(re.match(r"^[续續]\s*表", text))
    if label:
        tail = text[label.end():]
        marker = r"(?:continued\b|cont[.'’]?d\b|[续續](?:表|完)?)"
        marked |= bool(re.match(r"^[\s.,:;—–(-]*" + marker, tail, re.I)
                       or re.search(r"\(\s*" + marker + r"\s*\)\s*\.?$", tail, re.I))
    return text.casefold().startswith(("supplementary ", "supplemental ")), marked


def header_key(row):
    # Preserve case and punctuation in units. Typesetting whitespace may differ.
    return tuple("".join(unicodedata.normalize("NFKC", str(cell or "")).split()) for cell in row)


def caption_title(text):
    text = unicodedata.normalize("NFKC", text or "")
    match = TABLE_LABEL.match(text)
    return "".join(ch.casefold() for ch in text[match.end():] if ch.isalnum()) if match else ""


def consecutive_rows(previous, following, split_rules):
    # Only use an unlabeled headerless segment when the stub is an actual
    # sequence within each page as well as across the page boundary.
    values = [row[0] for row in previous[-2:] + following]
    min_rows = 1 if split_rules else 2
    if (min(len(previous), len(following)) < min_rows or len(values) < 3
            or not all(re.fullmatch(r"\d{1,9}", str(v)) for v in values)):
        return False
    ranks = [int(v) for v in values]
    return all(y == x + 1 for x, y in zip(ranks, ranks[1:]))


def header_rows_to_skip(a, b, explicit, previous):
    rows_a, rows_b = a.get("rows"), b.get("rows")
    if not rows_a or not rows_b:
        return None
    key = header_key(rows_a[0])
    if len(set(key) - {""}) < 2 or any(len(row) != len(key) for row in chain(rows_a, rows_b)):
        return None
    if key == header_key(rows_b[0]):
        return 1
    # A labelled continuation can start with a data row. Require aligned
    # columns and corroborating numeric columns across both sets of data.
    if not a.get("cell_bboxes") or not b.get("cell_bboxes") or len(rows_a) < 2:
        return None
    data_above = rows_a[1:] if previous is a else previous["rows"]
    split_rules = a.get("method") == b.get("method") == "split_three_line"
    if not explicit and (b.get("number") or not consecutive_rows(data_above, rows_b, split_rules)):
        return None
    def column_edges(t):
        left, _, right, _ = t["source"]["bbox"]
        return [(box[2] - left) / (right-left) for box in t["cell_bboxes"][0][:-1]]

    if any(abs(x-y) > .05 for x, y in zip(column_edges(a), column_edges(b))):
        return None
    numeric = re.compile(r"[<>≤≥~±+−-]?\s*\d+(?:[.,]\d+)*(?:[eE][+−-]?\d+)?\s*%?")
    numeric_cols = [c for c in range(len(key)) if all(numeric.fullmatch(str(row[c] or "")) for row in rows_a[1:])]
    required_cols = 1 if explicit else 2
    if len(numeric_cols) >= required_cols and all(numeric.fullmatch(str(row[c] or "")) for row in rows_b for c in numeric_cols):
        # A partly repeated header mixed with new units is not a data row.
        if not any(x and x == y for x, y in zip(key, header_key(rows_b[0]))):
            return 0
    return None


def crosses_page_edge(first, second, heights):
    a, b = first["source"], second["source"]
    ax, _, ar, _ = a["bbox"]
    bx, _, br, _ = b["bbox"]
    return (a["bbox"][3] >= .75 * heights[a["page"]] and b["bbox"][1] <= .25 * heights[b["page"]]
            and min(ar, br) - max(ax, bx) >= .75 * max(ar - ax, br - bx)
            and first.get("section_id") == second.get("section_id"))


def merge_chain(parts, skips):
    table = dict(parts[0])
    table.update(parts=[dict(p, header_rows_omitted=skips.get(p["id"], 0)) for p in parts], rows=[], row_sources=[])
    table.pop("cell_bboxes", None)
    table.pop("cells_to_review", None)
    if all("cell_bboxes" in part for part in parts):
        table["cell_bboxes"] = []
    if len({part.get("method") for part in parts}) != 1:
        table.pop("method", None)
    notes = [note for part in parts for note in part.get("footnotes", [])]
    if notes:
        table["footnotes"] = notes
    review = []
    for part in parts:
        start = skips.get(part["id"], 0)
        offset = len(table["rows"]) - start
        table["rows"].extend(part["rows"][start:])
        table["row_sources"].extend({"part_id": part["id"], "page": part["source"]["page"], "row": j + 1}
                                    for j in range(start, len(part["rows"])))
        if "cell_bboxes" in table:
            table["cell_bboxes"].extend(part["cell_bboxes"][start:])
        review.extend({**cell, "row": offset + cell["row"]} for cell in part.get("cells_to_review", [])
                      if cell["row"] > start)
    if review:
        table["cells_to_review"] = review
        qualities = {p.get("text_quality") for p in parts if p.get("text_quality")}
        if len(qualities) == 1:
            table["text_quality"] = qualities.pop()
        elif len(qualities) > 1:
            table["text_quality"] = "see_parts"
    return table


def join_table_continuations(result):
    tables = result["tables"]
    heights = {p["page"]: p["height"] for p in result["pages"]}
    by_page = defaultdict(list)
    for table in tables:
        by_page[table["source"]["page"]].append(table)
    next_part, origins, skips = {}, {}, {}
    warnings = []
    for page in sorted(by_page):
        current = by_page[page]
        previous = by_page.get(page - 1, [])
        proposals = []
        for table in current:
            supplemental, explicit = caption_info(table.get("caption_text"))
            matches = []
            for prev in previous:
                first = origins.get(prev["id"], prev)
                if not first.get("number") or first.get("status") != "captioned_grid":
                    continue
                if table.get("number") and (table["number"] != first["number"] or
                        supplemental != caption_info(first.get("caption_text"))[0]):
                    continue
                if table.get("status") not in ("captioned_grid", "grid_candidate"):
                    continue
                if not explicit and table.get("number"):
                    titles = [caption_title(t.get("caption_text")) for t in (first, table)]
                    if all(titles) and titles[0] != titles[1]:
                        continue
                if explicit or crosses_page_edge(prev, table, heights):
                    skip = header_rows_to_skip(first, table, explicit, prev)
                    if skip is not None:
                        matches.append((prev, skip))
            proposals.append((table, explicit, matches))
        counts = Counter(p["id"] for _, _, matches in proposals for p, _ in matches)
        for table, explicit, matches in proposals:
            if len(matches) == 1 and counts[matches[0][0]["id"]] == 1:
                prev, skip = matches[0]
                next_part[prev["id"]] = table
                origins[table["id"]] = origins.get(prev["id"], prev)
                skips[table["id"]] = skip
            elif explicit:
                loc = table.get("caption_source") or table["source"]
                warnings.append({"reason": "unresolved_table_continuation", "page": page,
                                 "table_id": table["id"], "block_ids": loc["block_ids"], "bbox": loc["bbox"]})
    if warnings:
        result["uncertainties"] = [*result["uncertainties"], *warnings]
        if result["status"] == "success":
            result["status"] = "partial"
    if not next_part:
        return
    children = {t["id"] for t in next_part.values()}
    merged = []
    for table in tables:
        if table["id"] in children:
            continue
        chain = [table]
        while chain[-1]["id"] in next_part:
            chain.append(next_part[chain[-1]["id"]])
        merged.append(merge_chain(chain, skips) if len(chain) > 1 else table)
    result["tables"] = merged
    for section in result["sections"]:
        section["content"] = [ref for ref in section["content"]
                              if ref["type"] != "table" or ref["id"] not in children]
