"""Locate literal term variants in the editable draft, within a supplied scope."""

import argparse
import json
import re
import sys
from pathlib import Path


def literal(text):
    # A short Latin term should not match inside a different word. Chinese text
    # need not have word separators on either side of a term.
    left = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", text) else ""
    right = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", text) else ""
    return re.compile(left + re.escape(text) + right)


def check(text, glossary):
    lines = text.splitlines()
    terms = glossary.get("terms") if isinstance(glossary, dict) else None
    if not isinstance(terms, list):
        raise ValueError("expected a terms array")
    hits = []
    for term in terms:
        if not isinstance(term, dict):
            raise ValueError("each term must be an object")
        preferred, variants = term.get("preferred"), term.get("variants")
        if not isinstance(preferred, str) or not preferred.strip() or not isinstance(variants, list):
            raise ValueError("provide a preferred spelling and a variants array")
        scope = term.get("lines", [1, max(1, len(lines))])
        if (not isinstance(scope, list) or len(scope) != 2 or
                not all(type(n) is int for n in scope) or
                not 1 <= scope[0] <= scope[1] <= max(1, len(lines))):
            raise ValueError(f"invalid inclusive line range for {preferred}")
        for variant in variants:
            if not isinstance(variant, str) or not variant.strip() or variant == preferred:
                raise ValueError(f"invalid variant for {preferred}")
            pattern = literal(variant)
            canonical = literal(preferred)
            for i in range(scope[0] - 1, min(scope[1], len(lines))):
                line = lines[i]
                # "impedance" inside preferred "electrochemical impedance" is fine.
                accepted = [m.span() for m in canonical.finditer(line)]
                for m in pattern.finditer(line):
                    if any(a <= m.start() and m.end() <= b for a, b in accepted):
                        continue
                    hits.append({"line": i + 1, "column": m.start() + 1, "found": variant,
                                 "preferred_if_same_concept": preferred,
                                 "context": line[max(0, m.start() - 36):m.end() + 36]})
    return {"status": "review_needed" if hits else "no_flags",
            "terms_checked": len(terms), "occurrences": hits}


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("draft", type=Path)
    cli.add_argument("glossary", type=Path)
    args = cli.parse_args()
    try:
        report = check(args.draft.read_text(encoding="utf-8-sig"),
                       json.loads(args.glossary.read_text(encoding="utf-8-sig")))
        print(json.dumps(report, ensure_ascii=False, indent=2))
    except (ValueError, OSError) as error:
        sys.exit(f"Cannot check terms: {error}")
