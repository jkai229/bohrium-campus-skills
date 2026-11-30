#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""evidence_locate.py — 在页文本中确定性定位证据片段（生成期工具, 非事后校验）。

用法:
  python3 evidence_locate.py <pages.txt> --phrase "..." [--phrase ...] \
      [--json] [--context 120]

或从断言文件批量定位（每条 evidence.quote）:
  python3 evidence_locate.py <pages.txt> --assertions <assertions.jsonl> [--json]

输出: 每个短语的 status(exact/fuzzy/not_found) 与匹配位置 (page/paragraph/line/context)。
用途: 让「找证据位置」变成确定性计算, 模型据此填写 page/paragraph, 而不是凭空猜页码。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys

PAGE_SEP = "\f"


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def norm_fuzzy(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\-–—‐_]+", "", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s


def split_pages(text):
    return [p for p in text.split(PAGE_SEP) if p.strip()]


def paragraph_blocks(page):
    """把原始页按空行切成块, 返回 [(norm_text, raw_lines, start_line)]。"""
    lines = page.splitlines()
    blocks, buf, buf_start = [], [], 0
    for i, ln in enumerate(lines):
        if ln.strip() == "":
            if buf:
                blocks.append((norm_ws("\n".join(buf)), buf, buf_start))
                buf, buf_start = [], i + 1
        else:
            if not buf:
                buf_start = i
            buf.append(ln)
    if buf:
        blocks.append((norm_ws("\n".join(buf)), buf, buf_start))
    return blocks


def locate(phrase, pages):
    q_exact = norm_ws(phrase)
    q_fuzzy = norm_fuzzy(phrase)
    if not q_exact:
        return "not_found", []
    matches, best_status = [], "not_found"
    for pi, page in enumerate(pages, start=1):
        p_norm = norm_ws(page)
        status = None
        if q_exact in p_norm:
            status = "exact"
            haystack = p_norm
            q = q_exact
        elif q_fuzzy and q_fuzzy in norm_fuzzy(page):
            status = "fuzzy"
            haystack = norm_fuzzy(page)
            q = q_fuzzy
        if status is None:
            continue
        if status == "exact":
            best_status = "exact"
        elif best_status != "exact":
            best_status = "fuzzy"
        # 段落定位
        blocks = paragraph_blocks(page)
        para = None
        for bi, (bnorm, braw, bline) in enumerate(blocks, start=1):
            if status == "exact" and q in bnorm:
                para = bi
                break
            if status == "fuzzy" and q in norm_fuzzy(bnorm):
                para = bi
                break
        # 行号定位
        line_no = None
        if status == "exact":
            for li, ln in enumerate(page.splitlines(), start=1):
                if q in norm_ws(ln):
                    line_no = li
                    break
        # 上下文窗口
        idx = haystack.find(q)
        ctx_start = max(0, idx - 60)
        ctx_end = min(len(haystack), idx + len(q) + 60)
        matches.append({
            "page": pi, "paragraph": para, "line": line_no,
            "match_status": status,
            "context": p_norm[ctx_start:ctx_end] if status == "exact" else None,
        })
    return best_status, matches


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pages")
    ap.add_argument("--phrase", action="append", default=[])
    ap.add_argument("--assertions")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--context", type=int, default=120)
    args = ap.parse_args()

    text = open(args.pages, encoding="utf-8", errors="replace").read()
    pages = split_pages(text)

    phrases = list(args.phrase)
    if args.assertions:
        data = open(args.assertions, encoding="utf-8").read().strip()
        recs = json.loads(data) if data.startswith("[") else \
            [json.loads(l) for l in data.splitlines() if l.strip()]
        for r in recs:
            for ev in (r.get("evidence") or []):
                if ev.get("quote"):
                    phrases.append(ev["quote"])

    results = []
    for ph in phrases:
        status, matches = locate(ph, pages)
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
                    print("%-6s p%d 段%s 行%s  %s" %
                          (r["status"].upper(), m["page"], m["paragraph"],
                           m["line"], r["phrase"][:60]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
