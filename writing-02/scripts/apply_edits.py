"""Apply source-anchored language edits to UTF-8 text. Python 3, standard library."""

import argparse
import json
import sys
from pathlib import Path


def revision(source, plan):
    edits = plan.get("segments") if isinstance(plan, dict) else None
    if not isinstance(edits, list):
        raise ValueError("the edit plan must contain a segments array")
    positioned = []
    seen = set()
    for edit in edits:
        keys = ("id", "original", "revised", "type", "reason")
        if not isinstance(edit, dict) or not all(
            isinstance(edit.get(k), str) and edit[k].strip() for k in keys
        ):
            raise ValueError("each edit needs a nonempty id, original, revised, type, and reason")
        sid, old = edit["id"], edit["original"]
        if sid in seen:
            raise ValueError(f"{sid}: duplicate id")
        seen.add(sid)
        if "start" in edit:
            start = edit["start"]
            if type(start) is not int or start < 0 or not source.startswith(old, start):
                raise ValueError(f"{sid}: original does not match source at supplied start")
        else:
            start = source.find(old)
            if start < 0:
                raise ValueError(f"{sid}: original was not found verbatim")
            if source.find(old, start + 1) >= 0:
                raise ValueError(f"{sid}: repeated source text; supply its zero-based character start")
        positioned.append((start, start + len(old), edit))

    cursor = 0
    pieces = []
    ledger = []
    for start, end, edit in sorted(positioned, key=lambda v: v[0]):
        if start < cursor:
            raise ValueError(f"{edit['id']}: overlapping edits; combine them at sentence level")
        pieces.extend((source[cursor:start], edit["revised"]))
        ledger.append(dict(edit, start=start, end=end,
                           line=source.count("\n", 0, start) + 1,
                           end_line=source.count("\n", 0, end - 1) + 1))
        cursor = end
    pieces.append(source[cursor:])
    return "".join(pieces), ledger


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="immutable UTF-8 source snapshot")
    parser.add_argument("plan", type=Path, help="JSON object with a segments array")
    parser.add_argument("out_dir", type=Path, help="work directory for revised.txt and changes.json")
    args = parser.parse_args()
    try:
        source = args.source.read_bytes().decode("utf-8")
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        clean, ledger = revision(source, plan)
        targets = [args.out_dir / "revised.txt", args.out_dir / "changes.json"]
        if any(t.resolve() in {args.source.resolve(), args.plan.resolve()} for t in targets):
            raise ValueError("output files would overwrite an input")
        args.out_dir.mkdir(parents=True, exist_ok=True)
        targets[0].write_bytes(clean.encode("utf-8"))
        payload = {"source": args.source.name, "segments": ledger}
        targets[1].write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"{len(ledger)} edits applied; revised.txt and changes.json written")
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"Cannot apply edits: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
