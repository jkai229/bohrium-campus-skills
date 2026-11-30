"""Export an evidence-linked paper from a PDF or a parse_pdf.py block-level JSON."""
import argparse
import base64
from collections import defaultdict
import json
import os
from pathlib import Path
import re
import sys
import tempfile

if __package__:
    from .platform_render import PageRenderer, add_render_args, guard_output
    from .reference_layout import BACK_TITLE, REFERENCE_TITLE, bibliography_regions, entry_starts, reference_url_blocks, repair_archived_lane
    from .continued_tables import join_table_continuations
    from .structured_objects import extract_objects
else:
    from platform_render import PageRenderer, add_render_args, guard_output
    from reference_layout import BACK_TITLE, REFERENCE_TITLE, bibliography_regions, entry_starts, reference_url_blocks, repair_archived_lane
    from continued_tables import join_table_continuations
    from structured_objects import extract_objects


SCHEMA_VERSION = "1.2"
PREFIX = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)([.)、]?)\s+(.+)$")
ZH_PREFIX = re.compile(r"^第[一二三四五六七八九十百\d]+([章节])")
FRONT = re.compile(r"^(?:graphical abstract|abbreviations|list of (?:symbols|abbreviations)|"
                   r"nomenclature|keywords?|关键词|图文摘要)\s*[:：]?$", re.I)
PUBLISHING = re.compile(r"^(?:©|https?://(?:dx\.)?doi\.org/|doi\s*:|(?:received|accepted|"
                        r"published online)\s*:|(?:received|accepted|available online)\s+\d{1,2}\s+[A-Za-z]+\s+\d{4}|"
                        r"\d{4}-[\dX]{4}/©|check for updates\b|key\s?words\b|关键词)", re.I)
CONTENT_TYPES = {"body": "body", "abstract": "abstract", "references": "references",
                 "front_matter": "other_text", "back_matter": "other_text"}
INLINE_ABSTRACT = re.compile(r"^\s*(abstract|摘\s*要)\s*[:：.\u2014\u2013]\s*(\S.*)$", re.I)
INLINE_KEYWORDS = re.compile(r"^\s*(key\s?words?|关键词)\s*[:：.\u2014\u2013]\s*(.*)$", re.I)


def clean(text):
    return " ".join(text.split())


def source(blocks):
    boxes = [b["bbox"] for b in blocks]
    location = {"page": blocks[0]["page"],
                "bbox": [min(b[0] for b in boxes), min(b[1] for b in boxes),
                         max(b[2] for b in boxes), max(b[3] for b in boxes)],
                "block_ids": [b["id"] for b in blocks]}
    if any(b.get("text_source") == "ocr" for b in blocks):
        location["text_source"] = "ocr"
    return location


def heading_info(block):
    if block["kind"] in ("text", "heading"):
        text = clean(block["text"])
        if REFERENCE_TITLE.fullmatch(text):
            return "references", None
        if BACK_TITLE.fullmatch(text):
            return "back_matter", None
    if block["kind"] in ("text", "heading") and "".join(block["text"].split()).casefold().rstrip(":：") in ("abstract", "摘要"):
        return "abstract", None
    if block["kind"] != "heading":
        return None
    text = clean(block["text"])
    match = PREFIX.match(text)
    name = match[3] if match else text
    if REFERENCE_TITLE.fullmatch(name):
        role = "references"
    elif name.lower().rstrip("：:") in ("abstract", "摘要"):
        role = "abstract"
    elif FRONT.fullmatch(name):
        role = "front_matter"
    elif BACK_TITLE.fullmatch(name):
        role = "back_matter"
    else:
        role = "body"
    if match:
        # Plain numerical values and quantity-led prose were also tagged as headings upstream.
        if not re.match(r"[A-Z\u3400-\u9fff]", name) or name.endswith((".", ",", ";")):
            return None
        return role, match[1].count(".") + 1
    chinese = ZH_PREFIX.match(text)
    if chinese:
        return role, 1 if chinese[1] == "章" else 2
    if (not text or not text[0].isalpha() or text.endswith((".", ";", ","))
            or len(text.split()) > 13 or len(text) > 145):
        return None
    return role, None


def heading_parts(blocks, info):
    """Combine adjacent wrapped lines of a heading only with matching typography and alignment."""
    parts = {}
    continuation = set()
    for i, block in enumerate(blocks):
        bid = block["id"]
        if bid not in info or bid in continuation:
            continue
        group = [block]
        font = block.get("font_name")
        styled_heading = bool(font and re.search(r"bold|italic|oblique|black|heavy", font, re.I))
        for next_block in blocks[i+1:i+4]:
            prev = group[-1]
            text = next_block["text"].strip()
            # A wrapped numbered heading often switches to an unnumbered line
            # in the same italic face. Body prose immediately below is roman.
            same_face = styled_heading and next_block.get("font_name") == font
            if ((next_block["kind"] != "heading" and not (same_face and next_block["kind"] == "text"))
                    or (font and next_block.get("font_name") != font)
                    or next_block["page"] != block["page"] or next_block["column"] != block["column"]
                    or not text or not text[0].islower()
                    or abs(next_block.get("font_size", 0) - block.get("font_size", 0)) > .35
                    or abs(next_block["bbox"][0] - block["bbox"][0]) > 5
                    or not -1 <= next_block["bbox"][1] - prev["bbox"][3] < .66 * block.get("font_size", 10)
                    or text.endswith((".", ";", ",")) or (not same_face and len(text.split()) > 9)):
                break
            group.append(next_block)
            continuation.add(next_block["id"])
        parts[bid] = group
    return parts, continuation


def horizontal_match(a, b):
    return a.get("column") == b.get("column") or abs(a["bbox"][0] - b["bbox"][0]) < 3


def paragraph_break(previous, block, *, double_spacing=False):
    if previous["page"] != block["page"] or not horizontal_match(previous, block):
        return True
    a, b = previous["bbox"], block["bbox"]
    size = max(previous.get("font_size", 0), block.get("font_size", 0), 1)
    rise = (b[1] + b[3] - a[1] - a[3]) / 2
    if abs(rise) <= .58 * size:  # several native runs on one printed baseline
        return b[0] > a[2] + 3 * size
    max_gap = 1.5 if double_spacing else .83
    if rise < 0 or b[1] - a[3] > max_gap * size:
        return True
    # Hanging text and superscripts can start far to the right. A modest indent
    # indicates a new paragraph; a return to the left margin is an ordinary wrap.
    indent = b[0] - a[0]
    return .68 * size <= indent <= 3.2 * size or bool(re.match(r"^[•●▪]\s*", block["text"]))


def paragraph_text(blocks):
    rows = []
    for block in blocks:
        box = block["bbox"]
        middle = (box[1] + box[3]) / 2
        if not rows or abs(middle - rows[-1][0]) > .55 * max(block.get("font_size", 0), 1):
            rows.append((middle, []))
        rows[-1][1].append(block)
    text = ""
    for _, row in rows:
        line = ""
        end = None
        for b in sorted(row, key=lambda b: b["bbox"][0]):
            part = clean(b["text"])
            if end is not None and b["bbox"][0] - end > .14 * b.get("font_size", 10):
                line += " "
            line += part
            end = b["bbox"][2]
        # Retain printed ASCII hyphens; their linguistic status can be ambiguous.
        if text.endswith("\u00ad"):
            text = text[:-1]
        elif text and not text.endswith(("-", "‐", "‑")):
            text += " "
        text += line
    return text.strip()


def sidebar_summary(blocks, authors):
    left = min(b["bbox"][0] for b in authors)
    bottom = max(b["bbox"][3] for b in authors)
    dates = [b for b in blocks if b["bbox"][2] < left and b["bbox"][1] < bottom
             and re.match(r"^(?:received|accepted|published(?: online)?)\s*[:：]", b["text"], re.I)]
    prose = [b for b in blocks if b["kind"] in ("text", "heading") and b["bbox"][1] >= bottom
             and b.get("font_size") and any(c.isalpha() for c in b["text"])]
    lane = sorted((b for b in prose if abs(b["bbox"][0] - left) < b["font_size"]), key=lambda b: b["bbox"][1])
    if not lane or lane[0]["bbox"][1] - bottom > 5*lane[0]["font_size"]:
        return []
    size = lane[0]["font_size"]
    group = []
    for b in lane:
        if abs(b["font_size"] - size) > .3 or (group and not -size/3 < b["bbox"][1]-group[-1]["bbox"][3] < size):
            break
        group.append(b)
    if (len(group) < 4 or sum(len(b["text"].split()) for b in group) < 55
            or not re.search(r"[.!?。][”’\]]?$", group[-1]["text"].strip())):
        return []
    end = group[-1]["bbox"][3]
    # Some publishers put citation metadata alongside the abstract, far below
    # the authors. The regular-weight summary ends at a visibly different,
    # two-column introduction, sometimes after an illustration or context box.
    opening_heading = re.compile(r"^\s*(?:1[.)]?\s+)?(?:introduction|引言|绪论)\s*$", re.I)
    headings = [b for b in prose if opening_heading.fullmatch(b["text"])]
    if any(b["bbox"][1] < end for b in headings):
        return []
    labels = [b for b in blocks if b["bbox"][2] < left and bottom-4*size <= b["bbox"][1] <= end
              and re.match(r"^(?:cite (?:this|as)\b|doi\s*[:：]|(?:received|accepted|published)"
                           r"(?:\s*[:：]|\s+\d))", b["text"], re.I)]
    if headings:
        body_top = min(b["bbox"][1] for b in headings)
        width = max(b["bbox"][2] for b in group) - left
        body = [b for b in prose if b["kind"] == "text" and body_top <= b["bbox"][1] < body_top + 7*size
                and .35*width < b["bbox"][2]-b["bbox"][0] < .87*width]
        for a in body:
            aligned_margin = abs(a["bbox"][0] - left) <= size
            sidebar_margin = len(labels) >= 2 and a["bbox"][0] < left - 4*size < a["bbox"][2]
            if (aligned_margin or sidebar_margin) and any(
                    a["bbox"][2] < b["bbox"][0] < left+width-4*size
                    and abs(a["bbox"][1]-b["bbox"][1]) < size for b in body):
                return group
    if len(dates) < 2:
        return []
    # The next paragraph must visibly resume in two narrower, smaller columns.
    below = [b for b in prose if size < b["bbox"][1] - end < 6*size and .65*size < b["font_size"] < .95*size]
    for a in below:
        if a["bbox"][0] < left - 4*size < a["bbox"][2] and any(
                b["bbox"][0] >= a["bbox"][2] and abs(a["bbox"][1] - b["bbox"][1]) < size
                and abs(a["font_size"]-b["font_size"]) < .3 for b in below):
            return group
    return []


def unlabelled_abstract(blocks, info):
    author_rows = [i for i, b in enumerate(blocks) if b["kind"] == "author"]
    if not author_rows:
        return []
    offset = sidebar_summary(blocks, [blocks[i] for i in author_rows])
    if offset:
        return offset
    tail = blocks[max(author_rows) + 1:]
    while tail and tail[0]["kind"] in ("affiliation", "correspondence"):
        tail = tail[1:]
    if not tail:
        return []
    first = tail[0]
    size = first.get("font_size", 0)
    if not size or not re.search(r"bold|black|heavy", first.get("font_name") or "", re.I):
        return []
    group = []
    for b in tail:
        if (b["kind"] not in ("text", "heading") or b["column"] != first["column"]
                or abs(b.get("font_size", 0) - size) > .25 or abs(b["bbox"][0] - first["bbox"][0]) > size
                or not re.search(r"bold|black|heavy", b.get("font_name") or "", re.I)
                or (group and not -.2*size <= b["bbox"][1]-group[-1]["bbox"][3] <= size)):
            break
        group.append(b)
    if len(group) < 3 or len(tail) < len(group) + 2:
        return []
    heading, body = tail[len(group):len(group) + 2]
    joined = " ".join(b["text"] for b in group)
    if (info.get(heading["id"], (None,))[0] != "body"
            or heading["bbox"][1] - group[-1]["bbox"][3] <= size or len(heading["text"].split()) > 12
            or body["kind"] != "text" or re.search(r"bold|black|heavy", body.get("font_name") or "", re.I)
            or len(joined.split()) < 45 or len(re.findall(r"[.!?](?:\s|$)", joined)) < 2):
        return []
    return group


def unheaded_body_start(blocks, label, inline, info, excluded):
    """Look for a sustained body style after a complete explicitly labelled abstract."""
    page = blocks[label]["page"]
    prose = [blocks[label]] if inline else []
    page_blocks = []
    for b in blocks[label+1:]:
        if b["page"] != page:
            break
        page_blocks.append(b)
    for b in page_blocks:
        if info.get(b["id"]) or INLINE_KEYWORDS.match(clean(b["text"])):
            break
        if b["id"] not in excluded and b["kind"] == "text" and b.get("font_size") and len(b["text"].split()) >= 2:
            prose.append(b)
    for i in range(1, len(prose)-1):
        last, first = prose[i-1:i+1]
        size, prior = first["font_size"], last.get("font_size") or first["font_size"]
        gap = first["bbox"][1] - last["bbox"][3]
        if (gap < .65*max(size, prior) or not re.search(r"[.!?。][’”')\]]?$", last["text"].strip())
                or sum(len(p["text"].split()) for p in prose[:i]) < 12):
            continue
        following = next((p for p in prose[i+1:] if -.3*size < p["bbox"][1]-first["bbox"][3] < 1.6*size
                          and abs(p["bbox"][0]-first["bbox"][0]) <= 2*size
                          and abs(p["font_size"]-size) <= .4 and p.get("font_name") == first.get("font_name")), None)
        if following is None:
            continue
        old_face, new_face = (re.sub(r"^[A-Z]{6}\+", "", p.get("font_name") or "") for p in (last, first))
        face_change = bool(old_face and new_face and old_face != new_face)
        size_change = abs(size-prior) > .12*max(size, prior)
        left = min(p["bbox"][0] for p in prose[:i])
        right = max(p["bbox"][2] for p in prose[:i])
        narrow = max(first["bbox"][2], following["bbox"][2]) - first["bbox"][0] < .75*(right-left)
        peers = [peer for peer in page_blocks if peer["kind"] == "text" and peer["id"] not in excluded
                 and first["bbox"][2] < peer["bbox"][0] < right-2*size
                 and abs(peer.get("font_size", 0)-size) < .4] if narrow else []
        paired = all(any(abs(peer["bbox"][1] - line["bbox"][1]) < .5*size for peer in peers)
                     for line in (first, following))
        if paired or (gap > 2.4*max(size, prior) and (face_change or size_change)):
            return [last, first, following]
    return []


def build_result(doc):
    pages = doc.get("pages")
    if not isinstance(pages, list) or any("blocks" not in p for p in pages):
        raise ValueError("expected block-level JSON with pages[].blocks from parse_pdf.py")
    pages = [repair_archived_lane(page) for page in pages]
    all_blocks = [b for page in pages for b in page["blocks"] if b["kind"] not in ("watermark", "line_number")]
    by_id = {b["id"]: b for b in all_blocks}
    title_blocks = [by_id[bid] for bid in doc.get("title_block_ids", []) if bid in by_id]
    article_start = doc.get("article_start_page", title_blocks[0]["page"] if title_blocks else None)
    front_page = article_start or (pages[0]["page"] if pages else None)
    reference_ids, plate_pages = bibliography_regions(pages)
    reference_starts = entry_starts(pages, reference_ids)
    url_ids = reference_url_blocks(pages, reference_ids, reference_starts)
    objects, excluded = extract_objects(doc, article_start, url_ids)
    by_first_block = defaultdict(list)
    positions = {b["id"]: pos for pos, b in enumerate(all_blocks)}
    for key, kind in (("tables", "table"), ("figures", "figure"), ("equations", "equation")):
        for obj in objects[key]:
            ids = []
            for skey in ("source", "caption_source"):
                ids.extend((obj.get(skey) or {}).get("block_ids", []))
            verified = [bid for bid in ids if bid in positions]
            if verified:
                by_first_block[min(verified, key=positions.get)].append((kind, obj))
            else:
                obj["section_id"] = None

    top = min((b["bbox"][1] for b in title_blocks if b["page"] == front_page), default=0)
    front_ids = {b["id"] for b in all_blocks if b["page"] < front_page
                 or (b["page"] == front_page and b["bbox"][3] <= top)}
    for warn in doc.get("uncertainties", []):
        if warn.get("reason") == "unresolved_author_byline":
            front_ids.update(warn.get("block_ids", []))
    info = {b["id"]: h for b in all_blocks if b["id"] not in reference_ids and (h := heading_info(b))}
    inline = {b["id"]: match for b in all_blocks if b["page"] == front_page and b["kind"] in ("text", "heading")
              and (match := INLINE_ABSTRACT.match(clean(b["text"])))}
    abstract_pos = next((i for i, b in enumerate(all_blocks) if b["page"] == front_page
                         and (info.get(b["id"], (None,))[0] == "abstract" or b["id"] in inline)), None)
    body_boundary = (unheaded_body_start(all_blocks, abstract_pos, all_blocks[abstract_pos]["id"] in inline,
                                         info, excluded) if abstract_pos is not None else [])
    inferred = []
    if abstract_pos is None:
        inferred = unlabelled_abstract([b for b in all_blocks if b["page"] == front_page], info)
        if inferred:
            abstract_pos = positions[inferred[0]["id"]]
            front_ids.update(b["id"] for b in all_blocks[:positions[inferred[-1]["id"]]+1])
            for b in inferred:
                info.pop(b["id"], None)
    if abstract_pos is not None:
        front_ids.update(b["id"] for b in all_blocks[:abstract_pos])
    for bid in front_ids | excluded:
        info.pop(bid, None)
    groups, continuations = heading_parts(all_blocks, info)
    sizes = set()
    for b in all_blocks:
        h = info.get(b["id"])
        if h and h[0] == "references":
            break
        if h and h[0] == "body" and not h[1] and b["id"] not in continuations:
            sizes.add(round(b.get("font_size", 0) * 2) / 2)
    levels = {size: i for i, size in enumerate(sorted(sizes, reverse=True), 1)}

    result = {"schema_version": SCHEMA_VERSION, "source": doc.get("source"),
              "source_sha256": doc.get("source_sha256"), "status": doc.get("status", "partial"),
              "parser": doc.get("parser"), "page_count": len(pages), "article_start_page": article_start,
              "pages": [{k: p[k] for k in ("page", "width", "height", "layout", "text_source", "geometry_unit", "page_size_source")
                         if k in p} for p in pages],
              "coordinates": {"units": "PDF points", "origin": "top-left", "bbox": ["x0", "top", "x1", "bottom"]},
              "title": doc.get("title", ""), "sections": [], "body": [], "abstract": [],
              "other_text": [], "references": [], **objects, "uncertainties": list(doc.get("uncertainties", []))}
    result["title_source"] = source(title_blocks) if title_blocks else None
    for key in ("authors", "affiliations", "contacts", "corresponding_authors"):
        result[key] = []
        for row in doc.get(key, []):
            blocks = [by_id[i] for i in row.get("block_ids", []) if i in by_id]
            entry = {**row, "source": source(blocks) if blocks else None}
            if key == "corresponding_authors":
                entry["evidence"] = []
                for evidence in row.get("evidence", []):
                    cited = [by_id[i] for i in evidence["block_ids"] if i in by_id
                             and by_id[i]["page"] == evidence["page"]]
                    if cited:
                        loc = source(cited)
                        if "bbox" in evidence:
                            loc["bbox"] = evidence["bbox"]
                        entry["evidence"].append({**evidence, "source": loc})
            result[key].append(entry)
    if "corresponding_authors" not in doc:
        # An archived block export predates role detection and can lack PDF-only marks.
        result["uncertainties"].append({"field": "corresponding_authors", "page": front_page,
                                        "reason": "legacy_blocks_without_correspondence_roles",
                                        "block_ids": [b["id"] for b in title_blocks]})
        if result["status"] == "success":
            result["status"] = "partial"

    sections = result["sections"]
    stack = []
    current = None
    pending = []
    paragraph_count = 0

    def new_section(title, role, level=None, parent_id=None, origin=None, basis=None):
        section = {"id": f"s{len(sections)+1}", "title": title, "role": role,
                   "level": level, "level_basis": basis, "parent_id": parent_id, "source": origin, "content": []}
        sections.append(section)
        return section

    def start_section(title, role, level=None, origin=None, basis=None):
        nonlocal current
        if level is None or level == 1 or role != "body":
            stack.clear()
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        parent = stack[-1]["id"] if stack else None
        number = PREFIX.match(title or "") if basis == "numbering" else None
        if number and "." in number[1]:
            # Numbering may skip a level. An unrelated section that happens to
            # be one level higher cannot provide the parent of this subsection.
            lineage = number[1].split(".")
            for ancestor in reversed(stack):
                prefix = PREFIX.match(ancestor["title"] or "")
                if prefix is None or lineage[:len(prefix[1].split("."))] == prefix[1].split("."):
                    parent = ancestor["id"]
                    break
            else:
                parent = None
        current = new_section(title, role, level, parent, origin, basis)
        if role == "body" and level:
            stack.append(current)

    def write_paragraph(section, blocks):
        nonlocal paragraph_count
        paragraph_count += 1
        paragraph = {"id": f"p{paragraph_count}", "section_id": section["id"],
                     "text": paragraph_text(blocks), "source": source(blocks)}
        result[CONTENT_TYPES[section["role"]]].append(paragraph)
        section["content"].append({"type": "paragraph", "id": paragraph["id"]})

    def flush():
        if pending:
            write_paragraph(current, pending)
            pending.clear()

    skipped = {"title", "author", "affiliation", "correspondence", "header", "footer", "image", "caption", "table"}
    front_height = next((p["height"] for p in pages if p["page"] == front_page), 0)
    inferred_ids = {part["id"] for part in inferred}
    numbered_list = False
    for b in all_blocks:
        bid = b["id"]
        h = info.get(bid)
        role = current["role"] if current else None
        if role != "references":
            numbered_list = False
        if role == "references" and bid in reference_starts:
            flush()
            numbered_list = True
        if role == "references" and b["page"] in plate_pages:
            flush()
            start_section(None, "back_matter", basis="layout")
            role = current["role"]
        if bid in inferred_ids:
            if b is inferred[0]:
                flush()
                origin = source(inferred)
                start_section(None, "abstract", 1, origin, "inferred_from_layout")
                result["uncertainties"].append({"reason": "unlabelled_abstract_inferred", "field": "abstract",
                                                "page": front_page, "block_ids": origin["block_ids"]})
                if result["status"] == "success":
                    result["status"] = "partial"
                write_paragraph(current, [{**part, "text": part.get("printed_text", part["text"])} for part in inferred])
                current = None
            continue
        if bid in inline and bid not in excluded:
            flush()
            marker = inline[bid]
            start_section(marker[1], "abstract", 1, source([b]), "role")
            pending.append({**b, "text": marker[2]})
            continue
        if role == "abstract" and (keywords := INLINE_KEYWORDS.match(clean(b["text"]))):
            flush()
            start_section(keywords[1], "front_matter", 1, source([b]), "role")
            if keywords[2]:
                pending.append({**b, "text": keywords[2]})
            continue
        if role == "abstract" and body_boundary and b is body_boundary[1]:
            flush()
            start_section(None, "body", 1, source([b]), "inferred_from_layout")
            role = "body"
            result["uncertainties"].append({"reason": "unheaded_body_start_inferred", "field": "abstract",
                                            "page": front_page, "block_ids": [p["id"] for p in body_boundary]})
            if result["status"] == "success":
                result["status"] = "partial"
        if bid in continuations and role != "references":
            continue
        if h:
            flush()
            group = groups[bid]
            kind, level = h
            basis = "numbering" if level else "role"
            if level is None and kind == "body":
                level = levels.get(round(b.get("font_size", 0)*2)/2, 1)
                basis = "relative_heading_size"
            start_section(" ".join(clean(g["text"]) for g in group), kind, level or 1, source(group), basis)
            continue

        events = by_first_block.get(bid, [])
        if events:
            flush()
            if current is None:
                start_section(None, "front_matter" if bid in front_ids else "body")
            for kind, obj in events:
                obj["section_id"] = current["id"]
                current["content"].append({"type": kind, "id": obj["id"]})
        if b["kind"] in skipped or bid in excluded or not b["text"].strip():
            if not (numbered_list and b["kind"] in ("header", "footer")):
                flush()
            continue
        if b["kind"] == "numeric_label" and not pending and role not in ("front_matter", "references"):
            continue
        publishing = b["page"] == front_page and PUBLISHING.match(b["text"])
        if publishing and role in ("body", "abstract") and b["bbox"][1] > .73*front_height:
            # A publication footnote at the bottom of the left column must not
            # end the introduction that continues at the top of the right column.
            flush()
            notes = next((s for s in sections if s["role"] == "front_matter" and s["title"] is None), None)
            write_paragraph(notes or new_section(None, "front_matter"), [b])
            continue
        if bid in front_ids or publishing:
            target = "front_matter"
        elif current is None or (role == "front_matter" and current["title"] is None):
            target = "body"
        else:
            target = role
        if current is None or target != role:
            flush()
            start_section(None, target)
        # Hanging bibliography indents are continuations of the current item.
        # Keep separate physical pages because every source record is page-local.
        if pending and (pending[-1]["page"] != b["page"] or
                        (not numbered_list and paragraph_break(pending[-1], b, double_spacing=current["role"] == "abstract"))):
            flush()
        pending.append(b)
    flush()
    if article_start and title_blocks:
        opening = [b for b in all_blocks if b["page"] == article_start]
        byline = [b for b in opening if b["kind"] == "author"]
        abstract_labels = [b for b in all_blocks if b["page"] in (article_start, article_start + 1)
                           and re.match(r"^(?:abstract\b|摘\s*要)", clean(b["text"]), re.I)]
        for field, evidence in (("authors", title_blocks), ("affiliations", byline or title_blocks),
                                ("abstract", abstract_labels or title_blocks)):
            if result[field] or any(w.get("field") == field for w in result["uncertainties"]):
                continue
            page = evidence[0]["page"]
            result["uncertainties"].append({"reason": field + "_not_extracted", "field": field, "page": page,
                                             "block_ids": [b["id"] for b in evidence if b["page"] == page],
                                             "detail": "No structured value was recovered. Inspect the indicated source page."})
            if result["status"] == "success":
                result["status"] = "partial"
    join_table_continuations(result)
    return result


def embed_equation_images(result, pdf_path=None, dpi=180, *, render_tool=None, render_manifest=None):
    """Attach source crops per page and retain a page-local reason if rendering fails."""
    by_page = defaultdict(list)
    for equation in result["equations"]:
        by_page[equation["source"]["page"]].append(equation)
    if not by_page:
        return

    def unavailable(number, equations, error):
        result["uncertainties"].append({
            "reason": "equation_image_unavailable", "page": number, "field": "equations",
            "block_ids": [bid for eq in equations for bid in eq["source"]["block_ids"]],
            "detail": str(error),
        })
        if result["status"] == "success":
            result["status"] = "partial"

    problems = (OSError, ValueError, KeyError, TypeError, RuntimeError)
    try:
        if not result.get("source_sha256"):
            raise ValueError("original PDF hash unavailable; regenerate block JSON before attaching page images")
        renderer = PageRenderer(pdf_path, source_sha256=result.get("source_sha256"),
                                render_tool=render_tool, render_manifest=render_manifest)
    except problems as exc:
        for number, equations in by_page.items():
            unavailable(number, equations, exc)
        return
    sizes = {page["page"]: (page["width"], page["height"]) for page in result["pages"]}
    for number, equations in by_page.items():
        try:
            width, height = sizes[number]
            bitmap = renderer.bitmap(number, width, height, dpi)
        except problems as exc:
            unavailable(number, equations, exc)
            continue
        for equation in equations:
            try:
                crop, bbox, actual_dpi = bitmap.crop(equation["source"]["bbox"], width, height)
                equation["image"] = {"mime_type": "image/png", "encoding": "base64",
                                     "data": base64.b64encode(crop).decode("ascii"),
                                     "bbox": bbox, "dpi": actual_dpi}
            except problems as exc:
                unavailable(number, [equation], exc)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path, help="input PDF or block-level JSON")
    ap.add_argument("output", type=Path, help="structured paper JSON")
    ap.add_argument("--embed-equations", action="store_true", help="include source-bound crops of printed equations")
    ap.add_argument("--source-pdf", type=Path, help="matching original PDF for rendering from block-level JSON")
    ap.add_argument("--text-tool", help="configured text extraction tool for PDF input")
    ap.add_argument("--text-format", choices=("bbox", "xml"), help="output interface of a configured text executable")
    ap.add_argument("--layout", type=Path, help="pre-extracted page layout for PDF input")
    add_render_args(ap)
    args = ap.parse_args()
    manifest = args.render_manifest or os.environ.get("READING01_RENDER_MANIFEST")
    layout = args.layout or os.environ.get("READING01_LAYOUT")
    try:
        guard_output(args.output, args.input, args.source_pdf, layout, render_manifest=manifest)
    except ValueError as exc:
        ap.error(str(exc))
    is_pdf = args.input.suffix.lower() == ".pdf"
    if is_pdf and args.source_pdf:
        ap.error("--source-pdf applies to block JSON input")
    if not is_pdf and (args.text_tool or args.text_format or args.layout):
        ap.error("--text-tool, --text-format and --layout apply to PDF input")
    temp = None
    try:
        if is_pdf:
            if __package__:
                from .parse_pdf import parse_pdf
            else:
                from parse_pdf import parse_pdf
            doc = parse_pdf(args.input, text_tool=args.text_tool, layout=args.layout,
                            render_tool=args.render_tool, render_manifest=args.render_manifest, text_format=args.text_format)
        else:
            doc = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            raise ValueError("expected a JSON object")
        result = build_result(doc)
        if args.embed_equations:
            embed_equation_images(result, args.input if is_pdf else args.source_pdf,
                                  render_tool=args.render_tool, render_manifest=args.render_manifest)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=args.output.parent, encoding="utf-8", delete=False) as out:
            temp = Path(out.name)
            json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.write("\n")
        temp.replace(args.output)
        print(f'{result["status"]}: {result["page_count"]} pages -> {args.output}')
        return int(result["status"] == "failed")
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, ImportError) as exc:
        print(f"structured export failed: {exc}", file=sys.stderr)
        return 1
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
