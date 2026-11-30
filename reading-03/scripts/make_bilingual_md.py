#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_bilingual_md.py — 由回填后的 bilingual.json 生成双语对照文档.

用法:
  python3 make_bilingual_md.py <bilingual_restored.json> <out.md>
      [--glossary glossary.json] [--verification verification.json]

每段输出: 段号 + 页/栏 + 类型 标题行, 原文引用块, 译文段落。
跳过段标「未翻译 (原因)」; 不确定处原样保留 〔待核〕标记。
文末附锁定术语表与核验摘要 (如提供)。
"""
import argparse
import json
import sys

KIND_ZH = {"para": "正文", "heading": "标题", "caption": "图注/表注",
           "table_row": "表行", "eq": "公式", "reference": "参考文献"}
COL_ZH = {"L": "左栏", "R": "右栏", "": ""}


def main(argv=None):
    ap = argparse.ArgumentParser(description="双语对照文档")
    ap.add_argument("bilingual")
    ap.add_argument("out")
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--verification", default=None)
    args = ap.parse_args(argv)

    with open(args.bilingual, encoding="utf-8") as f:
        data = json.load(f)
    meta = data.get("meta", {})
    segments = data.get("segments", [])
    skipped = {x["id"]: x for x in data.get("skipped", [])}

    lines = []
    lines.append("# 双语对照译文: %s" % meta.get("title", ""))
    lines.append("")
    lines.append("- 页数: %s | 方向: %s → %s | 段数: %d"
                 % (meta.get("pages"), meta.get("lang_in"), meta.get("lang_out"),
                    len(segments)))
    if meta.get("scope"):
        lines.append("- 范围过滤: `%s`" % meta["scope"])
    if meta.get("column_warning_pages"):
        lines.append("- 双栏页 (已按列切分): %s" % meta["column_warning_pages"])
    lines.append("")
    lines.append("---")
    lines.append("")

    for seg in segments:
        seg_id = seg.get("id")
        col = COL_ZH.get(seg.get("col", ""), seg.get("col", ""))
        kind = KIND_ZH.get(seg.get("kind"), seg.get("kind", ""))
        loc = "p%02d" % (seg.get("page") or 0)
        if col:
            loc += " %s" % col
        lines.append("### %s · %s · %s" % (seg_id, loc, kind))
        lines.append("")
        if seg.get("verbatim"):
            lines.append("> (原样保留, 不翻译)")
            lines.append("")
            lines.append("```")
            lines.append(seg.get("source", ""))
            lines.append("```")
            lines.append("")
            continue
        lines.append("> %s" % seg.get("source", ""))
        lines.append("")
        if seg_id in skipped:
            lines.append("**未翻译** (%s)" % skipped[seg_id].get("reason", "未说明"))
        else:
            tgt = seg.get("target") or ""
            st = seg.get("status") or ""
            if not tgt.strip():
                lines.append("**未翻译** (无译文, 见 result.json status)")
            else:
                if st == "uncertain":
                    lines.append("**译文 (含待核标记)**: %s" % tgt)
                else:
                    lines.append("**译文**: %s" % tgt)
        lines.append("")

    glossary = None
    if args.glossary:
        with open(args.glossary, encoding="utf-8") as f:
            glossary = json.load(f)
    if glossary and glossary.get("terms"):
        lines.append("---")
        lines.append("")
        lines.append("## 锁定术语表")
        lines.append("")
        lines.append("| 术语 | 译名 | 状态 |")
        lines.append("|---|---|---|")
        for t in glossary["terms"]:
            lines.append("| %s | %s | %s |" % (
                t.get("term", ""), t.get("translation", ""), t.get("status", "")))
        lines.append("")

    if args.verification:
        with open(args.verification, encoding="utf-8") as f:
            ver = json.load(f)
        s = ver.get("summary", {})
        lines.append("## 机器核验摘要")
        lines.append("")
        lines.append("- 计划内 %d 段, 已译 %d 段, 跳过 %d 段; failed %d, needs_review %d"
                     % (s.get("segments_in_scope", 0), s.get("segments_translated", 0),
                        s.get("segments_skipped", 0), s.get("failed_count", 0),
                        s.get("needs_review_count", 0)))
        if ver.get("failed"):
            lines.append("")
            lines.append("### failed (需人工介入)")
            lines.append("")
            for x in ver["failed"]:
                lines.append("- %s %s: %s" % (x.get("segment"), x.get("type"), x.get("detail")))
        if ver.get("needs_review"):
            lines.append("")
            lines.append("### needs_review (如实保留)")
            lines.append("")
            for x in ver["needs_review"][:50]:
                lines.append("- %s %s: %s" % (x.get("segment"), x.get("type"), x.get("detail")))
        lines.append("")

    with open(args.out, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("bilingual doc: %d 段 -> %s" % (len(segments), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
