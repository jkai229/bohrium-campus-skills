#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidence_locate.py — 在语料段落索引中确定性定位证据片段（生成期工具, 非事后校验）。

用法:
  python3 evidence_locate.py <corpus.json> --phrase "..." [--phrase ...] [--json]
  python3 evidence_locate.py <corpus.json> --graph <graph.json> [--json]

输入: load_corpus.py 生成的 corpus.json（sources + paragraphs）。
输出: 每个短语的 status(exact/fuzzy/not_found) 与位置 (source_id/paragraph_id/section/context)。

用途: 让「找证据位置」变成确定性计算, 模型据此填 source_id/paragraph_id,
      而不是凭印象猜段落编号；并保证 evidence.quote 逐字来自语料。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def norm_fuzzy(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\-–—‐_]+", "", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s


def locate(phrase, paragraphs):
    q_exact = norm_ws(phrase)
    q_fuzzy = norm_fuzzy(phrase)
    if not q_exact:
        return "not_found", []
    matches, best_status = [], "not_found"
    for p in paragraphs:
        p_norm = norm_ws(p.get("text", ""))
        status = None
        if q_exact in p_norm:
            status = "exact"
            haystack, q = p_norm, q_exact
        elif q_fuzzy and q_fuzzy in norm_fuzzy(p.get("text", "")):
            status = "fuzzy"
            haystack, q = norm_fuzzy(p.get("text", "")), q_fuzzy
        if status is None:
            continue
        if status == "exact":
            best_status = "exact"
        elif best_status != "exact":
            best_status = "fuzzy"
        idx = haystack.find(q)
        ctx_start = max(0, idx - 40)
        ctx_end = min(len(haystack), idx + len(q) + 40)
        matches.append({
            "source_id": p.get("source_id"),
            "paragraph_id": p.get("paragraph_id"),
            "section": p.get("section"),
            "match_status": status,
            "context": haystack[ctx_start:ctx_end],
        })
    return best_status, matches


def collect_phrases(args):
    phrases = list(args.phrase)
    if args.graph:
        data = json.load(open(args.graph, encoding="utf-8"))
        graph = data.get("graph", data)
        for node in (graph.get("nodes", []) if isinstance(graph, dict) else []):
            for ev in (node.get("sources") or []):
                if ev.get("quote"):
                    phrases.append(ev["quote"])
        for edge in (graph.get("edges", []) if isinstance(graph, dict) else []):
            for ev in (edge.get("evidence") or []):
                if ev.get("quote"):
                    phrases.append(ev["quote"])
    return phrases


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("corpus")
    ap.add_argument("--phrase", action="append", default=[])
    ap.add_argument("--graph")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    corpus = json.load(open(args.corpus, encoding="utf-8"))
    paragraphs = corpus.get("paragraphs", [])
    phrases = collect_phrases(args)

    results = []
    for ph in phrases:
        status, matches = locate(ph, paragraphs)
        results.append({"phrase": ph, "status": status, "matches": matches})

    if args.json:
        print(json.dumps({"total": len(results), "results": results},
                         ensure_ascii=False, indent=2))
    else:
        for r in results:
            if r["status"] == "not_found":
                print("NOT_FOUND  %s" % r["phrase"][:80])
            else:
                for m in r["matches"]:
                    print("%-6s %s::%s  %s" %
                          (r["status"].upper(), m["source_id"],
                           m["paragraph_id"], r["phrase"][:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
