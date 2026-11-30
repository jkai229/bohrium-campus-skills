"""Compare a work catalog with claim anchors in a UTF-8 manuscript and evidence ledger."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys

from check_evidence import clean, manuscript_blocks, marked


def indexed(document, key, flag):
    if not isinstance(document, dict) or not isinstance(document.get(key), list):
        raise ValueError(f"{key} must be an array")
    result = {}
    for number, row in enumerate(document[key], 1):
        name = clean(row.get("id")) if isinstance(row, dict) else ""
        if not name:
            flag("error", f"{key}[{number}]", "missing_id")
        elif name in result:
            flag("error", f"{key}[{number}]", "duplicate_id", id=name)
        else:
            result[name] = row
    return result


def body_positions(text, blocks):
    for number, block in enumerate(blocks, 1):
        start = block.find(text)
        while start >= 0:
            yield number, start, start + len(text)
            start = block.find(text, start + len(text))


def uncovered_marker(block, spans, marker):
    """Test text outside the union of registered anchors for this work in this block."""
    cursor = 0
    for start, end in sorted(spans):
        if start > cursor and marked(block[cursor:start], marker):
            return True
        cursor = max(cursor, end)
    return marked(block[cursor:], marker)


def build_index(catalog, ledger, draft):
    findings = []

    def flag(level, at, code, **details):
        findings.append(dict(level=level, at=at, code=code, **details))

    works = indexed(catalog, "works", flag)
    sources = indexed(ledger, "sources", flag)
    claims = indexed(ledger, "claims", flag)
    blocks = manuscript_blocks(draft)
    if not works:
        flag("review", "catalog", "no_works")
    if not blocks:
        flag("error", "draft", "empty_main_text")

    # A span is one physical occurrence. Multiple links or IDs at the same span
    # still give a single binding to this paper there.
    anchors = {key: defaultdict(list) for key in works}
    for claim_id, claim in claims.items():
        links = claim.get("links")
        if not isinstance(links, list):
            flag("error", claim_id, "links_must_be_array")
            continue
        ids = {clean(link.get("source")) for link in links if isinstance(link, dict)}
        catalog_ids = sorted(works.keys() & ids)
        if not catalog_ids:
            continue
        text = clean(claim.get("text"))
        positions = list(body_positions(text, blocks)) if text else []
        if not positions:
            flag("error", claim_id, "claim_absent_from_body", works=catalog_ids)
            continue
        for key in catalog_ids:
            if key not in sources:
                flag("error", claim_id, "linked_work_missing_from_ledger_sources", work=key)
                continue
            marker = clean(sources[key].get("marker"))
            if marker and not marked(text, marker):
                flag("error", claim_id, "marker_missing_from_claim", work=key)
                continue
            bare = text.strip(" \t,，.。;；")
            if marker and (bare == marker or re.fullmatch(r"\[[^\[\]]+\]|\\cite[pt]?\{[^{}]+\}", bare)):
                flag("error", claim_id, "claim_contains_only_citation", work=key)
                continue
            for position in positions:
                anchors[key][position].append(claim_id)

    report = []
    for key, work in works.items():
        role = clean(work.get("role"))
        label = clean(work.get("label"))
        if role not in {"required", "selected", "context", "superseded"} or not label:
            flag("error", key, "invalid_role_or_label")
        current = clean(work.get("current_id"))
        if "current_id" in work and (current not in works or current == key):
            flag("error", key, "invalid_current_id", current_id=current)
        elif current and works[current].get("role") == "superseded":
            flag("error", key, "current_id_points_to_superseded_work", current_id=current)

        hits = sorted(anchors[key].items())
        claim_ids = list(dict.fromkeys(claim_id for _, ids in hits for claim_id in ids))
        first = None
        if hits:
            (block, start, _), _ids = hits[0]
            first = {"block": block, "character": start + 1}
        row = dict(id=key, role=role, label=label, binding_count=len(hits),
                   claim_ids=claim_ids, first_body_position=first)
        if current:
            row["current_id"] = current
        if clean(work.get("reason")):
            row["reason"] = clean(work["reason"])
        report.append(row)

        if not hits and role in {"required", "selected"}:
            flag("error" if role == "required" else "review", key, role + "_without_bound_claim")
        elif hits and role == "context":
            flag("review", key, "context_used_in_body")
        elif hits and role == "superseded":
            peers = set(id_ for ids in anchors.get(current, {}).values() for id_ in ids)
            separate = [id_ for id_ in claim_ids if id_ not in peers]
            code = "superseded_used_independently" if separate else "check_version_comparison"
            flag("review", key, code, claim_ids=separate or claim_ids)

        raw_marker = sources.get(key, {}).get("marker")
        marker = clean(raw_marker)
        if raw_marker is not None and not isinstance(raw_marker, str):
            flag("error", key, "marker_must_be_text")
        if not marker:
            if hits:
                flag("review", key, "bound_work_without_citation_marker")
            continue
        spans = defaultdict(list)
        for (block, start, end), _ids in hits:
            spans[block].append((start, end))
        for number, block in enumerate(blocks, 1):
            if uncovered_marker(block, spans[number], marker):
                flag("review", key, "body_citation_outside_bound_claim", block=number)

    levels = {item["level"] for item in findings}
    return {
        "status": "error" if "error" in levels else "review" if levels else "pass",
        "works": report, "findings": findings,
        "scope": "Counts distinct body spans linked to a catalog ID. Positions are 1-based in normalized "
                 "body blocks. Check scientific support, work identity and unlisted evidence manually."
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("catalog", "ledger", "draft"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--out", type=Path, help="optional JSON report, also printed to standard output")
    args = parser.parse_args()
    try:
        if args.out and any(args.out.resolve() == path.resolve() or
                            (args.out.exists() and path.exists() and args.out.samefile(path))
                            for path in (args.catalog, args.ledger, args.draft)):
            parser.error("--out must differ from all three inputs")
        catalog = json.loads(args.catalog.read_text(encoding="utf-8-sig"))
        ledger = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
        result = build_index(catalog, ledger, args.draft.read_text(encoding="utf-8-sig"))
    except (ValueError, OSError, RuntimeError) as exc:
        result = {"status": "error", "message": str(exc)}
    report = json.dumps(result, ensure_ascii=False, indent=2)
    print(report)
    if args.out:
        try:
            args.out.write_text(report + "\n", encoding="utf-8")
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    return int(result["status"] == "error")


if __name__ == "__main__":
    sys.exit(main())
