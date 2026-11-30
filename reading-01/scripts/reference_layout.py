"""Recognize bibliography boundaries and printed list numbers."""
import re


# Publishers may print one ornamental glyph on the heading's baseline.
# The role still requires the complete heading, including the end of the line.
ORNAMENT = r"(?:[■□▪▫◼◻◆◇●○•]\s*)?"
REFERENCE_TITLE = re.compile(
    ORNAMENT + r"(?:references?|notes\s+(?:and|&)\s+references|bibliography|literature cited|参考文献)\s*[:：]?$", re.I)
BIB_NUMBER = re.compile(r"^(?:\[(\d{1,3})\]|\((\d{1,3})\)|(\d{1,3})[.)])(?=\s|$)")
BARE_NUMBER = re.compile(r"^(\d{1,3})(?:$|\s+(?=[A-ZÀ-Þ\u3400-\u9fff]))")
BACK_TITLE = re.compile(
    ORNAMENT + r"(?:declarations|acknowledg[e]?ments?|conflicts? of interest|competing interests?|funding|"
    r"data availability|author contributions?|additional information|致谢|利益冲突)\s*[:：]?$", re.I)
APPENDIX = re.compile(r"^(?:appendix|supplementary (?:information|materials?)|附录)\b", re.I)


def numbered_prefix(text):
    match = BIB_NUMBER.match(text) or BARE_NUMBER.match(text)
    return int(next(n for n in match.groups() if n)) if match else None


def repair_archived_lane(page):
    """Repair an old block export only when right-column labels visibly precede the left bibliography."""
    gutter = page.get("gutter_x")
    if not gutter:
        return page
    blocks = page["blocks"]
    heading = next((i for i, b in enumerate(blocks) if b["column"] == "left" and
                    b["kind"] in ("heading", "text") and REFERENCE_TITLE.fullmatch(b["text"].strip())), None)
    misplaced = [(i, b) for i, b in enumerate(blocks) if b["column"] == "full" and b.get("font_size")
                 and 0 <= gutter-b["bbox"][0] <= 2*b["font_size"] and numbered_prefix(b["text"]) is not None]
    if not misplaced:
        return page
    if heading is None:
        left_numbers = [n for b in blocks if b["column"] == "left" and (n := numbered_prefix(b["text"])) is not None]
        if len(left_numbers) < 2 or max(left_numbers)+1 != numbered_prefix(misplaced[0][1]["text"]):
            return page
        heading = len(blocks)
    if not any(j < heading and numbered_prefix(b["text"]) == numbered_prefix(a["text"])+1
               and abs(a["bbox"][0]-b["bbox"][0]) < 2 for (_, a), (j, b) in zip(misplaced, misplaced[1:])):
        return page
    left_edge = min(b["bbox"][0] for _, b in misplaced)
    if not any(b["column"] == "left" and b.get("font_size") and len(b["text"]) > 20 and
               0 < left_edge-b["bbox"][2] < 4*b["font_size"] for b in blocks):
        return page
    fixes = {b["id"] for _, b in misplaced}
    ordered, band = [], []
    for b in blocks + [None]:
        if b is None or (b["column"] == "full" and b["id"] not in fixes):
            for lane in ("left", "right"):
                ordered.extend(record for record in band if record["column"] == lane)
            band.clear()
            if b is not None:
                ordered.append(b)
            continue
        record = {**b, "column": "right"} if b["id"] in fixes else b
        # Older runs may place an accented surname just before its detached
        # number. Align their order before grouping the printed entry.
        if (band and record.get("font_size") and BIB_NUMBER.fullmatch(record["text"]) and band[-1]["column"] == record["column"]
                and 0 <= band[-1]["bbox"][0]-record["bbox"][2] <= 3*record["font_size"]
                and abs(sum(band[-1]["bbox"][1::2])-sum(record["bbox"][1::2])) < record["font_size"]):
            band.insert(len(band)-1, record)
        else:
            band.append(record)
    return {**page, "blocks": ordered}


def entry_starts(pages, entries):
    """Use consecutive printed labels to distinguish list starts from numeric text."""
    candidates = {}
    for page in pages:
        for b in page["blocks"]:
            if b["id"] not in entries:
                continue
            text = b["text"].strip()
            number = numbered_prefix(text)
            if number is not None:
                # An access date like "10 February" can interrupt (87), (88),
                # (89), but it is never a neighbour in that printed label style.
                style = text[0] if text[0] in "([" else "punctuated" if BIB_NUMBER.match(text) else "bare"
                candidates.setdefault(style, []).append((number, b["id"]))
    confirmed = set()
    for labels in candidates.values():
        for (a, first), (b, second) in zip(labels, labels[1:]):
            if b == a+1:
                confirmed.update((first, second))
    return confirmed


def reference_url_blocks(pages, entries, starts):
    """A wrapped URL used as a bibliography item can contain mathematical-looking query parameters."""
    protected = set()
    in_url = False
    for page in pages:
        for b in page["blocks"]:
            if b["id"] not in entries:
                if REFERENCE_TITLE.fullmatch(b["text"].strip()):
                    in_url = False
                continue
            if b["id"] in starts:
                text = b["text"].strip()
                label = BIB_NUMBER.match(text) or BARE_NUMBER.match(text)
                in_url = re.match(r"(?:https?://|www\.)", text[label.end():].lstrip(), re.I) is not None
            if in_url:
                protected.add(b["id"])
    return protected


def bibliography_regions(pages):
    """Find text within a printed bibliography and any following uncaptioned figure plates."""
    entries, plate_pages = set(), set()
    active = False
    previous_end = None
    for page in pages:
        blocks = [b for b in page["blocks"] if b["kind"] not in ("line_number", "watermark", "header", "footer")]
        text = [b for b in blocks if b["text"].strip()]
        if (active and previous_end is not None and previous_end < .7
                and sum(b["kind"] == "image" for b in blocks) >= 2
                and sum(len(b["text"].split()) >= 10 for b in text) <= 1
                and not any(re.search(r"\b(?:19|20)\d\d\b|\bdoi\s*:", b["text"], re.I) for b in text)):
            plate_pages.add(page["page"])
            active = False
        for b in text:
            if b["kind"] not in ("text", "heading", "numeric_label", "equation_candidate"):
                continue
            value = b["text"].strip()
            label = re.sub(r"^\d+(?:\.\d+)*\.?\s+", "", value)
            if REFERENCE_TITLE.fullmatch(label):
                active = True
            elif active and (BACK_TITLE.fullmatch(label) or (b["kind"] == "heading" and APPENDIX.match(label))):
                active = False
            elif active:
                entries.add(b["id"])
        if text:
            previous_end = max(b["bbox"][3] for b in text)/page["height"]
    return entries, plate_pages
