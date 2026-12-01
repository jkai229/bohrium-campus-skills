#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_anchors.py — 校验断言锚点引文能否在页文本中找到.

用法:
  python3 validate_anchors.py <claims.jsonl> <pages.txt> [--report <report.json>]

claims.jsonl: 每行一个 JSON 对象, 至少含:
  claim_id   字符串
  quote      原文逐字引文 (10~200 字符)
  page       页码 (1 起)
可选: para, kind, text。

判定规则 (对每条 claim):
  verified        在 claim.page 页找到引文 (精确子串, 忽略空白/大小写)
  verified_fuzzy  在 claim.page 页模糊命中 (去空白后 difflib 相似度 ≥ 0.85)
  page_mismatch   在 page±1 页命中 → 建议页码
  not_found       任何页都未命中
报告写入 --report (默认 <claims>.anchor_report.json), 同时打印人读摘要。
退出码: 0 正常完成; 2 输入文件缺失。校验失败不代表退出码非零。
仅依赖 Python 标准库。
"""
import difflib
import json
import os
import re
import sys

PAGE_SEP = "\f"
FUZZY_THRESHOLD = 0.85
MIN_QUOTE = 8


def norm(s):
    return re.sub(r"\s+", "", s or "").lower()


def load_pages(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    pages = [p for p in text.split(PAGE_SEP) if p.strip()]
    if len(pages) == 1:
        # 无换页符时按 ===PAGE:n=== 再试
        parts, cur = [], []
        for line in text.splitlines():
            m = re.match(r"^\s*={3,}\s*PAGE[:：]?\s*(\d+)\s*={3,}\s*$",
                         line, re.I)
            if m:
                if cur:
                    parts.append("\n".join(cur)); cur = []
                continue
            cur.append(line)
        if cur:
            parts.append("\n".join(cur))
        if len(parts) > 1:
            pages = parts
    return pages


def find_exact(page_text, qnorm):
    return qnorm in norm(page_text)


def fuzzy_ratio(qnorm, page_text):
    """在页文本中滑窗找最佳相似度 (先 quick_ratio 粗筛)。"""
    pn = norm(page_text)
    q = qnorm
    if len(pn) < len(q) // 2:
        return 0.0, None
    # 以引文首尾片段定位候选窗口
    anchors = set()
    for tok in (q[:12], q[-12:]):
        if not tok:
            continue
        start = 0
        while True:
            i = pn.find(tok, start)
            if i < 0:
                break
            anchors.add(i)
            start = i + 1
    if not anchors:
        anchors = {0}
    best, best_win = 0.0, None
    for i in anchors:
        for j in (i - len(q), i, i + len(q) // 2):
            if j < 0:
                continue
            win = pn[j:j + len(q) + 40]
            sm = difflib.SequenceMatcher(None, q, win)
            if sm.real_quick_ratio() < 0.6:
                continue
            r = sm.ratio()
            if r > best:
                best, best_win = r, win
    return best, best_win


def main():
    if len(sys.argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    claims_path, pages_path = sys.argv[1], sys.argv[2]
    report_path = None
    if "--report" in sys.argv:
        report_path = sys.argv[sys.argv.index("--report") + 1]
    else:
        report_path = os.path.splitext(claims_path)[0] + ".anchor_report.json"
    for p in (claims_path, pages_path):
        if not os.path.isfile(p):
            log = print
            log("错误: 文件不存在: %s" % p, file=sys.stderr)
            return 2
    pages = load_pages(pages_path)
    if not pages:
        print("错误: pages.txt 无内容", file=sys.stderr)
        return 2
    results = []
    with open(claims_path, encoding="utf-8", errors="replace") as f:
        for lineno, line in enumerate(f, start=1):
            line = line.strip()
            if not line:
                continue
            try:
                c = json.loads(line)
            except json.JSONDecodeError as e:
                results.append({"claim_id": "line%d" % lineno,
                                "status": "bad_record", "error": str(e)})
                continue
            cid = c.get("claim_id", "line%d" % lineno)
            quote = (c.get("quote") or "").strip()
            try:
                page = int(c.get("page"))
            except (TypeError, ValueError):
                results.append({"claim_id": cid, "status": "bad_record",
                                "error": "page 缺失或非整数"})
                continue
            if len(quote) < MIN_QUOTE:
                results.append({"claim_id": cid, "status": "bad_record",
                                "error": "quote 过短 (<%d 字符)" % MIN_QUOTE})
                continue
            qnorm = norm(quote)
            r = {"claim_id": cid, "page": page, "quote": quote[:120]}
            if 1 <= page <= len(pages) and find_exact(pages[page - 1], qnorm):
                r.update(status="verified", score=1.0)
            elif 1 <= page <= len(pages):
                ratio, win = fuzzy_ratio(qnorm, pages[page - 1])
                if ratio >= FUZZY_THRESHOLD:
                    r.update(status="verified_fuzzy", score=round(ratio, 3),
                             matched=(win or "")[:120])
                else:
                    # 邻页兜底 (页码 ±1 偏差)
                    found = None
                    for dp in (1, -1):
                        npg = page + dp
                        if 1 <= npg <= len(pages) and \
                                find_exact(pages[npg - 1], qnorm):
                            found = npg
                            break
                    if found:
                        r.update(status="page_mismatch",
                                 suggested_page=found)
                    else:
                        # 全篇扫描: 引文在其他页 → 页码错得较远
                        anypage = next(
                            (i + 1 for i, p in enumerate(pages)
                             if find_exact(p, qnorm)), None)
                        if anypage:
                            r.update(status="wrong_page",
                                     suggested_page=anypage)
                        else:
                            r.update(status="not_found",
                                     score=round(ratio, 3),
                                     best_match=(win or "")[:120])
            else:
                r.update(status="bad_record",
                         error="page %d 超出页数 %d" % (page, len(pages)))
            results.append(r)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump({"total": len(results),
                   "results": results}, f, ensure_ascii=False, indent=2)
    counts = {}
    for r in results:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print("锚点校验: 共 %d 条 -> %s" % (len(results), counts))
    for r in results:
        if r["status"] in ("page_mismatch", "wrong_page"):
            print("  [%s] 页码偏差: 声称 p%d, 实际在 p%d 找到" %
                  (r["claim_id"], r["page"], r["suggested_page"]))
        elif r["status"] == "not_found":
            print("  [%s] 未找到引文 (p%d): %s..." %
                  (r["claim_id"], r["page"], r["quote"][:60]))
    print("报告: %s" % report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
