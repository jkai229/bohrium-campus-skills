#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""split_claims.py — 拆句脚手架：把段落切成句子并标注复合句标志（供模型确认拆分）。

用法:
  python3 split_claims.py <text_file> [--json] [--page N]
  或: python3 split_claims.py --text "..." [--json] [--page N]

输出: 每个句子一行 {index, page, sentence, markers, needs_split}。
  markers: 命中的连接词类别 (conjunction/counter/causal/comparative)。
  needs_split: 含连接词即建议拆分（最终由模型按 decomposition-rules.md §1 裁定）。

注意: 本脚本是「脚手架」, 只做句子边界切分与复合句标志提示, 不做句法分析;
主体/谓词/客体的最终抽取由模型完成并经 validate_assertions.py 校验。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys

SENT_SPLIT = re.compile(r"(?<=[。．.!?！？;；])\s*")

MARKERS = {
    "conjunction": ["and", " or ", "as well as", "both", "not only",
                    "以及", "并且", "而且", "且", "和", "同时", "并"],
    "counter": ["but", "however", "although", "though", "whereas", "yet",
                "但", "然而", "但是", "不过", "而", "却"],
    "causal": ["because", "therefore", "thus", "hence", "since", "so that",
               "therefore", "导致", "因此", "从而", "所以", "由于", "因为",
               "使得", "致使"],
    "comparative": ["compared to", "compared with", "versus", "relative to",
                    "higher than", "lower than", "相比", "相对于", "优于",
                    "高于", "低于", "较"],
}


def detect(s):
    found = []
    for cat, terms in MARKERS.items():
        for t in terms:
            if t in s:
                found.append(cat)
                break
    return found


def split_sentences(text):
    parts = SENT_SPLIT.split(text)
    out, buf = [], ""
    for p in parts:
        buf += p
        if re.search(r"[。．.!?！？;；]$", buf.strip()):
            s = buf.strip()
            if s:
                out.append(s)
            buf = ""
    if buf.strip():
        out.append(buf.strip())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("text_file", nargs="?")
    ap.add_argument("--text")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--page", type=int)
    args = ap.parse_args()

    if args.text is not None:
        text = args.text
    elif args.text_file:
        text = open(args.text_file, encoding="utf-8", errors="replace").read()
    else:
        print(__doc__, file=sys.stderr)
        return 2

    sents = split_sentences(text)
    results = []
    for i, s in enumerate(sents, start=1):
        markers = detect(s)
        results.append({
            "index": i, "page": args.page, "sentence": s,
            "markers": markers, "needs_split": bool(markers),
        })
    if args.json:
        print(json.dumps({"total": len(results), "sentences": results},
                         ensure_ascii=False, indent=2))
    else:
        for r in results:
            flag = "SPLIT?" if r["needs_split"] else "      "
            print("[%d] %s %s" % (r["index"], flag, r["sentence"][:140]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
