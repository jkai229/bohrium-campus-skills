#!/usr/bin/env python3
"""Extract evidence-linked text in band and column order from research PDFs."""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass
import hashlib
from itertools import groupby
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import sys
import tempfile
import unicodedata

if __package__:
    from .platform_layout import read_layout, run_text_tool
    from .platform_tables import infer_tables
    from .reference_layout import (BACK_TITLE, BIB_NUMBER, REFERENCE_TITLE, bibliography_regions,
                                   entry_starts, numbered_prefix, reference_url_blocks)
    from .correspondence import EMAIL, key as contact_name_key, name_forms, resolve_correspondence
    from .correspondence_icons import find_envelope_marks
    from .mixed_artwork import mixed_artwork
    from .panel_artwork import add_panel_artwork
    from .banded_tables import horizontal_tables, reconcile_grids
    from .split_three_line import split_candidates
    from .three_line_tables import PROSE_REFERENCE, TABLE_LABEL, find_three_line_tables
    from .plot_grids import has_plot_axes, is_url_banner
    from .vector_diagrams import diagram_label, inside, vector_diagrams
else:
    from platform_layout import read_layout, run_text_tool
    from platform_tables import infer_tables
    from reference_layout import (BACK_TITLE, BIB_NUMBER, REFERENCE_TITLE, bibliography_regions,
                                  entry_starts, numbered_prefix, reference_url_blocks)
    from correspondence import EMAIL, key as contact_name_key, name_forms, resolve_correspondence
    from correspondence_icons import find_envelope_marks
    from mixed_artwork import mixed_artwork
    from panel_artwork import add_panel_artwork
    from banded_tables import horizontal_tables, reconcile_grids
    from split_three_line import split_candidates
    from three_line_tables import PROSE_REFERENCE, TABLE_LABEL, find_three_line_tables
    from plot_grids import has_plot_axes, is_url_banner
    from vector_diagrams import diagram_label, inside, vector_diagrams


@dataclass
class Line:
    text: str
    box: tuple
    size: float
    font: str = ""
    kind: str = "text"
    ref: str = ""
    vector_evidence: dict | None = None
    table_reference: bool = False


def union(boxes):
    return (min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes))


def clipped(box, width, height):
    return [round(max(0., min(v, limit)), 2)
            for v, limit in zip(box, (width, height, width, height))]


def page_coordinates(box, page):
    x0, y0 = page.mediabox[:2]
    return (box[0]-x0, box[1]-y0, box[2]-x0, box[3]-y0)


def prose(line):
    return line.kind == "text" and sum(c.isalpha() for c in line.text) >= 2


def middle_y(line):
    return (line.box[1] + line.box[3]) / 2


def native_lines(chars):
    """Keep distinct paint runs if the pen jumps back. Two columns may overlap in the PDF."""
    runs = []
    chars_in_run = []
    text = []
    def flush():
        value = "".join(text).strip()
        if value:
            boxes = [(c["x0"], c["top"], c["x1"], c["bottom"]) for c in chars_in_run]
            fonts = Counter(c["fontname"] for c in chars_in_run if c["text"].strip())
            runs.append(Line(value, union(boxes), median(c["size"] for c in chars_in_run),
                             fonts.most_common(1)[0][0] if fonts else ""))
        text.clear()
        chars_in_run.clear()

    for c in chars:
        if not c["text"]:
            continue
        if chars_in_run:
            last = chars_in_run[-1]
            size = max(1., min(abs(last["size"]), abs(c["size"])))
            gap = c["x0"] - last["x1"]
            baseline_jump = abs(last["bottom"] - c["bottom"])
            script = min(last["size"], c["size"]) < 0.86 * max(last["size"], c["size"])
            near_script = script and baseline_jump < 0.75 * size and -1. < gap < 0.5 * size
            if script and not near_script and baseline_jump < size and -1. < gap < .25 * size:
                # Signed unit powers can sit slightly higher than footnote marks.
                # Preserve the surrounding explicit spaces in the same paint run.
                entering = (c["bottom"] < last["bottom"] and c["size"] < last["size"]
                            and c["text"] in ("-", "−", "+") and last["text"].isalpha())
                leaving = (last["bottom"] < c["bottom"] and last["size"] < c["size"]
                           and re.search(r"[-−+]\d{1,3}\s*$", "".join(text[-6:])))
                near_script = entering or leaving
            if ((baseline_jump > max(1.6, size * 0.24) and not near_script)
                    or c["x0"] < last["x0"] - 1.2 or gap > max(8., 1.05 * size)):
                flush()
            elif gap > 0.15 * size and not last["text"].endswith(" ") and not c["text"].startswith(" "):
                text.append(" ")
        chars_in_run.append(c)
        text.append(c["text"])
    flush()
    return runs


def stitch_runs(runs):
    """Join short, spatially adjoining fragments from the same baseline, never overlapping runs."""
    ordered = sorted(runs, key=middle_y)
    rows = []
    for run in ordered:
        if not rows or abs(middle_y(rows[-1][0]) - middle_y(run)) > max(1.4, min(run.size, rows[-1][0].size) * 0.18):
            rows.append([])
        rows[-1].append(run)
    result = []
    for row in rows:
        parts = []
        for item in sorted(row, key=lambda l: l.box[0]):
            if parts:
                previous = parts[-1]
                gap = item.box[0] - previous.box[2]
                size = max(1., min(item.size, previous.size))
                if -0.4 <= gap <= max(3., size * 0.65):
                    text = previous.text + (" " if gap > size * .16 else "") + item.text
                    parts[-1] = Line(text, union([previous.box, item.box]),
                                     max(previous.size, item.size), previous.font)
                    continue
            parts.append(item)
        result.extend(parts)
    return result


def physical_table(page, table_id, pno, method, candidate):
    def local_box(box):
        return clipped(page_coordinates(box, page), page.width, page.height)

    result = {"id": table_id, "page": pno, "method": method, "bbox": local_box(candidate["bbox"]),
              "rows": candidate["rows"], "cell_bboxes": [[local_box(box) for box in row]
                                                         for row in candidate["cell_bboxes"]]}
    if candidate.get("caption_bbox"):
        result["caption_bbox"] = local_box(candidate["caption_bbox"])
    if candidate.get("cells_to_review"):
        result["cells_to_review"] = candidate["cells_to_review"]
    if candidate.get("footnotes"):
        result["footnotes"] = [{**note, "page": pno, "bbox": local_box(note["bbox"])}
                               for note in candidate["footnotes"]]
    return result


def ruled_tables(page, pno, warnings):
    tables = []
    existing_boxes = []
    def local_box(box):
        return clipped(page_coordinates(box, page), page.width, page.height)
    try:
        repaired = horizontal_tables(page)
    except Exception as exc:
        repaired = []
        warnings.append({"page": pno, "reason": "horizontal_table_extraction_failed", "detail": str(exc)})
    native = []
    try:
        for table in page.find_tables():
            rows = table.extract()
            if (rows and any(cell and cell.strip() for row in rows for cell in row)
                    and not is_url_banner(page, table.bbox, rows) and not has_plot_axes(page, table.bbox, rows)):
                native.append((table.bbox, rows))
    except Exception as exc:
        warnings.append({"page": pno, "reason": "table_extraction_failed", "detail": str(exc)})
    native, repaired = reconcile_grids(native, repaired)
    for box, rows in native:
        tables.append({"id": f"p{pno}-t{len(tables)+1}", "page": pno,
                       "bbox": local_box(box), "rows": rows})
        existing_boxes.append(box)
    for candidate in repaired:
        tables.append(physical_table(page, f"p{pno}-t{len(tables)+1}", pno, "horizontal_rules", candidate))
        existing_boxes.append(candidate["bbox"])
    try:
        for candidate in find_three_line_tables(page, existing_boxes):
            tables.append(physical_table(page, f"p{pno}-t{len(tables)+1}", pno, "three_line", candidate))
    except Exception as exc:
        warnings.append({"page": pno, "reason": "three_line_table_extraction_failed", "detail": str(exc)})
    return tables


def add_split_tables(first, second, pno, current, following, warnings):
    try:
        for pair in split_candidates(first, second):
            new = [physical_table(page, f"p{n}-t{len(tables)+1}", n, "split_three_line", candidate)
                   for page, n, tables, candidate in zip((first, second), (pno, pno+1), (current, following), pair)]
            def overlaps(table, previous):
                x, y, xx, yy = table["bbox"]
                return any(min(xx, b[2])-max(x, b[0]) > 1 and min(yy, b[3])-max(y, b[1]) > 1
                           for b in (t["bbox"] for t in previous))
            if not overlaps(new[0], current) and not overlaps(new[1], following):
                current.append(new[0])
                following.append(new[1])
    except Exception as exc:
        warnings.append({"page": pno, "reason": "split_table_extraction_failed", "detail": str(exc)})


def marginal_notices(chars, page):
    """Keep a rotated publication notice as a single marginal block, outside horizontal prose."""
    lanes = {}
    for c in chars:
        if c.get("upright", True):
            continue
        a, b = c["matrix"][:2]
        left, _, right, _ = page_coordinates((c["x0"], c["top"], c["x1"], c["bottom"]), page)
        if (abs(a) > .08*abs(b) or not b
                or not (right < .08*page.width or left > .92*page.width)):
            continue
        lanes.setdefault((round((left+right)/2), b > 0), []).append(c)
    removed, notes = set(), []
    horizontal = None
    for (_, upwards), lane in lanes.items():
        runs = []
        for c in sorted(lane, key=lambda item: item["top"]):
            if not runs or c["top"] - runs[-1][-1]["bottom"] > c["width"]:
                runs.append([])
            runs[-1].append(c)
        for run in runs:
            box = union([(c["x0"], c["top"], c["x1"], c["bottom"]) for c in run])
            text = "".join(c["text"] for c in (reversed(run) if upwards else run)).strip()
            height = box[3]-box[1]
            if height < .08*page.height:
                continue
            known_notice = re.search(r"\b(?:creative commons|licen[cs]ed under|open access article|downloaded"
                                     r" (?:on|from)|all rights reserved|publisher.s licen[cs]e)\b", text, re.I)
            alongside_prose = False
            if not known_notice and height > .30*page.height and height > 10*(box[2]-box[0]):
                # A long identifier or date strip can run beside the byline, abstract
                # and body. A plot axis instead runs beside a plot; its neighbouring
                # horizontal text does not form repeated rows of prose along the strip.
                if horizontal is None:
                    horizontal = [line for line in native_lines([ch for ch in chars if ch.get("upright", True)])
                                  if len(line.text.split()) >= 5]
                on_left = box[2]-page.mediabox[0] < page.width/2
                thirds = [set() for _ in range(3)]
                for line in horizontal:
                    y = middle_y(line)
                    gap = line.box[0]-box[2] if on_left else box[0]-line.box[2]
                    if box[1] <= y < box[3] and 0 <= gap <= .18*page.width:
                        thirds[int(3*(y-box[1])/height)].add(round(y))
                alongside_prose = all(len(band) >= 2 for band in thirds)
            if known_notice or alongside_prose:
                removed.update(id(c) for c in run)
                notes.append(Line(text, box, median(c["width"] for c in run), kind="watermark"))
    return removed, notes


def plumber_lines(page, tables, case_aliases=None):
    boxes = [table["bbox"] for table in tables]
    def outside_table(c):
        cx = (c["x0"] + c["x1"]) / 2 - page.mediabox[0]
        cy = (c["top"] + c["bottom"]) / 2 - page.mediabox[1]
        return not any(x0 <= cx <= x1 and y0 <= cy <= y1 for x0, y0, x1, y1 in boxes)
    chars = [c for c in page.dedupe_chars().chars if outside_table(c)] if boxes else page.dedupe_chars().chars
    if case_aliases:
        alternate = []
        for c in chars:
            advance = round(c["width"]/c["size"], 3) if c["size"] else None
            printed = case_aliases.get((c["fontname"], c["text"], advance))
            alternate.append({**c, "text": printed} if printed else c)
        chars = alternate
    margin_ids, notices = marginal_notices(chars, page)
    if margin_ids:
        chars = [c for c in chars if id(c) not in margin_ids]
    lines = stitch_runs(native_lines(chars))
    lines.extend(notices)
    for line in lines:
        line.box = page_coordinates(line.box, page)
    link_table_captions(lines, tables)
    return lines


def link_table_captions(lines, tables):
    captions = [(t["id"], t["caption_bbox"]) for t in tables if t.get("caption_bbox")]
    for line in lines:
        for ref, (left, top, right, bottom) in captions:
            center = (line.box[0] + line.box[2]) / 2
            if left <= center <= right and top <= middle_y(line) <= bottom:
                line.ref = ref
                break


def find_gutter(lines, width):
    """Seek recurring right-column line starts alongside independent left text at similar heights.

    A long single line covering the midpoint casts no vote. Require evidence at distinct
    heights in BOTH lanes. Score groups of right starts so paragraph indents do not split them.
    """
    candidates = [l for l in lines if prose(l)]
    if not candidates or width <= 0:
        return None
    starts = sorted((l for l in candidates if width*.34 <= l.box[0] <= width*.76),
                    key=lambda l: l.box[0])
    groups = []
    for item in starts:
        if not groups or item.box[0] - groups[-1][0].box[0] > .035*width:
            groups.append([])
        groups[-1].append(item)
    best = None
    left_bound = min(l.box[0] for l in candidates)
    for group in groups:
        right_start = median(l.box[0] for l in group)
        left = [l for l in candidates if l.box[0] < right_start - .16*width
                and l.box[0] < left_bound + .14*width]
        if len(group) < 2 or len(left) < 2:
            continue
        typical = max(5., median(l.size for l in left + group))
        # Each match must use a different physical line on each side. Use a sweep
        # to avoid pairing a centered title with several right-aligned labels.
        pairs = []
        left = sorted(left, key=middle_y)
        i = 0
        for right in sorted(group, key=middle_y):
            while i < len(left) and middle_y(left[i]) < middle_y(right) - 1.7*typical:
                i += 1
            if i < len(left) and abs(middle_y(left[i]) - middle_y(right)) <= 1.7*typical:
                pairs.append((left[i], right))
                i += 1
        if len(pairs) < 2 or max(middle_y(r) for _, r in pairs) - min(middle_y(r) for _, r in pairs) < typical:
            continue
        left_ends = sorted(l.box[2] for l, _ in pairs if l.box[2] < right_start-2)
        edge = left_ends[round((len(left_ends)-1)*.8)] if left_ends else right_start - .06*width
        split = (max(edge, right_start-width*.14) + right_start) / 2
        score = (len(pairs), len(group), -abs(split-width/2))
        if best is None or score > best[0]:
            best = (score, split, pairs)
    if best is None:
        return None
    _, split, pairs = best
    # The most frequent right-hand start can be the continuation indent of
    # a bibliography. Its numbered first lines belong to that same column.
    right_start = median(r.box[0] for _, r in pairs)
    left_ends = sorted(l.box[2] for l, _ in pairs if l.box[2] < right_start-2)
    if left_ends:
        left_edge = left_ends[round((len(left_ends)-1)*.8)]
        leaders = sorted((line for line in lines if line.kind == "text" and left_edge+2 < line.box[0] < right_start
                          and numbered_prefix(line.text) is not None), key=middle_y)
        for a, b in zip(leaders, leaders[1:]):
            if (abs(a.box[0]-b.box[0]) < 2 and middle_y(b)-middle_y(a) > a.size*.8
                    and numbered_prefix(b.text) == numbered_prefix(a.text)+1):
                split = min(split, (left_edge + min(a.box[0], b.box[0]))/2)
                break
    return split, pairs


QUANTITY_UNIT = re.compile(
    r"^(?:[munpµμkMG]?(?:V|A|W|Hz|Pa|J|K|F|T|Ω)|[munpµμk]?(?:m|s|g|mol|L)|%|°[CF])(?:\b|\s|$)")


def classify(line, body_size):
    if line.kind != "text":
        return line.kind
    text = line.text
    if line.table_reference:
        return "text"
    if TABLE_LABEL.match(text) or FIGURE_LABEL.match(text):
        return "caption"
    if re.fullmatch(r"[+-]?\d+(?:\.\d+)?%?", text):
        return "numeric_label"
    if ("=" in text or any(c in text for c in "∫∑√")) and len(text.split()) < 18 and len(text) < 100:
        return "equation_candidate"
    match = re.match(r"^(\d+(?:\.\d+)*)\.?\s+([^\d].*)$", text)
    emphasized = re.search(r"bold|italic|oblique|black|heavy", line.font, re.I)
    numbered = ((match and not QUANTITY_UNIT.match(match[2]) and
                 (not match[1].startswith("0") or emphasized or line.size > 1.19*body_size))
                or re.match(r"^第[一二三四五六七八九十\d]+[章节]", text))
    named = re.fullmatch(r"abstract|references|introduction|conclusions?|methods|results|discussion|acknowledg(?:e)?ments|摘要|参考文献|引言|方法|结论", text, re.I)
    if named or REFERENCE_TITLE.fullmatch(text) or BACK_TITLE.fullmatch(text) or (len(text) < 140 and (line.size > 1.19*body_size or numbered
            or (re.search(r"bold|black|heavy", line.font, re.I) and len(text) < 95))):
        return "heading"
    return "text"


def table_captions(lines):
    """Associate an explicit table caption with one nearby, horizontally aligned grid."""
    pairs = {}
    grids = {line.ref: line for line in lines if line.kind == "table"}
    claimed = set()
    for line in lines:
        if line.kind == "text" and line.ref in grids:
            table = grids[line.ref]
            pairs[id(line)] = (table, middle_y(line) < middle_y(table))
            claimed.add(line.ref)
    for caption in lines:
        if id(caption) in pairs or caption.table_reference or not TABLE_LABEL.match(caption.text):
            continue
        x0, y0, x1, y1 = caption.box
        choices = []
        for table in grids.values():
            if table.ref in claimed:
                continue
            tx0, ty0, tx1, ty1 = table.box
            x_overlap = min(x1, tx1) - max(x0, tx0)
            if x_overlap < .35 * min(x1-x0, tx1-tx0):
                continue
            before = y1 <= ty0
            a, b = (y1, ty0) if before else (ty1, y0)
            if not 0 <= b-a <= max(9, 3*caption.size):
                continue
            if any(prose(line) and a < middle_y(line) < b
                   and min(tx1, line.box[2]) > max(tx0, line.box[0]) for line in lines):
                continue
            choices.append((b-a, table, before))
        choices.sort(key=lambda c: c[0])
        if choices and (len(choices) == 1 or choices[1][0]-choices[0][0] > caption.size):
            _, table, above = choices[0]
            pairs[id(caption)] = (table, above)
    return pairs


SUPPLEMENT_PHRASE = r"(?:supplementary|supplemental)(?:\s+(?:information|materials?|data))?"
TABLE_REFERENCE_LEAD = re.compile(r"(?:[(（]\s*(?:" + SUPPLEMENT_PHRASE + r")?|"
                                  r"\b(?:see|in|from|refer to)(?:\s+the)?(?:\s+" + SUPPLEMENT_PHRASE + r")?)\s*$", re.I)


def mark_table_mentions(lines):
    """Recognize a reference by its predicate, closing bracket, or the preceding physical line."""
    for line in lines:
        marker = TABLE_LABEL.match(line.text)
        if not marker or line.ref:
            continue
        tail = line.text[marker.end():]
        if PROSE_REFERENCE.match(tail):
            line.table_reference = True
            continue
        # A labelled table can have its own short heading above it. Look for an
        # unfinished phrase in the same column and typeface, not just nearby text.
        for prev in lines:
            if (prev.kind != "text" or prev.font != line.font or abs(prev.size-line.size) > .16*line.size
                    or abs(prev.box[0]-line.box[0]) > 2.5*line.size
                    or not .65*line.size <= middle_y(line)-middle_y(prev) <= 1.8*line.size):
                continue
            if TABLE_REFERENCE_LEAD.search(prev.text):
                line.table_reference = True
                break


FIGURE_LABEL = re.compile(r"^(?:fig(?:ure)?\.?|图)\s*S?\d+(?:[.-]\d+)*[a-z]?", re.I)
FIGURE_SUBJECT = re.compile(
    r"^(?:\s*(?:and|or|[,–−-])\s*(?:\d+[a-z]?|[a-z]))*\s+"
    r"(?:shows?|illustrates?|presents?|depicts?|displays?|compares?|demonstrates?|summari[sz]es?)\b|"
    r"^\s*(?:显示|表明|展示|可见)", re.I)


def caption_column(lines, label, *, continuation=False):
    """Follow one caption column by physical baselines, keeping inline fragments in x order."""
    size, start = label.size, middle_y(label)
    below = sorted((l for l in lines if l.kind == "text" and middle_y(l) >= start - .55*size),
                   key=middle_y)
    rows = []
    for line in below:
        if not rows or middle_y(line) - middle_y(rows[-1][0]) > .55*size:
            rows.append([])
        rows[-1].append(line)
    selected = []
    previous_y, left_edge = start, None
    for row in rows:
        row.sort(key=lambda l: l.box[0])
        main = max(row, key=lambda l: len(l.text))
        baseline = middle_y(main)
        if not selected:
            if abs(baseline - start) > .6*size or (not continuation and label not in row):
                break
            left_edge = row[0].box[0]
        elif baseline - previous_y > 1.65*size or abs(row[0].box[0] - left_edge) > 2.2*size:
            break
        if (abs(main.size - size) > .12*size or
                any(l is not label and classify(l, size) == "caption" for l in row)):
            break
        selected.extend(row)
        previous_y = baseline
    return selected


def figure_captions(lines, gutter, body_size):
    """Find separate caption bands beneath illustrations, including captions set in two columns."""
    groups, members, references = {}, set(), set()
    for label in lines:
        marker = FIGURE_LABEL.match(label.text)
        if not marker or id(label) in members:
            continue
        size = label.size
        nearby = [l for l in lines if l.kind == "image"
                  and -.25*size <= label.box[1] - l.box[3] <= 3*size
                  and l.box[0] - 2*size <= label.box[0] <= l.box[2] + size]
        picture = min(nearby, key=lambda l: abs(label.box[1] - l.box[3]), default=None)
        marker_y = middle_y(label)
        if picture is None and FIGURE_SUBJECT.match(label.text[marker.end():]) and any(
                prose(l) and l.font == label.font and abs(l.size - size) < .1*size
                and abs(l.box[0] - label.box[0]) <= 2.5*size
                and .65*size <= middle_y(l) - marker_y <= 1.8*size for l in lines):
            references.add(id(label))
            continue
        # A wrapped paragraph may put a figure citation at the start of a line.
        # Look for the preceding line of body prose on the same column baseline grid.
        if picture is None and len(label.text[marker.end():].split()) >= 3 and any(
                prose(l) and len(l.text.split()) >= 4 and l.font == label.font
                and abs(l.size - size) < .1*size and abs(l.box[0] - label.box[0]) < 2.5*size
                and .65*size <= marker_y - middle_y(l) <= 1.65*size for l in lines):
            references.add(id(label))
            continue
        # Vector artwork and Poppler's text-only backend may provide no image box.
        # In that case require visibly smaller print than the surrounding prose.
        # On a page filled with axis labels, their small type can dominate
        # the size estimate. A printed caption separator supplies direct evidence.
        caption_separator = label.text[marker.end():].lstrip().startswith(("|", "｜"))
        if picture is None and size >= .95*body_size and not caption_separator:
            continue
        full = gutter is None or any(
            l.kind == "text" and abs(middle_y(l) - marker_y) <= .55*size
            and l.box[0] < gutter - size and l.box[2] > gutter + size for l in lines)
        on_left = gutter is not None and label.box[0] < gutter
        lane = lines if full else [l for l in lines if (l.box[0] < gutter) == on_left]
        parts = caption_column(lane, label)
        if not parts:
            continue
        columns = [(l, "full" if full else "left" if on_left else "right") for l in parts]
        split_caption = False
        if not full and on_left and (picture is None or picture.box[2] > gutter + 2*size):
            right = [l for l in lines if l.box[0] >= gutter]
            # A right column already running past the label belongs to another flow.
            if not any(l.kind == "text" and marker_y-1.8*size < middle_y(l) < marker_y-.55*size
                       for l in right):
                other = caption_column(right, label, continuation=True)
                if other and (size < .95*body_size or
                              abs(middle_y(parts[-1]) - middle_y(other[-1])) < 1.8*size):
                    columns.extend((l, "right") for l in other)
                    split_caption = True
        if len(columns) > 1:
            group_ids = {id(l) for l, _ in columns}
            if not members.isdisjoint(group_ids):
                continue
            first = next(l for l in lines if id(l) in group_ids)
            groups[id(first)] = (columns, full or split_caption)
            members.update(group_ids)
    return groups, members, references


def centered_band_heading(item, lines, pairs, width, body_size):
    """A page-centered heading can fall wholly on one side of an off-center gutter."""
    x0, top, x1, bottom = item.box
    if classify(item, body_size) != "heading" or abs((x0+x1)/2 - width/2) > .025 * width:
        return False
    # Require real two-column rows on BOTH sides of the proposed break.
    # A centered title on a flyleaf or a caption after the last column cannot
    # establish a new two-column section below it.
    above = any(max(left.box[3], right.box[3]) < top for left, right in pairs)
    below = any(min(left.box[1], right.box[1]) > bottom for left, right in pairs)
    if not (above and below):
        return False
    # If text or a layout object in the opposite column continues beside the
    # heading, both belong to the current band. Look for a page-wide white gap.
    clearance = .7 * body_size
    return not any(other is not item and other.box[3] > top - clearance
                   and other.box[1] < bottom + clearance for other in lines)


def centered_title_run(lines, spans, width, height, body_size):
    """Find a centered title stack in physical line order before splitting the columns."""
    def center(line):
        return (line.box[0] + line.box[2]) / 2

    def eligible(line):
        if not prose(line) or abs(center(line) - width/2) > .035 * width:
            return False
        kind = classify(line, body_size)
        if not line.font and kind == "text":
            # Poppler supplies ink heights instead of font names and point sizes.
            return line.size >= 1.05 * body_size
        return kind == "heading"

    for index, lead in enumerate(lines):
        if lead.box[1] > .32 * height:
            break
        if (id(lead) not in spans or not eligible(lead) or lead.box[2]-lead.box[0] < .30 * width
                or title_boundary(lead.text)):
            continue
        run = [lead]
        for line in lines[index+1:]:
            advance = middle_y(line) - middle_y(run[-1])
            if (not .65 * lead.size <= advance <= 1.8 * lead.size or not eligible(line)
                    or line.font != lead.font or abs(line.size - lead.size) > .4
                    or abs(center(line) - center(lead)) > min(lead.size, .025 * width)
                    or title_boundary(line.text) or re.fullmatch(
                        r"(?:\d+(?:\.\d+)*\.?\s+)?(?:introduction|methods|results|discussion|"
                        r"conclusions?|引言|方法|结论)", line.text.strip(), re.I)):
                break
            run.append(line)
        if len(run) < 2 or all(id(line) in spans for line in run):
            continue
        # A simultaneous label or a separate column on the same baseline is
        # evidence against a page-wide title, even if its center happens to fit.
        ids = {id(line) for line in run}
        first_y, last_y = middle_y(lead), middle_y(run[-1])
        if any(id(other) not in ids and first_y - .5*lead.size <= middle_y(other)
               <= last_y + .5*lead.size for other in lines):
            continue
        if not lead.font:
            # With estimated sizes demand whitespace separating the entire stack
            # from surrounding text and reject a competing, more prominent header.
            if any(id(other) not in ids and other.box[3] > lead.box[1] - lead.size
                   and other.box[1] < run[-1].box[3] + lead.size for other in lines):
                continue
            if any(id(other) not in ids and other.box[1] < .32 * height
                   and classify(other, body_size) == "heading"
                   and (other.size > 1.19 * lead.size or
                        (other.box[1] < lead.box[1] and other.size > lead.size + .4))
                   for other in lines):
                continue
        return ids
    return set()


def ordered_page(lines, pno, width, height, warnings):
    visible = []
    for line in lines:
        box = clipped(line.box, width, height)
        if box[0] < box[2] and box[1] < box[3]:
            visible.append(line)
        else:
            warnings.append({"page": pno, "reason": "outside_media_or_zero_area",
                             "source_bbox": [round(v, 2) for v in line.box]})
    lines = visible
    lines.sort(key=lambda l: (l.box[1], l.box[0]))
    mark_table_mentions(lines)
    native_text = [l for l in lines if prose(l)]
    body_size = median(l.size for l in native_text) if native_text else 10.
    found = find_gutter(lines, width)
    gutter, pairs = found or (None, [])
    conflicts = set()
    # Retain independent original runs where bounding boxes physically overlap.
    # A narrow x/y overlap can simply reflect italic overhang or a subscript.
    active = []
    for item in native_text:
        a = item.box
        active = [other for other in active if other.box[3] > a[1]]
        for other in active:
            b = other.box
            x_overlap = min(a[2], b[2]) - max(a[0], b[0])
            y_overlap = min(a[3], b[3]) - max(a[1], b[1])
            if x_overlap > max(6., min(item.size, other.size)) and y_overlap > .5 * min(a[3]-a[1], b[3]-b[1]):
                conflicts.update((id(item), id(other)))
        active.append(item)
    spans = set()
    if found:
        start = min(middle_y(l) for pair in pairs for l in pair)
        end = max(middle_y(l) for pair in pairs for l in pair)
        right_start = median(r.box[0] for _, r in pairs)
        for item in lines:
            x0, _, x1, _ = item.box
            crossing = x0 < gutter < x1
            shares_row = id(item) in conflicts
            overflows_in_body = x1 > width + 1 and start-body_size <= middle_y(item) <= end+body_size
            fits_left_object = item.kind in ("table", "image") and x1 < right_start - 1
            if shares_row or overflows_in_body or fits_left_object:
                continue
            # The estimated gutter is a point, while the actual gap can be wide.
            # A heading can reach that point from the left while the right column
            # plainly continues on the same row.
            if crossing and x1 <= right_start and classify(item, body_size) == "heading":
                if any(other is not item and prose(other) and other.box[0] >= gutter
                       and other.box[1] < item.box[3] and other.box[3] > item.box[1]
                       for other in lines):
                    continue
            if crossing or centered_band_heading(item, lines, pairs, width, body_size):
                spans.add(id(item))
        # A detached illustration/table apparatus below a completed pair of columns
        # comes after BOTH columns. Require a vertical break and no subsequent prose.
        tail = [l for l in lines if middle_y(l) > end+body_size]
        if (tail and min(l.box[1] for l in tail) > end+2*body_size
                and any(l.kind in ("table", "image") for l in tail)
                and all(classify(l, body_size) in ("caption", "numeric_label", "equation_candidate",
                                                    "table", "image") for l in tail)):
            spans.update(id(l) for l in tail)
    title_run = centered_title_run(lines, spans, width, height, body_size) if pno == 1 and found else set()
    spans.update(title_run)
    caption_groups, figure_parts, figure_references = figure_captions(lines, gutter, body_size)
    sequence = []
    band = []
    def flush():
        if not band:
            return
        for column in ("left", "right"):
            sequence.extend((item, column) for item in band
                            if (item.box[0] < gutter) == (column == "left"))
        band.clear()
    for item in lines:
        if id(item) in figure_parts:
            if id(item) in caption_groups:
                columns, spans_page = caption_groups[id(item)]
                if spans_page:
                    flush()
                    sequence.extend(columns)
                else:
                    band.extend(l for l, _ in columns)
        elif gutter is None:
            sequence.append((item, "full"))
        elif id(item) in spans:
            flush()
            sequence.append((item, "full"))
        else:
            band.append(item)
    flush()
    related = table_captions(lines)
    if related:
        # Move the whole caption beside its table, preserving wrapped lines on either side.
        caption_lines = {}
        for line in lines:
            if id(line) in related:
                table, above = related[id(line)]
                caption_lines.setdefault((id(table), above), []).append(line)
        ordered = []
        for line, col in sequence:
            if id(line) not in related:
                ordered.extend((c, col) for c in caption_lines.get((id(line), True), []))
                ordered.append((line, col))
                ordered.extend((c, col) for c in caption_lines.get((id(line), False), []))
        sequence = ordered
    # PDF runs at the same baseline may put an author's accent slightly above a
    # separately printed list number. Put that number before its adjacent text.
    for i, (label, lane) in enumerate(sequence):
        if i and BIB_NUMBER.fullmatch(label.text):
            first, prior_lane = sequence[i-1]
            if (prior_lane == lane and prose(first) and 0 <= first.box[0]-label.box[2] <= 3*label.size
                    and abs(middle_y(label)-middle_y(first)) < .45*label.size):
                sequence[i-1:i+1] = [sequence[i], sequence[i-1]]
    # References and the closing body can have separate typesetting in adjacent
    # columns. Use sustained lines of prose to estimate the size in each lane.
    lane_sizes = {}
    if gutter is not None:
        for col in ("left", "right"):
            sizes = [l.size for l, lane in sequence if lane == col and prose(l)
                     and len(l.text) >= 32 and id(l) not in figure_parts]
            if len(sizes) >= 6:
                lane_sizes[col] = max(body_size, median(sizes))
    blocks = []
    for item, column in sequence:
        bid = f"p{pno}-b{len(blocks)+1}"
        box = clipped(item.box, width, height)
        kind = classify(item, lane_sizes.get(column, body_size))
        if id(item) in figure_parts:
            kind = "caption"
        elif id(item) in figure_references:
            kind = "text"
        block = {"id": bid, "page": pno, "kind": kind, "column": column,
                 "bbox": box, "text": item.text}
        if item.table_reference:
            block["table_reference"] = True
        if id(item) in title_run and not item.font:
            block["kind"] = "title"
        if item.kind == "table":
            block["table_id"] = item.ref
        elif item.vector_evidence:
            block["vector_evidence"] = item.vector_evidence
        elif item.kind == "text":
            block["font_size"] = round(item.size, 2)
            if item.font:
                block["font_name"] = item.font
            if id(item) in related:
                block["kind"] = "caption"
                block["table_id"] = related[id(item)][0].ref
        reasons = []
        if id(item) in conflicts:
            reasons.append("overlapping_text")
        if any(abs(v - c) > 1 for v, c in zip(item.box, box)):
            reasons.append("text_outside_page" if item.kind == "text" else "object_outside_page")
        if reasons:
            block["uncertainties"] = reasons
        blocks.append(block)
    for reason in ("overlapping_text", "text_outside_page", "object_outside_page"):
        ids = [b["id"] for b in blocks if reason in b.get("uncertainties", ())]
        if ids:
            warnings.append({"page": pno, "reason": reason, "block_ids": ids})
    has_text = any(l.kind == "text" and l.text.strip() for l in lines)
    if not has_text and not any(item.kind == "table" for item in lines):
        warnings.append({"page": pno, "reason": "no_readable_text_layer"})
    return {"page": pno, "width": round(width, 2), "height": round(height, 2),
            "layout": "two-column" if found else "single-column" if has_text else "no-text",
            "gutter_x": round(gutter, 2) if found else None, "blocks": blocks}


def read_plumber(path, warnings, pdfplumber):
    pages, tables = [], []
    with pdfplumber.open(path) as pdf:
        local_tables = ruled_tables(pdf.pages[0], 1, warnings) if pdf.pages else []
        for pno, page in enumerate(pdf.pages, 1):
            following = []
            if pno < len(pdf.pages):
                next_page = pdf.pages[pno]
                following = ruled_tables(next_page, pno+1, warnings)
                add_split_tables(page, next_page, pno, local_tables, following, warnings)
            try:
                lines = plumber_lines(page, local_tables)
                for image in page.images:
                    box = (image["x0"], image["top"], image["x1"], image["bottom"])
                    lines.append(Line("", page_coordinates(box, page), 0., kind="image"))
            except Exception as exc:
                warnings.append({"page": pno, "reason": "page_read_error", "detail": str(exc)})
                lines = []
            try:
                labels = [l for l in lines if (marker := FIGURE_LABEL.match(l.text))
                          and not FIGURE_SUBJECT.match(l.text[marker.end():])]
                for diagram in vector_diagrams(page, labels, lines):
                    local_tables = [t for t in local_tables if t.get("method") or not any(
                        inside(t["bbox"], node["bbox"], 3) for node in diagram["nodes"])]
                    lines = [l for l in lines if l.kind != "text" or not diagram_label(l, diagram)]
                    lines.append(Line("", tuple(diagram["bbox"]), 0., kind="image", vector_evidence=diagram))
                for art in mixed_artwork(page, labels, lines, local_tables):
                    if any(l.vector_evidence and inside(l.box, art["bbox"]) for l in lines):
                        continue
                    label_boxes = {tuple(label["bbox"]) for label in art["labels"]}
                    rasters = {tuple(m["bbox"]) for m in art["components"] if m["kind"] == "image"}
                    lines = [l for l in lines if tuple(round(v, 2) for v in l.box) not in
                             (label_boxes if l.kind == "text" else rasters if l.kind == "image" else ())]
                    lines.append(Line("", tuple(art["bbox"]), 0., kind="image", vector_evidence=art))
            except Exception as exc:
                warnings.append({"page": pno, "reason": "vector_diagram_extraction_failed", "detail": str(exc)})
            lines.extend(Line("", tuple(t["bbox"]), 0., kind="table", ref=t["id"]) for t in local_tables)
            one_page = ordered_page(lines, pno, float(page.width), float(page.height), warnings)
            try:
                add_panel_artwork(page, one_page, local_tables)
            except Exception as exc:
                warnings.append({"page": pno, "reason": "panel_artwork_check_unavailable", "detail": str(exc)})
            if page.cropbox != page.mediabox:
                one_page["crop_bbox"] = clipped(page_coordinates(page.cropbox, page), page.width, page.height)
            tables.extend(local_tables)
            pages.append(one_page)
            page.close()
            local_tables = following
    return pages, tables


def layout_line(words, group):
    boxes = [(w["x0"], w["top"], w["x1"], w["bottom"]) for w in words]
    size = group.get("size") or median(b[3]-b[1] for b in boxes)
    text = group.get("text") if len(words) == len(group["words"]) else None
    if text is None:
        text = " ".join(w["text"] for w in words)
    return Line(text, union(boxes), size, group.get("font") or "")


def positioned_pages(geometry, renderer, warnings):
    pages, tables = [], []
    for page in geometry:
        n, width, height = page["page"], page["width"], page["height"]
        groups = page["lines"]
        lines = [layout_line(g["words"], g) for g in groups]
        page_size_source = None
        page_renderer = renderer
        if page.get("bbox_page_header"):
            size = None
            if renderer is not None:
                try:
                    size = renderer.displayed_size_hint(n, width, height)
                except (OSError, ValueError, RuntimeError) as exc:
                    page_renderer = None
                    warnings.append({"page": n, "reason": "page_size_not_verified", "detail": str(exc)})
            if size:
                width, height = size
                page_size_source = "checked_against_render"
            else:
                page_size_source = "bbox_header_unverified"
                if any(line.box[2] > width+1 or line.box[3] > height+1 for line in lines):
                    warnings.append({"page": n, "reason": "check_displayed_mediabox_orientation"})
        local_tables = []
        table_labels = [line for line in lines if TABLE_LABEL.match(line.text)]
        if table_labels:
            rules = page["rules"]
            if not rules and page_renderer is not None:
                try:
                    rules = page_renderer.horizontal_rules(n, width, height)
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                    warnings.append({"page":n, "reason":"table_render_unavailable", "detail":str(exc)})
            if rules:
                words = [w for group in groups for w in group["words"]]
                local_tables = infer_tables(words, rules, width, height, n)
            if not local_tables:
                warnings.append({"page":n, "field":"tables", "reason":"table_grid_not_verified"})
        if local_tables:
            # The structural table block owns its cell text. Keep other text from the same line.
            lines = []
            for group in groups:
                others = []
                for w in group["words"]:
                    x, y = (w["x0"]+w["x1"])/2, (w["top"]+w["bottom"])/2
                    if not any(t["bbox"][0] <= x <= t["bbox"][2] and
                               t["bbox"][1] <= y <= t["bbox"][3] for t in local_tables):
                        others.append(w)
                if others:
                    lines.append(layout_line(others, group))
            link_table_captions(lines, local_tables)
        for t in local_tables:
            lines.append(Line("", tuple(t["bbox"]), 0., kind="table", ref=t["id"]))
        for box in page["images"]:
            lines.append(Line("", box, 0., kind="image"))
        parsed = ordered_page(lines, n, width, height, warnings)
        if page_size_source:
            parsed["page_size_source"] = page_size_source
        if page.get("geometry_unit"):
            parsed["geometry_unit"] = page["geometry_unit"]
        if page.get("text_source") == "ocr":
            parsed["text_source"] = "ocr"
            for block in parsed["blocks"]:
                if block["text"] or block["kind"] == "table":
                    block["text_source"] = "ocr"
        if not page["images"] and any(b["kind"] == "caption" and FIGURE_LABEL.match(b["text"]) for b in parsed["blocks"]):
            warnings.append({"page":n, "field":"figures", "reason":"figure_box_needs_source_evidence"})
        pages.append(parsed)
        tables.extend(local_tables)
    return pages, tables



def mark_margins(pages):
    repeats = {}
    def signature(b):
        return re.sub(r"\d+", "#", b["text"].casefold()).strip()
    def margin(b, pg):
        if b["bbox"][3] <= .075 * pg["height"]:
            return "header"
        if b["bbox"][1] >= .925 * pg["height"]:
            return "footer"
        return None
    for pg in pages:
        for b in pg["blocks"]:
            side = margin(b, pg)
            if side and b["text"]:
                repeats.setdefault((side, signature(b)), set()).add(pg["page"])
    for pg in pages:
        for b in pg["blocks"]:
            side = margin(b, pg)
            if side and b["text"] and len(repeats.get((side, signature(b)), ())) >= 2:
                b["kind"] = side


def looks_like_byline(text):
    """Recognize an explicit byline or a list of personal names in title-sized type."""
    if re.match(r"^(?:(?i:authors?)\s*[:：]|[Bb]y\s+[A-Z]|作者\s*[:：])", text):
        return True
    # A conjunction alone is also common in scientific titles ("X and Y").
    if not re.search(r"[,;]|\b[A-Z]\.|[†‡]", text):
        return False
    parts = re.split(r"\s*(?:,|;|&|\band\b)\s*", text.strip())
    if len(parts) < 2:
        return False
    name_token = r"(?:[A-ZÀ-ÖØ-Þ][\w’'\-]*\.?|de|van|von)"
    return all(re.fullmatch(rf"{name_token}(?:\s+{name_token}){{1,4}}[\d*†‡]*", p)
               for p in parts)


def title_boundary(text):
    return looks_like_byline(text) or bool(REFERENCE_TITLE.fullmatch(text.strip()) or re.fullmatch(
        r"abstract|key\s?words|摘要|关键词", text.strip(), re.I))


WRAPPER_NOTICE = re.compile(
    r"\b(?:repositor(?:y|ies)|cover\s*(?:sheet|page)|technical report\s+(?:no\.?\s*)?[\w.-]*\d|"
    r"this (?:is (?:an? |the )?)?(?:accepted|author['’]?s?) manuscript|document version\s*:|"
    r"to cite this version|citation for (?:the )?published version|to be published in|downloaded from|"
    r"institutional archive|open[- ]access archive|archive ouverte)\b|"
    r"机构知识库|资料库封面|期刊封面|下载信息", re.I)
OPENING_HEADING = re.compile(r"^(?:\d+\.?\s*)?(?:introduction|引言|绪论)\s*$", re.I)
ADMIN_HEADING = re.compile(
    r"^(?:(?:legal\s+)?disclaimer|(?:legal|copyright|licen[cs](?:e|ing)) notice|copyright(?: page)?|"
    r"免责声明|版权声明)(?:\s*[:：])?$", re.I)
PUBLISHER_LABEL = re.compile(
    r"^(?:original (?:paper|research|article)|research (?:paper|article)|open access|article|"
    r"abstract|references|key\s?words|摘要|参考文献)\s*$", re.I)


def title_key(blocks):
    return "".join(unicodedata.normalize("NFKC", b["text"]).casefold().replace("\u00ad", "")
                   for b in blocks).translate(str.maketrans("", "", " \n\r\t"))


def citation_sidebar(page, title_line):
    """Locate a narrow bibliographic sidebar beside a prominent article heading."""
    left, top, right, bottom = title_line["bbox"]
    size = title_line["font_size"]
    if right-left < .25*page["width"] or top > .45*page["height"]:
        return False
    return any(b.get("font_size") and b["font_size"] < .8*size
               and b["bbox"][2] + .5*size < left
               and top-2*size <= b["bbox"][1] <= bottom+3*size
               and re.match(r"^(?:cite (?:this(?: (?:article|paper))?|as)|citation)\s*[:：]", b["text"], re.I)
               for b in page["blocks"])


def page_title_blocks(page, cover_titles):
    # Publisher navigation and a journal masthead can use larger type than the
    # paper itself. A homepage/contents notice locates the end of that banner.
    banner_end = max((b["bbox"][3] for b in page["blocks"] if b["bbox"][1] < .23*page["height"]
                      and re.match(r"^(?:journal homepage\s*:|contents lists? available (?:at|on)\b)",
                                   b["text"].strip(), re.I)), default=0)
    if cover_titles:
        # A manuscript title can be set in ordinary text, with a larger journal
        # banner or diagonal watermark. Verify its full wording on this page.
        for b in page["blocks"]:
            if (b["kind"] not in ("text", "heading", "title") or
                    not banner_end <= b["bbox"][1] < .50*page["height"]):
                continue
            key = title_key([b])
            if len(key) >= 4 and any(hint.startswith(key) for hint in cover_titles):
                items = title_stack(page, b, allow_text=True)
                for end in range(1, len(items) + 1):
                    if title_key(items[:end]) in cover_titles:
                        return items[:end]
    # Citation metadata beside a large heading locates the article's own
    # column even when an unrelated masthead above it uses a larger font.
    headings = [b for b in page["blocks"] if b["kind"] in ("heading", "title") and
                banner_end <= b["bbox"][1] < .45*page["height"] and not PUBLISHER_LABEL.match(b["text"].strip())
                and not REFERENCE_TITLE.fullmatch(b["text"].strip())]
    candidates = [b for b in headings if citation_sidebar(page, b)] or [
        b for b in headings if b["column"] in ("full", "left") and
        (banner_end or b["bbox"][1] < .32*page["height"])]
    if not candidates:
        return []
    first = next((b for b in candidates if b["kind"] == "title"), None)
    if first is None:
        first = max(candidates, key=lambda b: (b.get("font_size", 0), -b["bbox"][1]))
    if re.match(r"^\d+[.\s]", first["text"]) or OPENING_HEADING.match(first["text"]):
        return []
    return title_stack(page, first)


def title_stack(page, first, *, allow_text=False):
    kinds = ("heading", "title", "text") if allow_text else ("heading", "title")
    items = [first]
    sidebar_edge = first["bbox"][0] - .3*first["font_size"] if citation_sidebar(page, first) else 0
    for b in page["blocks"][page["blocks"].index(first)+1:]:
        prev = items[-1]
        if b["bbox"][2] <= sidebar_edge:
            continue
        # A publisher may put a smaller article-type label beside the title.
        # Skip a disjoint sidebar only while it overlaps a confirmed title line.
        if (b["bbox"][2] < first["bbox"][0] and b.get("font_size", 0) < .85*first["font_size"]
                and b["bbox"][1] < prev["bbox"][3] and b["bbox"][3] > prev["bbox"][1]):
            continue
        first_center = (first["bbox"][0]+first["bbox"][2])/2
        current_center = (b["bbox"][0]+b["bbox"][2])/2
        aligned = min(abs(current_center-first_center), abs(b["bbox"][0]-first["bbox"][0]))
        # A raised glyph can make the ink bounds of two distinct baselines
        # overlap. Measure the vertical advance between line centres in ems.
        line_advance = (b["bbox"][1] + b["bbox"][3] - prev["bbox"][1] - prev["bbox"][3]) / 2
        font_size = first["font_size"]
        crosses_lane = b["column"] != first["column"]
        if (b["kind"] not in kinds or
                abs(b.get("font_size", 0)-first.get("font_size", 0)) > .4 or
                not .65*font_size <= line_advance <= 1.8*font_size or
                aligned > .08*page["width"] or title_boundary(b["text"])):
            break
        if crosses_lane and (first["column"] != "full" or aligned > font_size or
                any(other is not b and other not in items and other["text"] and other["bbox"][2] > sidebar_edge and other["bbox"][1] < b["bbox"][3]
                    and other["bbox"][3] > b["bbox"][1] for other in page["blocks"])):
            break
        items.append(b)
    return items


def article_opening(pages):
    """Inspect only the leading material. Never search past the first article's body."""
    fallback = None
    cover_titles = set()
    passed_notice = False
    for page in pages:
        blocks = [b for b in page["blocks"] if b["text"].strip() and b["kind"] not in ("header", "footer")]
        if not blocks:
            continue
        items = page_title_blocks(page, cover_titles)
        has_opening = any(OPENING_HEADING.match(b["text"]) or
                          re.match(r"^a\s*b\s*s\s*t\s*r\s*a\s*c\s*t\s*(?:$|[:.—–-])|^摘\s*要(?:$|\s|[:：])",
                                   b["text"].strip(), re.I) for b in blocks)
        # A separate legal sheet may follow the repository's bibliographic
        # cover. Match its leading heading, not a copyright footer in a paper.
        first = next((b for b in blocks if b["kind"] != "numeric_label"), blocks[0])
        if not has_opening and ADMIN_HEADING.fullmatch(first["text"].strip()):
            fallback = None
            passed_notice = True
            continue
        # A repository name in genuine article prose is insufficient to skip
        # the page. Match the wrapper before its contents, or on sparse sheets.
        word_count = sum(len(b["text"].split()) for b in blocks)
        wrapper = not has_opening and any(WRAPPER_NOTICE.search(b["text"]) for b in blocks
                                         if word_count < 220 or b["bbox"][1] < .22*page["height"])
        if wrapper:
            if items:
                cover_titles.add(title_key(items))
            continue
        if not items:
            # A page of body text without a title can be a partial manuscript.
            # Do not replace its identity with a later article in the file.
            break
        key = title_key(items)
        if passed_notice and not has_opening:
            # Beyond an administrative notice demand article evidence; a
            # subsequent body section alone cannot establish the front page.
            title_end = items[-1]["bbox"][3]
            has_affiliation = any(title_end < b["bbox"][1] < title_end + .25*page["height"]
                                  and ORGANIZATION.search(b["text"]) for b in blocks)
            if key not in cover_titles or not has_affiliation:
                break
        if fallback is not None:
            # An unlabelled cover sometimes repeats just the title. Prefer the
            # publisher spelling only when a matching title leads into the article.
            if has_opening and key == fallback[2]:
                return page, items
            break
        fallback = (page, items, key)
        cover_titles.add(key)
        if has_opening or word_count >= 220:
            break
    return fallback[:2] if fallback else (None, [])


def identify_title(pages):
    page, items = article_opening(pages)
    for b in items:
        b["kind"] = "title"
    # Keep original glyphs in the source blocks, expand presentation ligatures
    # in the searchable title without altering scientific symbols or subscripts.
    ligatures = str.maketrans({"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi",
                               "ﬄ": "ffl", "ﬅ": "st", "ﬆ": "st"})
    title = " ".join(" ".join(b["text"].split()) for b in items).translate(ligatures)
    if items and title.endswith(("†", "‡")) and any(
            b["bbox"][1] > items[-1]["bbox"][3] and re.match(
                rf"^{re.escape(title[-1])}\s+\w", b["text"]) for b in page["blocks"]):
        title = title[:-1].rstrip()
    return page, title, [b["id"] for b in items]


# Author and institution roles are assigned after finding the title. Their source
# blocks keep their original text, coordinates, order and IDs in both backends.
ORGANIZATION = re.compile(
    r"\b(?:universit\w*|institut(?:e)?|department|faculty|school|laborator(?:y|ies)|"
    r"college|academy|hospital|corporation|directorate|research cent(?:er|re)|program(?:me)?)\b|大学|研究所|学院", re.I)
FRONTMATTER_STOP = re.compile(
    r"^(?:abstract\b|key\s?words\b|received\b|accepted\b|published\b|copyright\b|"
    r"introduction\b|references\b|editor(?:ial)?\b|journal\b|摘要|关键词|参考文献|©)", re.I)
MARKER = re.compile(r"^(\d{1,2}(?!\d)|[a-z](?=\s|$))(?:[.)](?=\s|$))?\s*(?![.\d])")
RAISED_MARK = re.compile(r"(?:[a-z]{1,3}|\d{1,2})(?:\s*,\s*(?:[a-z]{1,3}|\d{1,2}))*"
                        r"(?:\s*,?\s*(?:[*∗]+|[†‡]+))?|[*∗]+|[†‡]+")


def printed_rows(blocks):
    rows = []
    for b in sorted(blocks, key=lambda b: sum(b["bbox"][1::2])/2):
        center = sum(b["bbox"][1::2])/2
        if not rows or abs(center - rows[-1][0]) > .62 * max(1, b["font_size"]):
            rows.append((center, []))
        rows[-1][1].append(b)
    return [sorted(row, key=lambda b: b["bbox"][0]) for _, row in rows]


def mark_manuscript_artifacts(pages):
    # Numbered manuscripts align one incrementing integer per line in a narrow
    # outer margin. Require a sequence so isolated page numbers and data survive.
    watermark_positions = {}
    for page in pages:
        width, height = page["width"], page["height"]
        blocks = page["blocks"]
        margins = {}
        for b in blocks:
            x0, _, x1, _ = b["bbox"]
            if (b["kind"] == "numeric_label" and b["text"].strip().isdigit()
                    and (x1 < .13*width or x0 > .87*width)):
                edge = round((x1 if x1 < .13*width else x0) / 3)
                margins.setdefault(edge, []).append(b)
        for numbers in margins.values():
            run = []
            for b in sorted(numbers, key=lambda b: b["bbox"][1]) + [None]:
                if run and (b is None or int(b["text"]) != int(run[-1]["text"]) + 1
                            or b["bbox"][1] - run[-1]["bbox"][1] > 3*b["font_size"]):
                    if len(run) >= 4:
                        for number in run:
                            number["kind"] = "line_number"
                    run = []
                if b is not None:
                    run.append(b)
        sizes = [b["font_size"] for b in blocks if b.get("font_size") and len(b["text"].strip()) > 12]
        if not sizes:
            continue
        threshold = 3 * median(sizes)
        large = [b for b in blocks if b.get("font_size", 0) > threshold and 0 < len(b["text"].strip()) <= 3]
        if len(large) < 4:
            continue
        for b in large:
            key = (b["text"], round(100*b["bbox"][0]/width), round(100*b["bbox"][1]/height))
            watermark_positions.setdefault(key, []).append(b)
    for repeats in watermark_positions.values():
        if len({b["page"] for b in repeats}) > 1:
            for b in repeats:
                b["kind"] = "watermark"


def personal_name(text):
    tokens = text.split()
    return 2 <= len(tokens) <= 6 and all(
        t in {"de", "del", "da", "van", "von", "der", "di", "al"}
        or (t[0].isupper() and all(c.isalpha() or c in ".’'‑‐-" for c in t)) for t in tokens)


def detached_byline(row, marks):
    """Interleave the two printed baselines without losing a superscript inside a merged name block."""
    # Some publishers put each name and its raised letters in separate text
    # runs. In this case the superscript itself marks the end of a name, even
    # when the line uses only one comma or conjunction for several authors.
    base = [b for b in row if b["id"] not in marks]
    if len(base) == len(marks):
        pairs = []
        for b, mark in zip(base, marks.values()):
            size = b["font_size"]
            if not (-.25*size <= mark["bbox"][0]-b["bbox"][2] <= size and
                    0 < b["bbox"][1]-mark["bbox"][1] < .9*size):
                break
            text = b.get("printed_text", b["text"]).lstrip(" ,;").replace("∗", "*")
            text = re.sub(r"^(?:and\s+|&\s*)", "", text)
            name = text.rstrip(" ,;*†‡✉").strip()
            if not personal_name(name) or ORGANIZATION.search(name) or FRONTMATTER_STOP.match(name):
                break
            symbols = re.findall(r"[a-z]|\d+|\*+|[†‡✉]", text[len(name):] + mark["text"].replace("∗", "*"))
            entry = {"name": name, "affiliation_markers": [s for s in symbols if s.isalnum()],
                     "affiliation_ids": [], "block_ids": [b["id"], mark["id"]]}
            notes = [s for s in symbols if not s.isalnum()]
            if notes:
                entry["footnote_markers"] = notes
            pairs.append(entry)
        if len(pairs) == len(base):
            return pairs
    runs = []
    line = ""
    for block in row:
        if block["id"] in marks:
            continue
        start = len(line)
        line += " ".join(block["text"].split()) + " "
        runs.append((start, len(line)-1, block))
    authors = []
    gaps = re.compile(r"\s*(?:[,;·•&]|\band\b)\s*")
    pos = 0
    for stop in [*gaps.finditer(line), None]:
        end = stop.start() if stop else len(line)
        name = line[pos:end].strip()
        if name:
            if not personal_name(name) or ORGANIZATION.search(name) or FRONTMATTER_STOP.match(name):
                return []
            parts = [b for left, right, b in runs if left < end and pos < right]
            authors.append((name, parts))
        if stop:
            pos = stop.end()
    # A marker immediately after a name can overlap its merged source block.
    # Only use this alignment if every name and every raised run has one partner.
    if len(authors) != len(marks):
        return []
    result = []
    for (name, parts), mark in zip(authors, marks.values()):
        last = parts[-1]
        x = mark["bbox"][0]
        if not last["bbox"][0] < x <= last["bbox"][2] + 1.45*last["font_size"] or (
                mark["bbox"][1] >= last["bbox"][1]):
            return []
        symbols = re.findall(r"[a-z]|\d+|\*+|[†‡]", mark["text"].replace("∗", "*"))
        author = {"name": name, "affiliation_markers": [s for s in symbols if s.isalnum()],
                  "affiliation_ids": [], "block_ids": [b["id"] for b in parts] + [mark["id"]]}
        footnotes = [s for s in symbols if not s.isalnum()]
        if footnotes:
            author["footnote_markers"] = footnotes
        result.append(author)
    return result


def byline_names(row):
    size = max(b["font_size"] for b in row)
    raised = {b["id"]: b for b in row if b["font_size"] < .88 * size
              and RAISED_MARK.fullmatch(b["text"].strip())}
    if raised:
        names = detached_byline(row, raised)
        if names:
            return names
    # A marker whose x position lies inside another entire run cannot be
    # attached reliably without the individual glyph positions.
    if any(a["bbox"][2] - b["bbox"][0] > max(1.5, .25*size) for a, b in zip(row, row[1:])):
        return []
    line = " ".join(" ".join(b.get("printed_text", b["text"]).split()) for b in row)
    if ORGANIZATION.search(line) or FRONTMATTER_STOP.match(line):
        return []
    line = re.sub(r"^(?:authors?\s*:|by\s+)", "", line, flags=re.I)
    line = line.translate(str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹∗", "0123456789*"))
    # Equal-contribution and correspondence signs can follow a comma after an
    # affiliation number. Keep them with the preceding author's evidence.
    line = re.sub(r",\s*(?=(?:\|\||[∥*†‡])+(?:\s*[,;]|\s*$))", "", line).rstrip(" ,;")
    pieces = re.split(r"\s*(?:[·•;&]|,(?!\s*\d)|\band\b)\s*", line)
    authors = []
    for part in pieces:
        match = re.fullmatch(r"(.+?)(?:\s*(\d+(?:\s*,\s*\d+)*))?\s*((?:\|\||[∥*†‡✉])*)", part.strip())
        if not match:
            return []
        name = match[1].strip()
        if not personal_name(name):
            return []
        authors.append({"name": name, "affiliation_markers": re.findall(r"\d+", match[2] or ""),
                        "affiliation_ids": [], "block_ids": [b["id"] for b in row]})
        if match[3]:
            authors[-1]["footnote_markers"] = re.findall(r"\|\||\*+|[∥†‡✉]", match[3])
    return authors


def compact_footer_notes(page, opening):
    from pdfplumber.utils import extract_text

    blocks = [b for b in opening["blocks"] if b.get("font_size") and b["bbox"][1] > .68*opening["height"]
              and b["kind"] in ("text", "numeric_label", "heading")]
    notes = []
    previous = None
    for row in printed_rows(blocks):
        size = max(b["font_size"] for b in row)
        marks = [b for b in row if b["text"].isdigit() and len(b["text"]) <= 2 and b["font_size"] < .82*size]
        if not notes and len(marks) < 2:
            continue
        top = min(b["bbox"][1] for b in row)
        if previous is not None and top-previous > 1.3*size:
            break
        previous = max(b["bbox"][3] for b in row)
        pieces = []
        for b in row:
            x0, y0, x1, y1 = b["bbox"]
            cuts = sorted(m["bbox"][0] for m in marks if x0+1 < m["bbox"][0] < x1-1)
            if not cuts:
                pieces.append((x0, b["text"], b["id"], b in marks))
                continue
            # A single original text block may straddle two footer entries.
            # Split on the printed marker's x coordinate and retain its block ID.
            ox, oy = page.mediabox[:2]
            glyphs = [c for c in page.chars if y0-.15 <= (c["top"]+c["bottom"])/2-oy <= y1+.15
                      and x0-.15 <= (c["x0"]+c["x1"])/2-ox <= x1+.15 and c["size"] > .82*size]
            partial = []
            for left, right in zip([x0, *cuts], [*cuts, x1]):
                chars = [c for c in glyphs if left <= (c["x0"]+c["x1"])/2-ox < right]
                value = extract_text(chars, x_tolerance=.18*size).strip() if chars else ""
                if value:
                    partial.append((left+.01, value, b["id"], False))
            if (unicodedata.normalize("NFKC", "".join("".join(s[1].split()) for s in partial))
                    != unicodedata.normalize("NFKC", "".join(b["text"].split()))):
                return []
            pieces.extend(partial)
        for _, text, bid, is_marker in sorted(pieces):
            if is_marker:
                notes.append({"marker": text, "text": "", "block_ids": [bid]})
            elif re.match(r"^(?:✉\s*)?e[-‐ ]?mail\s*:", text, re.I):
                return notes
            elif notes:
                notes[-1]["text"] = (notes[-1]["text"] + " " + text).strip()
                if bid not in notes[-1]["block_ids"]:
                    notes[-1]["block_ids"].append(bid)
    return notes


def merged_byline_marks(page, block):
    """Recover visibly raised affiliation letters within one native byline block."""
    from pdfplumber.utils import extract_text

    x0, y0, x1, y1 = block["bbox"]
    ox, oy = page.mediabox[:2]
    size = block["font_size"]
    chars = sorted((ch for ch in page.chars if x0+ox <= (ch["x0"]+ch["x1"])/2 <= x1+ox
                    and y0+oy <= (ch["top"]+ch["bottom"])/2 <= y1+oy), key=lambda ch: ch["x0"])
    runs, marks = [], {}
    def raised(ch):
        return ch["size"] < .88*size and y1+oy-ch["bottom"] > .23*size
    for is_mark, group in groupby(chars, raised):
        glyphs = list(group)
        text = extract_text(glyphs, x_tolerance=.17*size).strip()
        if not text:
            continue
        if is_mark and not RAISED_MARK.fullmatch(text):
            return []
        bounds = union([(ch["x0"], ch["top"], ch["x1"], ch["bottom"]) for ch in glyphs])
        run = {"id": len(runs), "text": text, "bbox": bounds,
               "font_size": median(ch["size"] for ch in glyphs)}
        runs.append(run)
        if is_mark:
            marks[run["id"]] = run
    if "".join("".join(r["text"].split()) for r in runs) != "".join(block["text"].split()):
        return []
    # A wrapped byline may end with a normal-sized separator after its last
    # raised marker. It belongs to the source, but has no author of its own.
    if runs and runs[-1]["text"] in {",", ";"}:
        runs.pop()
    if len(marks) < 2 or len(runs) != 2*len(marks):
        return []
    names = detached_byline(runs, marks)
    for name in names:
        name["block_ids"] = [block["id"]]
    return names


def annotate_byline_glyphs(path, opening, pdfplumber):
    """Keep native text; attach an alternate spelling only for an unambiguous printed glyph."""
    from pdfminer.pdftypes import resolve1

    title_end = max(b["bbox"][3] for b in opening["blocks"] if b["kind"] == "title")
    with pdfplumber.open(path, pages=[opening["page"]]) as pdf:
        page = pdf.pages[0]
        notes = compact_footer_notes(page, opening)
        if notes:
            opening["compact_footer_notes"] = notes
        opening["joined_bylines"] = {
            b["id"]: names for b in opening["blocks"]
            if b.get("font_size") and title_end-1 <= b["bbox"][1] < title_end + .10*opening["height"]
            and len(b["text"]) < 220 and re.search(r"[,;&]|\band\b", b["text"])
            and (names := merged_byline_marks(page, b))}
        aliases = {}
        for ref in resolve1(page.page_obj.resources.get("Font", {})).values():
            spec = resolve1(ref)
            if getattr(spec.get("Encoding"), "name", "") != "WinAnsiEncoding" or not spec.get("ToUnicode"):
                continue
            font = pdf.rsrcmgr.get_font(getattr(ref, "objid", None), spec)
            cmap = getattr(getattr(font, "unicode_map", None), "cid2unichr", {})
            for upper in range(65, 91):
                lower = upper + 32
                native = cmap.get(upper)
                if native not in (chr(upper), chr(lower)) or native != cmap.get(lower):
                    continue
                wrong, other = (upper, lower) if native.islower() else (lower, upper)
                width = round(font.char_width(wrong), 3)
                if abs(width - font.char_width(other)) > .025:
                    aliases[(font.fontname, native, width)] = chr(wrong)
        if not aliases:
            return
        printed = {tuple(round(v, 2) for v in line.box): line.text for line in plumber_lines(page, [], aliases)}
    for b in opening["blocks"]:
        # This optional override is for the byline and adjacent summary opening.
        if not title_end - 1 <= b["bbox"][1] <= title_end + .10*opening["height"]:
            continue
        candidate = printed.get(tuple(b["bbox"]))
        if candidate and candidate != b["text"] and candidate.casefold() == b["text"].casefold():
            b["printed_text"] = candidate


def identify_frontmatter(page, warnings):
    authors, affiliations, contacts = [], [], []
    blocks = [b for b in page["blocks"] if b.get("font_size") and b["text"]
              and b["kind"] not in ("line_number", "watermark")]
    title = [b for b in blocks if b["kind"] == "title"]
    if not title:
        return authors, affiliations, contacts
    title_end = max(b["bbox"][3] for b in title)
    title_size = max(b["font_size"] for b in title)
    # Large isolated glyphs from diagonal watermarks intersect unrelated
    # baselines; they remain in the raw evidence but cannot be a byline.
    blocks = [b for b in blocks if not (b["font_size"] > 2*title_size and len(b["text"].strip()) <= 3)]
    references = min((b["bbox"][1] for b in blocks if REFERENCE_TITLE.fullmatch(
        re.sub(r"^\d+\.?\s+", "", b["text"].strip()))),
        default=page["height"])
    below_title = [b for b in blocks if title_end-1 <= b["bbox"][1] < references]
    rows = printed_rows(below_title)
    name_rows = rows
    if citation_sidebar(page, title[0]):
        left = title[0]["bbox"][0] - .3*title_size
        name_rows = printed_rows([b for b in below_title if b["bbox"][2] > left])
    byline_rows = []
    for row in name_rows:
        dates = [b for b in row if re.match(r"^(?:received|accepted|published(?: online)?)\s*[:：]", b["text"], re.I)]
        # A date sidebar can occupy the same baseline as the byline. Remove
        # its standalone label only when the neighbouring lane is separated.
        if dates and any(b["bbox"][0] > max(d["bbox"][2] for d in dates) + title_size for b in row):
            row = [b for b in row if b not in dates]
        if row and all(re.match(r"^(?:received|accepted|published(?: online)?)\s*[:：]", b["text"], re.I) for b in row):
            continue
        byline_rows.append(row)
    # Search the byline adjacent to the paper title. A section or normal
    # prose separates this front matter from personal names elsewhere.
    author_end = title_end
    consumed = 0
    joined = page.pop("joined_bylines", {})
    for index, row in enumerate(byline_rows):
        if index < consumed:
            continue
        top = min(b["bbox"][1] for b in row)
        if top - title_end > .10*page["height"] or (authors and top - author_end > 10):
            break
        names = (joined.get(row[0]["id"]) if len(row) == 1 else None) or byline_names(row)
        if not names and index+1 < len(byline_rows):
            following = byline_rows[index+1]
            gap = min(b["bbox"][1] for b in following) - max(b["bbox"][3] for b in row)
            # A comma-separated line may end in a given name, with its surname
            # and affiliation marker continuing on the next physical baseline.
            if 0 <= gap <= 1.6*max(b["font_size"] for b in row) and any(
                    RAISED_MARK.fullmatch(b["text"].strip()) for b in following):
                combined = row + following
                names = byline_names(combined)
                if names:
                    row, consumed = combined, index+2
        if not names:
            # Disjoint name runs and raised markers may overlap in x, making
            # assignment to individual authors ambiguous in the exported text.
            if (sum(bool(re.fullmatch(r"[\d,*†‡ ]+", b["text"])) for b in row) >= 2
                    and any(byline_names([b]) for b in row)):
                warnings.append({"page": page["page"], "reason": "unresolved_author_byline", "field": "authors",
                                 "block_ids": [b["id"] for b in row]})
            break
        if len(names) == 1 and not names[0]["affiliation_markers"]:
            nearby_org = any(ORGANIZATION.search(b["text"]) and 0 <= b["bbox"][1]-top <= 45
                             for b in blocks)
            if not nearby_org and not authors:
                break
        for b in row:
            b["kind"] = "author"
        authors.extend(names)
        author_end = max(b["bbox"][3] for b in row)
    if not authors and not any(w.get("field") == "authors" and w["page"] == page["page"] for w in warnings):
        candidates = [b for row in rows for b in row if b["bbox"][1] < title_end + .10*page["height"]
                      and b["kind"] in ("text", "heading") and not FRONTMATTER_STOP.match(b["text"])]
        warnings.append({"page": page["page"], "reason": "authors_not_extracted", "field": "authors",
                         "block_ids": [b["id"] for b in (candidates[:8] or title)]})
    if not authors:
        return authors, affiliations, contacts

    claimed = {m for a in authors for m in a["affiliation_markers"]}
    used = set()
    contribution_notes = {}
    compact = page.pop("compact_footer_notes", [])
    equal = re.compile(r"^(?:these |both |the following )?authors? contributed equally\b", re.I)
    if (len(compact) >= 2 and len({n["marker"] for n in compact}) == len(compact)
            and all(n["marker"] in claimed and (ORGANIZATION.search(n["text"]) or equal.match(n["text"]))
                    for n in compact)):
        for note in compact:
            used.update(note["block_ids"])
            if equal.match(note["text"]):
                contribution_notes[note["marker"]] = note["block_ids"]
            else:
                affiliations.append({"id": f"aff-{len(affiliations)+1}", **note})
        for b in blocks:
            if b["id"] in used:
                b["kind"] = "affiliation" if any(b["id"] in a["block_ids"] for a in affiliations) else "correspondence"
    inline_end = author_end
    for row_number, row in enumerate(rows):
        for i, b in enumerate(row):
            if b["id"] in used or b["bbox"][1] < author_end-1:
                continue
            marker = MARKER.match(b["text"])
            label = marker[1] if marker else None
            if label and label not in claimed:
                continue
            first = b
            if marker and not b["text"][marker.end():].strip():
                if i+1 == len(row):
                    continue
                first = row[i+1]
                if not -1.5 <= first["bbox"][0] - b["bbox"][2] <= 3*first["font_size"]:
                    continue
            # Measure the gap in the address type size, even when its label
            # is a separate, smaller raised character.
            at_byline = b["bbox"][1]-inline_end < 2.6*first["font_size"]
            if not at_byline and (not label or b["bbox"][1] < .6*page["height"]):
                continue
            first_text = b["text"][marker.end():].strip() if first is b and marker else first["text"]
            marked_address = label in claimed and at_byline and first_text.count(",") >= 2 and re.search(
                r"\b\d{4,6}\b", first_text)
            if ((not ORGANIZATION.search(first_text) and not marked_address) or FRONTMATTER_STOP.match(first_text)
                    or re.search(r"\bUniversity Press\b", first_text, re.I)):
                continue
            parts = [first]
            left, size = first["bbox"][0], first["font_size"]
            center = (left + first["bbox"][2])/2
            for following in rows[row_number+1:]:
                # Look only in this column or, for centered cover-page
                # affiliations, on the same central axis.
                aligned = [x for x in following if abs(x["bbox"][0]-left) <= size or
                           (at_byline and abs((x["bbox"][0]+x["bbox"][2])/2-center) <= size)]
                if not aligned:
                    continue
                x = aligned[0]
                if (x["bbox"][1]-parts[-1]["bbox"][3] > .9*size or len(aligned) != 1
                        or abs(x["font_size"]-size) > .13*size or MARKER.match(x["text"])
                        or re.match(r"^(?:[*†‡]+|§)\s+\S", x["text"])
                        or x["kind"] not in ("text", "heading") or not any(c.isalpha() for c in x["text"])
                        or FRONTMATTER_STOP.match(x["text"]) or EMAIL.search(x["text"])
                        or any(MARKER.fullmatch(y["text"].strip()) and
                               -1.5 <= x["bbox"][0]-y["bbox"][2] <= 3*size for y in following)):
                    break
                parts.append(x)
            source = [b, *parts] if first is not b else parts
            unit = {"id": f"aff-{len(affiliations)+1}", "marker": label,
                    "text": " ".join(" ".join(t.split()) for t in [first_text, *(p["text"] for p in parts[1:])]),
                    "block_ids": [p["id"] for p in source]}
            for part in source:
                part["kind"] = "affiliation"
            affiliations.append(unit)
            if at_byline:
                inline_end = max(inline_end, parts[-1]["bbox"][3])
            used.update(unit["block_ids"])
    # A numeric superscript can refer to an equal-contribution note rather than
    # an institution. The marker and the explicit printed note must agree.
    for b in blocks:
        m = re.match(r"^(\d{1,2})[.)]?\s*(?:these |both |the following )?authors? contributed equally\b",
                     b["text"].strip(), re.I)
        if m and m[1] in claimed and b["bbox"][1] > author_end:
            contribution_notes[m[1]] = [b["id"]]
    for author in authors:
        for marker, note_ids in contribution_notes.items():
            if marker in author["affiliation_markers"] and not any(u["marker"] == marker for u in affiliations):
                author["affiliation_markers"].remove(marker)
                author.setdefault("footnote_markers", []).append(marker)
                author.setdefault("footnote_block_ids", []).extend(note_ids)
        for marker in author["affiliation_markers"]:
            matches = [a["id"] for a in affiliations if a["marker"] == marker]
            if len(matches) == 1:
                author["affiliation_ids"].extend(matches)
            else:
                warnings.append({"page": page["page"], "reason": "unresolved_affiliation_marker", "field": "affiliations",
                                 "marker": marker, "block_ids": author["block_ids"]})

    def name_key(text):
        return "".join(c.casefold() for c in text if c.isalpha())

    # A starred byline alone can also denote equal contributions. Confirm its
    # meaning against the printed note before recording a corresponding author.
    contact_regions = []
    for b in blocks:
        if not author_end < b["bbox"][1] < references:
            continue
        envelope = re.search(r"✉\s*(?:e[-‐ ]?mail\s*:\s*)?(?=" + EMAIL.pattern + r")", b["text"], re.I)
        if envelope:
            matches = [a for a in authors if "✉" in a.get("footnote_markers", [])]
            addresses = EMAIL.findall(b["text"][envelope.end():])
            for address in addresses:
                contacts.append({"author_name": matches[0]["name"] if len(matches) == len(addresses) == 1 else None,
                                 "email": address, "block_ids": [b["id"]]})
            b["kind"] = "correspondence"
            continue
        note = re.fullmatch(r"(\*+|[†‡])\s*corresponding authors?\.?", b["text"].strip(), re.I)
        if note:
            matches = [a for a in authors if note[1] in a.get("footnote_markers", [])]
            if len(matches) == 1:
                b["kind"] = "correspondence"
                contacts.append({"author_name": matches[0]["name"], "email": None,
                                 "block_ids": [b["id"]]})
        elif re.match(r"^(?:\*+\s*)?(?:corresponding authors?\b|correspondence (?:should be addressed|to)\b)",
                      b["text"].strip(), re.I):
            b["kind"] = "correspondence"
            contact_regions.append(b)
            marker = re.match(r"^\*+", b["text"].strip())
            matches = [a for a in authors if marker and marker[0] in a.get("footnote_markers", [])]
            addresses = EMAIL.findall(b["text"])
            for address in addresses:
                contacts.append({"author_name": matches[0]["name"] if len(matches) == len(addresses) == 1 else None,
                                 "email": address, "block_ids": [b["id"]]})

    for b in blocks:
        if not author_end < b["bbox"][1] < references:
            continue
        if re.match(r"^e[-‐ ]?mail(?:\s+address(?:es)?)?\s*:", b["text"].strip(), re.I):
            for mail in EMAIL.finditer(b["text"]):
                # Publications often print the owner's abbreviated name after
                # the address, e.g. "name@example.org (A. Surname)".
                owner = re.match(r"\s*\(([^()]+)\)", b["text"][mail.end():])
                names = []
                if owner:
                    names = [a["name"] for a in authors if contact_name_key(owner[1]) in name_forms(a["name"])]
                name = names[0] if len(names) == 1 else None
                previous = next((c for c in contacts if name and c["author_name"] == name
                                 and c["email"] is None), None)
                if previous:
                    previous["email"] = mail[0]
                    previous["block_ids"].append(b["id"])
                else:
                    contacts.append({"email": mail[0], "author_name": name, "block_ids": [b["id"]]})
                b["kind"] = "correspondence"
            continue
        mail = EMAIL.fullmatch(b["text"].strip())
        if not mail:
            continue
        # Accept a standalone email in the metadata region or near identified
        # affiliation evidence. Never infer an author from the email local part.
        x0, y0 = b["bbox"][:2]
        in_contact_region = any(0 < y0-p["bbox"][3] < 4*b["font_size"]
                                and abs(x0-p["bbox"][0]) < 3*b["font_size"] for p in contact_regions)
        if not in_contact_region and y0-author_end > .12*page["height"] and not any(
                p["id"] in used and abs(p["bbox"][1]-y0) < 6*b["font_size"]
                and abs(p["bbox"][0]-x0) <= 3*b["font_size"] for p in blocks):
            continue
        source = [s for s in blocks if in_contact_region and s["text"].strip() in ("*", "†", "‡")
                  and 0 <= x0-s["bbox"][2] < b["font_size"]
                  and abs(y0-s["bbox"][1]) < b["font_size"]] + [b]
        name = None
        for other in blocks:
            if not (-.5*b["font_size"] <= y0-other["bbox"][3] <= b["font_size"] and
                    abs(other["bbox"][0]-x0) <= 3*b["font_size"]):
                continue
            matches = [a for a in authors if name_key(a["name"]) == name_key(other["text"])]
            if len(matches) == 1 and other["kind"] != "author":
                name = matches[0]["name"]
                stars = [s for s in blocks if s["text"].strip() in {"*", "✉"}
                         and abs(s["bbox"][2]-other["bbox"][0]) < b["font_size"]
                         and abs(s["bbox"][1]-other["bbox"][1]) < b["font_size"]]
                source = [*stars, other, b]
                break
        for part in source:
            part["kind"] = "correspondence"
        contacts.append({"email": mail[0], "author_name": name, "block_ids": [p["id"] for p in source]})
    return authors, affiliations, contacts


def parse_pdf(path, *, text_tool=None, text_format=None, layout=None, render_tool=None, render_manifest=None):
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"PDF not found: {path}")
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024*1024), b""):
            digest.update(chunk)
    warnings = []
    # Case-supplied artifacts or explicitly selected tool take precedence over PATH.
    if layout is None and text_tool is None:
        layout = os.environ.get("READING01_LAYOUT")
        text_tool = os.environ.get("READING01_PDF_TEXT_TOOL") if not layout else None
    if not layout:
        text_format = text_format or os.environ.get("READING01_TEXT_FORMAT")
    if text_format not in (None, "bbox", "xml"):
        raise ValueError("Supported text tool formats are bbox and xml.")
    if layout and text_format:
        raise ValueError("--text-format applies to an executable, not --layout.")
    if layout and text_tool:
        raise ValueError("Select one text source: --layout or --text-tool.")
    render_tool = render_tool or os.environ.get("READING01_PDF_RENDER_TOOL")
    render_manifest = render_manifest or os.environ.get("READING01_RENDER_MANIFEST")
    if text_tool == "pdfplumber":
        if text_format:
            raise ValueError("--text-format applies to executables, not Python modules.")
        # Only when explicitly identified as the case's preinstalled PDF text-tool.
        try:
            import pdfplumber
        except ImportError as exc:
            raise RuntimeError("The selected PDF module is unavailable in scientific-python. Use the case PDF tool or its positioned layout output.") from exc
        pages, tables = read_plumber(path, warnings, pdfplumber)
        backend = "pdfplumber"
    else:
        if layout:
            geometry, origin = read_layout(layout, digest.hexdigest(), warnings)
            backend = "positioned layout: " + origin
        else:
            executable = text_tool or shutil.which("pdftohtml" if text_format == "xml" else "pdftotext")
            if not executable:
                raise RuntimeError("No positioned text input. Read environment/resources.yaml and use its pdf-text-tool via --text-tool or --layout.")
            if (text_format or ("xml" if Path(executable).name == "pdftohtml" else "bbox")) == "xml":
                if __package__:
                    from .platform_xml import run_xml_tool
                else:
                    from platform_xml import run_xml_tool
                geometry = run_xml_tool(executable, path, warnings)
                backend = "pdftohtml -xml"
            else:
                geometry = run_text_tool(executable, path, warnings)
                backend = "pdftotext -bbox-layout"
        renderer = None
        if render_tool or render_manifest:
            if __package__:
                from .platform_render import PageRenderer
            else:
                from platform_render import PageRenderer
            renderer = PageRenderer(path, source_sha256=digest.hexdigest(), render_tool=render_tool, render_manifest=render_manifest)
        pages, tables = positioned_pages(geometry, renderer, warnings)
    mark_margins(pages)
    mark_manuscript_artifacts(pages)
    opening, title, ids = identify_title(pages)
    if opening and backend == "pdfplumber":
        try:
            annotate_byline_glyphs(path, opening, pdfplumber)
        except Exception as exc:
            warnings.append({"reason": "byline_glyph_check_unavailable", "field": "authors", "page": opening["page"],
                             "block_ids": ids, "detail": str(exc)})
    authors, affiliations, contacts = identify_frontmatter(opening, warnings) if opening else ([], [], [])
    icons = []
    if authors and backend == "pdfplumber":
        try:
            icons = find_envelope_marks(path, opening, authors, pdfplumber)
        except Exception as exc:
            warnings.append({"reason": "correspondence_icon_check_unavailable", "field": "corresponding_authors",
                             "page": opening["page"], "block_ids": ids, "detail": str(exc)})
    roles, contacts, unresolved = resolve_correspondence(pages, opening, authors, affiliations, contacts, icons)
    warnings.extend(unresolved)
    entries, _ = bibliography_regions(pages)
    reference_urls = reference_url_blocks(pages, entries, entry_starts(pages, entries))
    for pg in pages:
        for b in pg["blocks"]:
            if ((b["kind"] == "heading" and b["id"] in entries) or
                    (b["kind"] == "equation_candidate" and b["id"] in reference_urls)):
                b["kind"] = "text"
    sections = [{"title": b["text"], "block_id": b["id"], "page": pg["page"], "bbox": b["bbox"]}
                for pg in pages for b in pg["blocks"] if b["kind"] == "heading"]
    if not pages:
        warnings.append({"page": None, "reason": "no_pages"})
    has_content = any(pg["layout"] != "no-text" for pg in pages) or bool(tables)
    status = ("partial" if warnings else "success") if has_content else "unable_to_determine"
    return {"source": path.name, "source_sha256": digest.hexdigest(), "parser": backend, "status": status, "title": title,
            "title_block_ids": ids, "article_start_page": opening["page"] if opening else None,
            "page_count": len(pages), "pages": pages, "tables": tables,
            "authors": authors, "affiliations": affiliations, "contacts": contacts, "corresponding_authors": roles,
            "sections": sections, "uncertainties": warnings}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("input", type=Path)
    ap.add_argument("output", type=Path)
    sources = ap.add_mutually_exclusive_group()
    sources.add_argument("--text-tool", help="case-supplied pdftotext/pdftohtml-compatible executable or explicitly declared pdfplumber module")
    sources.add_argument("--layout", type=Path, help="hash-bound evidence JSON from the supplied PDF/OCR tool")
    ap.add_argument("--text-format", choices=("bbox","xml"), help="use bbox-layout or pdftohtml XML arguments for the supplied executable")
    ap.add_argument("--render-tool", help="case-supplied pdftoppm-compatible executable for table rules")
    ap.add_argument("--render-manifest", type=Path, help="manifest of full-page rasters from the case renderer")
    args = ap.parse_args()
    inputs = [args.input, args.layout or os.environ.get("READING01_LAYOUT"),
              args.render_manifest or os.environ.get("READING01_RENDER_MANIFEST")]
    if any(p and Path(p).resolve() == args.output.resolve() for p in inputs):
        ap.error("choose an output distinct from the PDF, layout and render manifest")
    try:
        result = parse_pdf(args.input, text_tool=args.text_tool, text_format=args.text_format, layout=args.layout,
                           render_tool=args.render_tool, render_manifest=args.render_manifest)
    except Exception as exc:
        result = {"source": args.input.name, "parser": None, "status": "failed", "title": "",
                  "title_block_ids": [], "article_start_page": None, "authors": [], "affiliations": [], "contacts": [],
                  "corresponding_authors": [],
                  "page_count": 0, "pages": [], "tables": [], "sections": [],
                  "uncertainties": [{"page": None, "reason": "input_read_error",
                                     "detail": f"{type(exc).__name__}: {exc}"}]}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=args.output.parent, encoding="utf-8", delete=False) as out:
        json.dump(result, out, ensure_ascii=False, indent=2, allow_nan=False)
        out.write("\n")
    Path(out.name).replace(args.output)
    print(f"{result['status']}: {result['page_count']} pages, {len(result['tables'])} tables -> {args.output}")
    return 1 if result["status"] == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
