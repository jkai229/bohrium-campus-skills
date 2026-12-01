#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""normalize_relation.py — 把自然语言谓词短语确定性归一化到受控关系词表。

用法:
  python3 normalize_relation.py <relation_vocab.json> --phrase "采用" \
      [--phrase ...] [--json]

或从图谱文件批量归一化（每条 edge.relation_text）:
  python3 normalize_relation.py <relation_vocab.json> --graph <graph.json> [--json]

匹配: 对每个 alt_term 做大小写不敏感子串匹配; 命中多个时按「全词/最长匹配」打分。
输出: 每个短语 → {relation, iri, matched_alt_term, confidence}。
confidence: exact(全词相等) / substring(子串命中) / none(未命中, 给出建议)。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys


def normalize_term(s):
    return re.sub(r"\s+", " ", (s or "").strip()).lower()


def match_score(phrase_low, alt_low):
    if not alt_low:
        return (0, None)
    if phrase_low == alt_low:
        return (3, alt_low)
    if re.search(r"(?<!\w)" + re.escape(alt_low) + r"(?!\w)", phrase_low):
        return (2, alt_low)
    if alt_low in phrase_low:
        return (1, alt_low)
    if phrase_low in alt_low:
        return (1, alt_low)
    return (0, None)


def normalize(phrase, relations):
    p = normalize_term(phrase)
    best = (0, None, None)
    for r in relations:
        for alt in r.get("alt_terms", []):
            score, matched = match_score(p, normalize_term(alt))
            if score > best[0]:
                best = (score, r, matched)
    if best[0] == 0:
        return {"relation": None, "iri": None, "matched_alt_term": None,
                "confidence": "none",
                "suggest": [r["key"] for r in relations]}
    r = best[1]
    conf = "exact" if best[0] == 3 else "substring"
    return {"relation": r["key"], "iri": r.get("iri"),
            "matched_alt_term": best[2], "confidence": conf}


def load_graph_edges(path):
    data = json.load(open(path, encoding="utf-8"))
    graph = data.get("graph", data)
    edges = graph.get("edges", []) if isinstance(graph, dict) else []
    return edges


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("vocab")
    ap.add_argument("--phrase", action="append", default=[])
    ap.add_argument("--graph")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    vocab = json.load(open(args.vocab, encoding="utf-8"))
    relations = vocab.get("relations", [])

    phrases = list(args.phrase)
    if args.graph:
        for e in load_graph_edges(args.graph):
            t = e.get("relation_text")
            if t:
                phrases.append(t)

    results = [{"phrase": ph, **normalize(ph, relations)} for ph in phrases]

    if args.json:
        print(json.dumps({"total": len(results), "results": results},
                         ensure_ascii=False, indent=2))
    else:
        for r in results:
            if r["relation"] is None:
                print("NONE     %-24s → 建议: %s" %
                      (r["phrase"][:24], ", ".join(r["suggest"][:8])))
            else:
                print("%-9s %-24s → %s (%s)" %
                      (r["confidence"], r["phrase"][:24], r["relation"],
                       r["matched_alt_term"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
