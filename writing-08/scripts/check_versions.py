"""Check editor-specified version decisions against listed, clause-level evidence."""

import argparse
import json
from pathlib import Path
import re

from check_evidence import check, clean, manuscript_blocks, marked


CITATION = r"(?:\[[^\[\]]+\]|\\cite[pt]?\{[^{}]+\}|[（(][^()（）]*\d{4}[a-z]?[^()（）]*[）)])"
SCOPE = ("Only checks the supplied version decisions and local text anchors. A reader must "
         "discover omitted decisions, verify the version relationship and assess semantic support.")


def clause_body(text):
    prose = re.sub(CITATION, " ", text)
    # Keep decimal points and common abbreviations inside a clause.
    prose = re.sub(r"\b(?:et al|e\.g|i\.e|Fig|Dr)\.", " ", prose, flags=re.I)
    return prose.rstrip(" 。；;.!?！？")


def check_versions(draft, ledger, root, decisions):
    result = check(draft, ledger, root)
    findings = result["findings"]
    rules = decisions.get("rules") if isinstance(decisions, dict) else None
    if not isinstance(rules, list):
        raise ValueError("decisions.rules must be an array")

    def flag(at, code, level="error"):
        findings.append({"level": level, "at": at, "code": code})

    def indexed(key):
        rows = ledger.get(key)
        return {clean(r.get("id")): r for r in rows if isinstance(r, dict)} if isinstance(rows, list) else {}

    sources, claims = indexed("sources"), indexed("claims")
    markers = {key: clean(source.get("marker")) for key, source in sources.items()}
    blocks = manuscript_blocks(draft)
    if not rules:
        flag("decisions", "no_version_decisions", "review")
    seen = set()
    for number, rule in enumerate(rules, 1):
        at = f"rules[{number}]"
        if not isinstance(rule, dict):
            flag(at, "rule_must_be_object")
            continue
        rule_id, claim_id, current, reason = (clean(rule.get(k)) for k in ("id", "claim_id", "current_source", "reason"))
        old, mode = rule.get("retired_sources"), rule.get("mode", "current")
        if not rule_id or rule_id in seen or not reason:
            flag(at, "missing_id_reason_or_duplicate_rule_id")
        seen.add(rule_id)
        if claim_id not in claims or current not in sources:
            flag(at, "unknown_claim_or_current_source")
            continue
        if (not isinstance(old, list) or (mode == "historical" and not old)
                or any(not isinstance(key, str) or key not in sources for key in old)
                or current in old or mode not in ("current", "historical")):
            flag(at, "invalid_retired_sources_or_mode")
            continue
        if "notice_source" in rule:
            notice = clean(rule["notice_source"])
            if notice not in sources or not clean(sources[notice].get("path")):
                flag(at, "missing_notice_source_or_file")

        claim = claims[claim_id]
        text = clean(claim.get("text"))
        prose = clause_body(text)
        if not re.search(r"[\u3400-\u9fff]{2}|[^\W\d_]{2}", prose) or re.fullmatch(
                r"\s*(?:(?:参见|详见|见)?\s*(?:勘误|更正|修订)(?:通知|说明)?|(?:see\s+)?(?:corrigendum|erratum|correction))\s*",
                prose, re.I):
            flag(at, "anchor_needs_assertion")
        elif re.search(r"[。；;!?！？]|\.(?=\s|$)", prose):
            flag(at, "split_into_single_clause", "review")
        links = claim.get("links")
        bound = {clean(link.get("source")) for link in links if isinstance(link, dict)} if isinstance(links, list) else set()
        expected = {current} if mode == "current" else set(old)
        if mode == "historical" and not clean(rule.get("history_reason")):
            flag(at, "historical_use_needs_reason")
        if not expected.intersection(bound):
            flag(at, "required_version_not_linked")
        for key in expected.intersection(bound):
            marker = markers[key]
            if not marker or not marked(text, marker):
                flag(at, "required_version_marker_missing")
            elif list(markers.values()).count(marker) > 1:
                flag(at, "ambiguous_version_marker")
            if not clean(sources[key].get("path")):
                flag(at, "required_version_has_no_source_file")
        if mode == "current":
            # A ledger anchor can end between contiguous citation groups in the draft.
            contexts = [text]
            if text:
                for block in blocks:
                    for hit in re.finditer(re.escape(text), block):
                        tail = re.match(rf"(?:\s*{CITATION})*", block[hit.end():])[0]
                        contexts.append(text + tail)
            if bound.intersection(old) or any(markers[key] and marked(context, markers[key])
                                              for key in old for context in contexts):
                flag(at, "retired_version_in_current_clause")

    levels = {item["level"] for item in findings}
    result.update(status="error" if "error" in levels else "review" if levels else "pass",
                  rules=len(rules), scope=SCOPE)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("draft", "ledger", "source-root", "decisions"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    try:
        draft, ledger, decisions = (p.read_text(encoding="utf-8-sig") for p in (args.draft, args.ledger, args.decisions))
        result = check_versions(draft, json.loads(ledger), args.source_root.resolve(), json.loads(decisions))
    except (OSError, ValueError, RuntimeError) as error:
        result = {"status": "error", "message": str(error)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(result["status"] == "error")


if __name__ == "__main__":
    raise SystemExit(main())
