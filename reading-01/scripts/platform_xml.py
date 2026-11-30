"""Read Poppler pdftohtml -xml output in its displayed page coordinate system."""
from math import isfinite
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

if __package__:
    from .platform_layout import dimension, make_word
else:
    from platform_layout import dimension, make_word


def group_runs(runs):
    """Reunite adjacent paint runs on one baseline, retaining every measured box."""
    lines = []
    previous = None
    for run in runs:
        size = run["size"]
        if previous:
            gap = run["x0"] - previous["x1"]
            same_baseline = abs(run["top"] + run["bottom"] - previous["top"] - previous["bottom"]) / 2
            scale = max(previous["size"], size)
            smaller, larger = sorted((run, previous), key=lambda part: part["size"])
            # Byline marking needs separate printed sizes and positions. Leave
            # inline powers in the surrounding formula or prose paint group.
            name = larger["text"].strip(" ,;")
            near_name = not name or (name[0].isupper() and " " in name)
            raised_boundary = (smaller["size"] < .85 * scale and
                               larger["top"] + larger["bottom"] - smaller["top"] - smaller["bottom"] > .32 * scale and
                               near_name and re.fullmatch(r"[a-z\d,*†‡∗]{1,5}", smaller["text"]))
            # Publisher bylines may use a small icon before the next comma.
            permitted_gap = scale if run["text"].startswith(",") else .60 * scale
            adjacent = (-.12 * scale <= gap <= permitted_gap and same_baseline <= .40 * scale
                        and run["x0"] >= previous["x0"] and not raised_boundary)
        else:
            adjacent = False
        if adjacent:
            line = lines[-1]
            separator = " " if gap > .12 * max(size, previous["size"]) else ""
            line["text"] += separator + run["text"]
            line["words"].append(run)
        else:
            lines.append({"words": [run], "text": run["text"], "geometry_unit": "text_run"})
        previous = run
    for line in lines:
        dominant = max(line["words"], key=lambda r: len(r["text"]))
        line.update(font=dominant["font"], size=dominant["size"])
    return lines


def read_xml_output(data, warnings):
    """Read every physical page from a complete XML export generated at zoom 1.

    A text node carries one measured bounding box, even when it includes several
    words. Inline tags provide text/style only. Image boxes locate embedded
    raster objects and do not imply a complete figure or a figure caption.
    """
    data, count = re.subn(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]", b" ", data)
    if count:
        warnings.append({"page": None, "reason": "poppler_invalid_text_controls", "count": count})
    try:
        document = ET.fromstring(data)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid pdftohtml XML: {exc}") from exc
    if document.tag != "pdf2xml":
        raise ValueError("Expected a pdftohtml PDF XML document at zoom 1.")

    fonts = {}
    pages = []
    for element in document.findall("page"):
        n = int(element.attrib["number"])
        if n != len(pages) + 1:
            raise ValueError("The XML must include all physical pages starting at page 1.")
        page = {"page": n, "width": dimension(element.get("width")), "height": dimension(element.get("height")),
                "geometry_unit": "text_run", "lines": [], "images": [], "rules": []}
        # Poppler can define each font only on its first page of use.
        for spec in element.findall("fontspec"):
            fonts[spec.attrib["id"]] = (spec.get("family", ""), float(spec.get("size", "0")))

        skipped = {"text": 0, "image": 0}
        runs = []
        for node in element:
            if node.tag not in skipped:
                continue
            left, top, width, height = (float(node.attrib[k]) for k in ("left", "top", "width", "height"))
            if not all(map(isfinite, (left, top, width, height))):
                raise ValueError(f"Nonfinite {node.tag} geometry on physical page {n}.")
            if node.tag == "image":
                if width and height:
                    # Signed image extents occur for a rotated or mirrored image.
                    x0, x1 = sorted((left, left + width))
                    y0, y1 = sorted((top, top + height))
                    page["images"].append((x0, y0, x1, y1))
                else:
                    skipped["image"] += 1
                continue
            text = "".join(node.itertext()).strip()
            if not text:
                continue
            if width <= 0 or height <= 0:
                # For vertical or reversed writing pdftohtml may report zero
                # advance or an invalid baseline box. Keep the other evidence.
                skipped["text"] += 1
                continue
            font, size = fonts.get(node.get("font"), ("", 0))
            # Only apply an inline style to the full run when it wraps all text.
            styled = node
            while len(styled) == 1 and not (styled.text or "").strip() and not (styled[0].tail or "").strip():
                styled = styled[0]
                label = {"b": "Bold", "i": "Italic"}.get(styled.tag)
                if label and label.lower() not in font.lower():
                    font = (font + " " + label).strip()
            run = make_word(text, (left, top, left + width, top + height))
            run.update(geometry_unit="text_run", font=font, size=size if isfinite(size) and size > 0 else height)
            runs.append(run)
        page["lines"] = group_runs(runs)
        for kind, count in skipped.items():
            if count:
                warnings.append({"page": n, "reason": f"pdftohtml_unusable_{kind}_geometry", "count": count})
        pages.append(page)
    if not pages:
        raise ValueError("The PDF XML tool returned no physical pages.")
    return pages


def run_xml_tool(executable, pdf, warnings):
    """Use only the specified CLI; keep Poppler's extracted media in a temporary directory."""
    tool = shutil.which(str(executable))
    if tool is None:
        raise FileNotFoundError(f"PDF XML tool not found: {executable}")
    case_work = Path("/app/work")
    with TemporaryDirectory(prefix="research-pdf-xml-", dir=case_work if case_work.is_dir() else None) as workdir:
        command = [str(Path(tool).absolute()), "-xml", "-zoom", "1", "-noroundcoord", "-nomerge",
                   "-fontfullname", "-enc", "UTF-8", str(Path(pdf).resolve()), "layout"]
        try:
            proc = subprocess.run(command, cwd=workdir, capture_output=True, timeout=180)
        except subprocess.TimeoutExpired as exc:
            raise RuntimeError("The PDF XML tool timed out after 180 seconds.") from exc
        if proc.returncode:
            raise RuntimeError(f"PDF XML tool failed ({proc.returncode}): "
                               + proc.stderr.decode("utf-8", "replace").strip()[-480:])
        return read_xml_output((Path(workdir) / "layout.xml").read_bytes(), warnings)
