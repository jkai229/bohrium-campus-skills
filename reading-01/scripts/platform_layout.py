"""Consume positioned evidence from the case's PDF text tool or OCR tool."""
import csv
import json
from math import isfinite
from pathlib import Path
import re
import subprocess
import xml.etree.ElementTree as ET


COORDINATES = "displayed-mediabox-top-left-pt"
BOX_KEYS = ("xMin", "yMin", "xMax", "yMax")


def dimension(value):
    number = float(value)
    if not isfinite(number) or number <= 0:
        raise ValueError("Page dimensions and font sizes must be finite and positive.")
    return number


def box_of(values):
    if not isinstance(values, (list, tuple)) or len(values) != 4:
        raise ValueError("Expected [left, top, right, bottom] in PDF points.")
    box = tuple(float(x) for x in values)
    if not all(isfinite(x) for x in box) or box[2] <= box[0] or box[3] <= box[1]:
        raise ValueError("Invalid evidence box.")
    return box


def make_word(text, box):
    if not isinstance(text, str):
        raise ValueError("Expected PDF/OCR word text.")
    return dict(zip(("x0", "top", "x1", "bottom"), box_of(box)), text=text)


def words_from_xml(node, skipped):
    words = []
    for w in node.findall("{*}word"):
        if w.text and w.text.strip():
            box = [float(w.attrib[k]) for k in BOX_KEYS]
            if box[0] == box[2] or box[1] == box[3]:
                # Some PDF fonts emit isolated zero-advance accents. They have no word area.
                skipped.append(w.text)
                continue
            words.append(make_word(w.text, box))
    return words


def from_xhtml(data, warnings):
    data, count = re.subn(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b" ", data)
    if count:
        warnings.append({"page":None, "reason":"poppler_invalid_text_controls", "count":count})
    pages = []
    for element in ET.fromstring(data).findall(".//{*}page"):
        lines = []
        skipped = []
        for node in element.findall(".//{*}line"):
            words = words_from_xml(node, skipped)
            if words:
                lines.append({"words": words})
        if skipped:
            warnings.append({"page": len(pages)+1, "reason": "word_without_area", "count": len(skipped)})
        if not element.findall(".//{*}line") and element.findall(".//{*}word"):
            raise ValueError("Use the PDF text tool's -bbox-layout output with line groups.")
        pages.append({"page":len(pages)+1, "bbox_page_header": True, "width":dimension(element.get("width")),
                      "height":dimension(element.get("height")), "lines":lines, "images":[], "rules":[]})
    if not pages:
        raise ValueError("The PDF text tool returned no layout pages.")
    return pages


def run_text_tool(executable, pdf, warnings):
    try:
        proc = subprocess.run([str(executable), "-bbox-layout", "-enc", "UTF-8", str(pdf.resolve()), "-"],
                              capture_output=True, timeout=180)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("The PDF text tool timed out after 180 seconds.") from exc
    if proc.returncode:
        raise RuntimeError("PDF text tool failed (%s): %s" %
                           (proc.returncode, proc.stderr.decode("utf-8","replace").strip()[-480:]))
    return from_xhtml(proc.stdout, warnings)


def read_ocr_tsv(path, width, height):
    """One physically oriented page from a TSV-capable OCR tool. Keep actual OCR word boxes."""
    groups = {}
    sx = sy = None
    with path.open(encoding="utf-8-sig",newline="") as f:
        for row in csv.DictReader(f, delimiter="\t"):
            level = int(row["level"])
            if level == 1:
                if sx is not None:
                    raise ValueError("Use one OCR TSV per physical PDF page.")
                sx, sy = width / dimension(row["width"]), height / dimension(row["height"])
                if abs(sx/sy-1) > .015:
                    raise ValueError("OCR page aspect ratio differs from the displayed full MediaBox.")
            elif level == 5 and row["text"].strip():
                if sx is None:
                    raise ValueError("OCR TSV must include the full-page pixel dimensions.")
                x, y = int(row["left"]), int(row["top"])
                w, h = int(row["width"]), int(row["height"])
                word = make_word(row["text"], (x*sx, y*sy, (x+w)*sx, (y+h)*sy))
                key = (row["block_num"], row["par_num"], row["line_num"])
                groups.setdefault(key, []).append(word)
    if sx is None:
        raise ValueError("OCR TSV has no page row.")
    return [{"words": words} for words in groups.values()]


def read_layout(path, pdf_hash, warnings):
    """Read a hash-bound interchange file. An optional native XHTML can supply unmodified pages."""
    path = Path(path)
    doc = json.loads(path.read_text(encoding="utf-8"))
    if doc.get("source_sha256") != pdf_hash or doc.get("coordinates") != COORDINATES:
        raise ValueError("Layout needs the original PDF SHA-256 and displayed-mediabox-top-left-pt coordinates.")
    tool = doc.get("tool")
    if not isinstance(tool, str) or not tool.strip():
        raise ValueError("Name the PDF/OCR tool that actually generated this layout.")
    base = from_xhtml((path.parent / doc["bbox_xhtml"]).read_bytes(), warnings) if doc.get("bbox_xhtml") else []
    pages = {page["page"]:page for page in base}
    seen = set()
    for item in doc.get("pages", []):
        n = item["page"]
        if type(n) is not int or n < 1 or n in seen:
            raise ValueError("Layout pages must have distinct one-based physical page numbers.")
        seen.add(n)
        width, height = dimension(item["width"]), dimension(item["height"])
        current = pages.get(n)
        if current:
            pairs = [(current["width"], current["height"]), (current["height"], current["width"])]
            if not any(max(abs(w-width), abs(h-height)) <= .5 for w, h in pairs):
                raise ValueError("Layout dimensions disagree with the text tool on page %s." % n)
            # Bbox words use displayed coordinates, even when its page header is unrotated.
            current.update(width=width, height=height, bbox_page_header=False)
        if base and current is None:
            raise ValueError("Layout override refers to a page outside the original XHTML.")
        pg = current or {"page":n, "width":width, "height":height, "images":[], "rules":[], "lines":[]}
        method = item.get("text_source", "native")
        if method not in ("native", "ocr"):
            raise ValueError("text_source must be native or ocr.")
        if "ocr_tsv" in item:
            if "lines" in item:
                raise ValueError("Select lines or ocr_tsv for a page.")
            pg["lines"] = read_ocr_tsv(path.parent / item["ocr_tsv"], width, height)
            method = "ocr"
        elif "lines" in item:
            pg["lines"] = []
            for line in item["lines"]:
                words = [make_word(w["text"], w["bbox"]) for w in line["words"] if w["text"].strip()]
                if words:
                    pg["lines"].append({"words":words,"font":line.get("font",""),
                                        "size":dimension(line["size"]) if "size" in line else None})
        if method == "ocr":
            if "ocr_tsv" not in item and "lines" not in item:
                raise ValueError("OCR pages must supply their own OCR evidence.")
            pg["text_source"] = "ocr"
            warnings.append({"page":n,"reason":"ocr_text_requires_review","tool":item.get("tool",tool)})
        pg["images"] = [box_of(b) for b in item.get("images", [])]
        pg["rules"] = []
        for row in item.get("horizontal_rules", []):
            left,right,top = map(float,row)
            if not all(isfinite(x) for x in (left,right,top)) or left>=right:
                raise ValueError("Invalid horizontal rule geometry.")
            pg["rules"].append((left,right,top))
        pages[n] = pg
    numbers = sorted(pages)
    if not numbers or numbers != list(range(1,len(numbers)+1)):
        raise ValueError("Include every physical page, retaining empty pages in their original positions.")
    return [pages[n] for n in numbers], tool
