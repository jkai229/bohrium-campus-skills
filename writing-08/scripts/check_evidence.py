"""Check manuscript anchors and source snippets locally. Python 3 standard library."""

import argparse
import html
import json
import re
import sys
import unicodedata
from pathlib import Path


def clean(value):
    """Preserve case, punctuation and scientific symbols; allow editorial whitespace."""
    if not isinstance(value, str):
        return ""
    value = unicodedata.normalize("NFC", value)
    value = re.sub(r"(?<=[\u3400-\u9fff])[ \t]*\r?\n[ \t]*(?=[\u3400-\u9fff])", "", value)
    return " ".join(value.split())


def marked(text, marker):
    if marker in text:
        return True
    number = re.fullmatch(r"\[(\d+)\]", marker)
    if number:
        target = int(number[1])
        for group in re.findall(r"\[([\d\s,，;；–—\-]+)\]", text):
            for span in re.split(r"[,，;；]", group):
                bounds = re.fullmatch(r"\s*(\d+)(?:\s*[-–—]\s*(\d+))?\s*", span)
                if bounds and int(bounds[1]) <= target <= int(bounds[2] or bounds[1]):
                    return True
    key = re.fullmatch(r"\[(@?[A-Za-z][\w.:/-]*)\]", marker)
    if key:
        for group in re.findall(r"\[([^\[\]]+)\]", text):
            if key[1] in (part.strip() for part in re.split(r"[,，;；]", group)):
                return True
    if marker.startswith(("(", "（")) and marker.endswith((")", "）")):
        inner = marker[1:-1].strip()
        author_year = re.fullmatch(r"([^,，;；()（）]+?)(?:\s*[,，]\s*|\s+)([0-9]{4}[a-z]?)", inner)
        if author_year:
            names = re.split(r"\s+and\s+|\s*&\s*", author_year[1])
            authors = r"(?:\s+and\s+|\s*&\s*)".join(re.escape(name.strip()) for name in names)
            year = author_year[2]
            entry = re.compile(authors + r"(?:\s*[,，]\s*|\s+)" + year)
            narrative = re.compile(r"(?<![\w’'-])" + authors + r"\s*[（(]\s*" + year + r"\s*[）)]")
            for hit in narrative.finditer(text):
                # A shared final surname is not an independent narrative citation.
                prefix = text[:hit.start()]
                joined = re.search(r"(?:[^\W\d_][\w’'.-]*\s+(?:and|&)|,\s*(?:and|&)|&)\s*$", prefix)
                lead_author = re.search(r"(?:^|\b(?:by|of|from)|[;：(（])\s*([A-Z][\w’'-]+),\s*$", prefix)
                transition = lead_author and lead_author[1] in {
                    "However", "Similarly", "Conversely", "Accordingly", "Instead", "Therefore", "Thus"}
                if not joined and (not lead_author or transition):
                    return True
        else:
            entry = None
        for group in re.findall(r"[（(]([^()（）]+)[）)]", text):
            for part in re.split(r"[;；]", group):
                part = part.strip()
                if part == inner or (entry and entry.fullmatch(part)):
                    return True
    tex = re.fullmatch(r"\\cite[pt]?\{([^,{}]+)\}", marker)
    if tex:
        return any(tex[1] in [key.strip() for key in group.split(",")]
                   for group in re.findall(r"\\cite[pt]?\{([^{}]+)\}", text))
    return False


def manuscript_blocks(draft):
    """Keep reference-list citations out of prose checks; permit single line wrapping."""
    body = []
    refs_level = None
    for line in draft.splitlines():
        heading = re.fullmatch(r"\s*(#{1,6})?\s*(?:\d+\.?\s+)?"
                               r"(?:references|bibliography|参考文献)\s*[:：]?\s*", line, re.I)
        if heading:
            refs_level = len(heading[1] or "#")
        else:
            next_heading = re.match(r"^\s*(#{1,6})\s+", line)
            if next_heading and refs_level is not None and len(next_heading[1]) <= refs_level:
                refs_level = None
        if refs_level is None:
            body.append(line)
    return [clean(block) for block in re.split(r"\n\s*\n", "\n".join(body)) if clean(block)]


def numbered_citations(blocks, sources, claims, flag):
    """Bind each numeric occurrence to a listed claim covering that exact location."""
    registered = {}
    for source_id, row in sources.items():
        match = re.fullmatch(r"\[([1-9][0-9]{0,6})\]", clean(row.get("marker")))
        if match:
            registered.setdefault(int(match[1]), set()).add(source_id)

    counts = {"groups": 0, "individual_citations": 0}
    for block_no, block in enumerate(blocks, 1):
        groups = list(re.finditer(r"\[\s*[0-9][0-9\s,，;；–—-]*\]", block))
        if not groups:
            continue
        spans = []
        for claim in claims.values():
            text = clean(claim.get("text"))
            links = claim.get("links")
            if not text or not isinstance(links, list):
                continue
            ids = {clean(link.get("source")) for link in links if isinstance(link, dict)}
            start = block.find(text)
            while start != -1:
                spans.append((start, start + len(text), ids))
                start = block.find(text, start + len(text))
        for index, group in enumerate(groups, 1):
            counts["groups"] += 1
            at = f"body[{block_no}]/citation[{index}]"
            numbers = set()
            for token in re.split(r"[,，;；]", group[0][1:-1]):
                part = re.fullmatch(r"\s*([1-9][0-9]{0,6})(?:\s*[-–—]\s*([1-9][0-9]{0,6}))?\s*", token)
                if not part:
                    flag("review", at, "ambiguous_numeric_brackets")
                    break
                low, high = int(part[1]), int(part[2] or part[1])
                if high < low or high - low >= 100 or len(numbers) >= 100:
                    flag("review", at, "ambiguous_or_long_citation_range")
                    break
                numbers.update(range(low, high + 1))
            else:
                counts["individual_citations"] += len(numbers)
                bound = set()
                for start, end, source_ids in spans:
                    if start <= group.start() and group.end() <= end:
                        bound.update(source_ids)
                for number in sorted(numbers):
                    candidates = registered.get(number, set())
                    where = f"{at}/[{number}]"
                    if not candidates:
                        flag("error", where, "unregistered_citation_number")
                    elif len(candidates) > 1:
                        flag("review", where, "ambiguous_number_to_source")
                    elif not candidates.intersection(bound):
                        flag("review", where, "citation_occurrence_without_bound_claim")
    return counts


def check(draft, ledger, root, check_numbered=False):
    findings = []

    def flag(level, at, code):
        findings.append({"level": level, "at": at, "code": code})

    def rows(record, key, at):
        items = record.get(key)
        if not isinstance(items, list):
            flag("error", at, key + "_must_be_array")
            return []
        return items

    def indexed(items, group):
        result = {}
        for pos, item in enumerate(items, 1):
            at = f"{group}[{pos}]"
            key = clean(item.get("id")) if isinstance(item, dict) else ""
            if not key:
                flag("error", at, "missing_id")
            elif key in result:
                flag("error", at, "duplicate_id")
            else:
                result[key] = item
        return result

    if not isinstance(ledger, dict):
        raise ValueError("ledger must be a JSON object")
    if not root.is_dir():
        raise ValueError("source-root must be an existing directory")
    blocks = manuscript_blocks(draft)
    if not blocks:
        flag("error", "draft", "empty_main_text")
    sources = indexed(rows(ledger, "sources", "ledger"), "sources")
    claims = indexed(rows(ledger, "claims", "ledger"), "claims")
    if not claims:
        flag("review", "ledger", "no_claims")
    if not sources:
        flag("review", "ledger", "no_sources")
    lines_by_id = {}
    files = {}
    for key, source in sources.items():
        if source.get("marker") is not None and not isinstance(source["marker"], str):
            flag("error", key, "marker_must_be_text")
        filename = source.get("path")
        if filename is None or filename == "":
            flag("review", key, "no_machine_readable_source")
            continue
        if not isinstance(filename, str):
            flag("error", key, "path_must_be_text")
            continue
        try:
            path = (root / filename).resolve()
            path.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            flag("error", key, "path_invalid_or_outside_source_root")
            continue
        try:
            if path not in files:
                files[path] = path.read_text(encoding="utf-8-sig").splitlines()
            lines_by_id[key] = files[path]
        except UnicodeDecodeError:
            flag("review", key, "source_needs_text_extraction")
        except (OSError, ValueError):
            flag("error", key, "source_unreadable_or_missing")

    verified = 0
    for key, claim in claims.items():
        text = clean(claim.get("text"))
        if not text or not any(text in block for block in blocks):
            flag("error", key, "claim_missing_from_single_body_paragraph")
        if not clean(claim.get("kind")):
            flag("error", key, "missing_claim_kind")
        links = rows(claim, "links", key)
        if not links:
            flag("review", key, "no_evidence_links")
        for pos, link in enumerate(links, 1):
            at = f"{key}/links[{pos}]"
            if not isinstance(link, dict):
                flag("error", at, "link_must_be_object")
                continue
            source_id = clean(link.get("source"))
            if source_id not in sources:
                flag("error", at, "unknown_source")
                continue
            marker = clean(sources[source_id].get("marker"))
            if marker and not marked(text, marker):
                flag("error", at, "citation_missing_from_claim")
            quote, locator = clean(link.get("quote")), clean(link.get("locator"))
            if not locator:
                flag("review", at, "missing_locator")
            if not quote:
                flag("review", at, "missing_source_quote")
                continue
            if source_id not in lines_by_id:
                continue
            lines = lines_by_id[source_id]
            span = re.fullmatch(r"L(\d+)(?:\s*[-–—]\s*L?(\d+))?", locator)
            if span:
                first, last = int(span[1]), int(span[2] or span[1])
                if not 1 <= first <= last <= len(lines):
                    flag("error", at, "invalid_line_range")
                    continue
                lines = lines[first - 1:last]
            elif locator:
                flag("review", at, "verify_non_line_locator")
            if quote not in clean("\n".join(lines)):
                flag("error", at, "quote_missing_from_source_or_range")
            else:
                verified += 1
    count_report = {}
    if check_numbered:
        count_report["numbered"] = numbered_citations(blocks, sources, claims, flag)
    levels = {entry["level"] for entry in findings}
    return {"status": "error" if "error" in levels else "review" if levels else "pass", **count_report,
            "sources": len(sources), "claims": len(claims), "matched_quotes": verified,
            "findings": findings,
            "scope": "Checks listed anchors only. Manually assess unlisted claims, metadata, meaning, comparisons, figures and gap/contribution support."}


def evidence_table(ledger, result):
    def cell(value):
        if not isinstance(value, str) or not value.strip():
            return "—"
        value = html.escape(value, quote=False).replace("|", "&#124;")
        return "<br>".join(value.splitlines())

    by_location = {}
    global_issue = False
    for item in result["findings"]:
        at = item["at"]
        by_location.setdefault(at, []).append(item)
        if at in {"draft", "ledger"} or at.startswith(("body[", "sources[", "claims[")):
            global_issue = True
    status = {"pass": "所列文本锚点已定位", "review": "有待核项", "error": "有错误需处理"}
    lines = ["# 论断与来源映射", "", "文本核验：" + status[result["status"]] + "。"
             "请作者判断原文是否支持论断、比较及贡献。", "",
             "| 论断 ID | 稿件原句 | 来源 ID | 来源文件 | 定位 | 原文短引 | 处理状态 |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    sources = {}
    if isinstance(ledger.get("sources"), list):
        for source in ledger["sources"]:
            if isinstance(source, dict):
                sources.setdefault(clean(source.get("id")), source)
    claims = ledger.get("claims")
    for claim in claims if isinstance(claims, list) else ():
        claim = claim if isinstance(claim, dict) else {}
        key = clean(claim.get("id"))
        links = claim.get("links")
        for pos, link in enumerate(links if isinstance(links, list) and links else [{}], 1):
            link = link if isinstance(link, dict) else {}
            source_id = clean(link.get("source"))
            source = sources.get(source_id, {})
            issues = [v for at in (key, source_id, f"{key}/links[{pos}]") for v in by_location.get(at, [])]
            if issues:
                label = "需修正" if any(v["level"] == "error" for v in issues) else "待核"
                label += "（" + "、".join(dict.fromkeys(v["code"] for v in issues)) + "）"
            elif global_issue:
                label = "待核（整稿或证据表有待处理项）"
            else:
                label = "原句及摘录已定位"
            fields = (key, claim.get("text"), source_id, source.get("path"), link.get("locator"),
                      link.get("quote"), label)
            lines.append("| " + " | ".join(cell(field) for field in fields) + " |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("draft", "ledger", "source-root"):
        parser.add_argument("--" + arg, required=True, type=Path)
    parser.add_argument("--report", type=Path, help="optional JSON output file")
    parser.add_argument("--table", type=Path, help="optional editable Markdown claim-to-source table")
    parser.add_argument("--check-numbered", action="store_true",
                        help="check each [n] occurrence in the body; set one source.marker='[n]' per number")
    args = parser.parse_args()
    try:
        outputs = [path.resolve() for path in (args.report, args.table) if path]
        if len(set(outputs)) != len(outputs) or set(outputs) & {args.draft.resolve(), args.ledger.resolve()}:
            parser.error("--report and --table must differ from each other and both input files")
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    try:
        ledger = json.loads(args.ledger.read_text(encoding="utf-8-sig"))
        if outputs and isinstance(ledger, dict) and isinstance(ledger.get("sources"), list):
            for source in ledger["sources"]:
                name = source.get("path") if isinstance(source, dict) else None
                if isinstance(name, str) and name:
                    try:
                        source_path = (args.source_root / name).resolve()
                    except (OSError, RuntimeError, ValueError):
                        continue  # check() reports invalid source paths.
                    if source_path in outputs:
                        parser.error(f"--report or --table would overwrite source: {name}")
        result = check(args.draft.read_text(encoding="utf-8-sig"), ledger,
                       args.source_root.resolve(), args.check_numbered)
    except (ValueError, OSError, RuntimeError) as exc:
        result = {"status": "error", "message": str(exc)}
    report = json.dumps(result, ensure_ascii=False, indent=2)
    print(report)
    if args.report:
        try:
            args.report.write_text(report + "\n", encoding="utf-8")
        except OSError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    if args.table:
        if "findings" not in result:
            print("--table: unable to generate table: " + result["message"], file=sys.stderr)
            return 1
        try:
            args.table.write_text(evidence_table(ledger, result), encoding="utf-8")
        except OSError as exc:
            print(f"--table: {exc}", file=sys.stderr)
            return 1
    return int(result["status"] == "error")


if __name__ == "__main__":
    sys.exit(main())
