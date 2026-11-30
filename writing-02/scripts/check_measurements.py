"""Compare explicitly mapped measurements in a source snapshot and a complete draft.

Usage: python3 check_measurements.py source.md draft.md mapping.json
Mapping: {"facts":[{"id":"G","source":{"quote":"G: 4.0 mS.","value":"4.0 mS"},
          "mentions":[{"line":7,"quote":"G was 4.0 S.","value":"4.0 S"}]}]}.
Each quote is a verbatim, single-line extract. Line numbers are one-based.
"""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys

from audit_revision import audit, measured_quantities, rendered


def locate(lines, anchor):
    if not isinstance(anchor, dict):
        raise ValueError("Missing source or draft anchor")
    quote, value, number = (anchor.get(k) for k in ("quote", "value", "line"))
    if not all(isinstance(x, str) and x.strip() and len(x.splitlines()) == 1
               for x in (quote, value)):
        raise ValueError("quote and value must both be nonempty single-line text")
    if number is not None and (type(number) is not int or not 1 <= number <= len(lines)):
        raise ValueError("line must be a valid one-based line number")
    relevant = [(number, lines[number - 1])] if number is not None else enumerate(lines, 1)
    matches = []
    for line_no, line in relevant:
        start = line.find(quote)
        if start >= 0:
            if line.find(quote, start + 1) >= 0:
                raise ValueError("quote repeats within a line; supply a more specific quote")
            matches.append((line_no, line, start))
    if len(matches) != 1:
        raise ValueError("quote is missing or ambiguous; verify the text and line number")
    line_no, line, start = matches[0]
    position = quote.find(value)
    if position < 0 or quote.find(value, position + 1) >= 0:
        raise ValueError("value must occur exactly once in its quote")
    start += position
    end = start + len(value)
    if re.search(r"[A-Za-z0-9_.+−-]$", line[:start]):
        raise ValueError("value starts inside a number, sign or identifier")
    suffix = line[end:]
    if re.match(r"[A-Za-z0-9_µμ⁰¹²³⁴⁵⁶⁷⁸⁹⁻⁺]|\s*[/·⋅^]|\s+per\s+", suffix):
        raise ValueError("value cuts off a unit or exponent")
    begin_norm = len(rendered(line[:start]))
    end_norm = begin_norm + len(rendered(value))
    item = next((q for q in measured_quantities(line)
                 if q["start"] == begin_norm and q["end"] == end_norm), None)
    if item is None:
        raise ValueError("value must be one complete measurement from the full line")
    if not item["unit_text"]:
        raise ValueError("provide a measurement including its unit")
    return {"line": line_no, "column": start + 1, "value": value, "quote": quote,
            "recognized_unit": not bool(item["unknown"])}


def compare(fact_id, source, mention):
    a, b = source["value"], mention["value"]
    report = audit({"id": fact_id, "original": a, "revised": b,
                    "type": "source check", "reason": "Compare supplied measurement anchors."})
    relevant = [f for f in report["findings"] if f["check"] in {
        "quantity_unit", "numeric_bound", "quantity_order", "equivalent_unit_conversion",
        "reported_precision_change", "unrecognized_unit"}]
    flags = {f["check"] for f in relevant}
    if not source["recognized_unit"] or not mention["recognized_unit"] or "unrecognized_unit" in flags:
        status = "manual_review"
    elif "quantity_unit" in flags or "numeric_bound" in flags:
        status = "measurement_conflict"
    elif "equivalent_unit_conversion" in flags:
        status = "equivalent_conversion_review"
    elif a != b or flags:
        status = "notation_review"
    else:
        status = "literal_match"
    return {"id": fact_id, "status": status, "source": source, "draft": mention,
            "findings": relevant}


def check(source, draft, mapping):
    facts = mapping.get("facts") if isinstance(mapping, dict) else None
    if not isinstance(facts, list):
        raise ValueError("mapping must contain a facts array")
    rows, ids = [], set()
    source_lines, draft_lines = source.splitlines(), draft.splitlines()
    for fact in facts:
        key = fact.get("id") if isinstance(fact, dict) else None
        if not isinstance(key, str) or not key.strip() or key in ids:
            raise ValueError("each fact needs a unique string id")
        ids.add(key)
        try:
            ref = locate(source_lines, fact.get("source"))
        except ValueError as exc:
            rows.append({"id": key, "status": "anchor_unresolved", "location": "source",
                         "detail": str(exc)})
            continue
        mentions = fact.get("mentions")
        if not isinstance(mentions, list) or not mentions:
            rows.append({"id": key, "status": "anchor_unresolved", "location": "draft",
                         "source": ref, "detail": "no manuscript mentions supplied"})
            continue
        for index, anchor in enumerate(mentions, 1):
            try:
                row = compare(key, ref, locate(draft_lines, anchor))
            except ValueError as exc:
                row = {"id": key, "status": "anchor_unresolved", "location": "draft",
                       "source": ref, "detail": str(exc)}
            rows.append(dict(row, mention_index=index))
    counts = Counter(row["status"] for row in rows)
    if not rows or counts["anchor_unresolved"]:
        status = "incomplete"
    elif counts["literal_match"] == len(rows):
        status = "mapped_literals_match"
    else:
        status = "review_needed"
    return {"status": status, "scope": "Only the supplied fact/mention mappings were checked.",
            "facts_mapped": len(facts), "counts": dict(counts), "comparisons": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "draft", "mapping"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        mapping = json.loads(args.mapping.read_text(encoding="utf-8-sig"))
        result = check(args.source.read_text(encoding="utf-8-sig"),
                       args.draft.read_text(encoding="utf-8-sig"), mapping)
    except (OSError, ValueError) as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False),
              file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
