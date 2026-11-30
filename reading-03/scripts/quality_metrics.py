#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""quality_metrics.py — 机器计算与评分口径对齐的质量指标.

用法:
  python3 quality_metrics.py --bilingual <bilingual_restored.json> \
      [--protected <bilingual.json>] --glossary <glossary.json> \
      --verification <verification.json> --out <quality_metrics.json>

输出四项可直接复核的指标 (对应题面「术语稳 / 段落全 / 关系准」的口径):
  1. terminology_consistency_rate  术语一致率: 锁定术语中译名无违规的比例
  2. completeness_rate             长文完整率: 计划内段中已产出译文的比例
  3. fact_preservation_rate        事实准确率: 数字/文献编号/占位符全部保留的段比例
  4. placeholder_integrity_rate    占位符完整性: 回填后无缺失/自造占位符的比例

每个指标都给出 numerator/denominator 与定义, 供评审无需重跑即可核验。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys

NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
CITE_BRACKET_RE = re.compile(r"\[\d+(?:\s*[,-\u2013]\s*\d+)*\]")
FACT_TYPES = {"missing_number", "missing_citation", "leftover_placeholder"}
TERM_ISSUE_TYPES = {"term_translation_not_found", "term_partial_coverage",
                    "forbidden_variant"}
ASCII_LETTERS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")


def _ratio(num, den):
    if den <= 0:
        return 1.0
    return max(0.0, min(1.0, num / den))


def extract_checkable_numbers(text):
    out = []
    for m in NUMBER_RE.finditer(text or ""):
        s, e = m.span()
        if s > 0 and text[s - 1] in ASCII_LETTERS:
            continue
        if e < len(text) and text[e] in ASCII_LETTERS:
            continue
        out.append(m.group(0))
    return out


def norm_num(s):
    return re.sub(r"[\s,]", "", s)


def norm_cite(s):
    return re.sub(r"\s+", "", s)


def term_source_count(term, text):
    if re.search(r"[\u4e00-\u9fff]", term):
        return text.count(term)
    return len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
                          text, re.I))


def compute(bilingual, protected, glossary, verification):
    segments = bilingual.get("segments", [])
    skipped_ids = {x["id"] for x in bilingual.get("skipped", [])}
    in_scope = [s for s in segments
                if not s.get("verbatim") and s["id"] not in skipped_ids]
    translated = [s for s in in_scope if (s.get("target") or "").strip()]

    # 1) 长文完整率
    n_in_scope = len(in_scope)
    n_translated = len(translated)
    completeness = _ratio(n_translated, n_in_scope)

    # 2) 术语一致率: 直接按锁定术语表逐项重算 (不依赖 verification 的术语条目,
    #    因其不含结构化 term 名)
    locked_terms = [t for t in (glossary or {}).get("terms", [])
                    if t.get("status") == "locked" and t.get("translation")]
    terms_consistent = 0
    term_details = []
    for t in locked_terms:
        term, tr = t.get("term", ""), t.get("translation", "")
        src_cnt = tgt_cnt = fv_hits = 0
        for seg in in_scope:
            tgt = seg.get("target", "") or ""
            src_cnt += term_source_count(term, seg.get("source", "") or "")
            tgt_cnt += tgt.count(tr)
            for fv in t.get("forbidden_variants", []) or []:
                if not fv:
                    continue
                if re.search(r"[\u4e00-\u9fff]", fv):
                    if len(fv) >= 2:
                        fv_hits += tgt.replace(tr, "").count(fv)
                else:
                    fv_hits += len(re.findall(
                        r"(?<![A-Za-z0-9])" + re.escape(fv) + r"(?![A-Za-z0-9])",
                        tgt, re.I))
        ok = (src_cnt == 0) or (tgt_cnt >= src_cnt and fv_hits == 0)
        if ok:
            terms_consistent += 1
        else:
            term_details.append({"term": term, "translation": tr,
                                 "source_count": src_cnt,
                                 "target_count": tgt_cnt,
                                 "forbidden_hits": fv_hits})
    term_consistency = _ratio(terms_consistent, len(locked_terms))

    # 3) 事实准确率: 段级 (该段数字/文献编号/占位符是否全部保留)
    fact_failed = {x.get("segment") for x in
                   (verification or {}).get("failed", [])
                   if x.get("type") in FACT_TYPES}
    fact_ok_segments = sum(1 for s in in_scope if s["id"] not in fact_failed)
    fact_preservation = _ratio(fact_ok_segments, n_in_scope)

    # 4) 占位符完整性: 回填后 leftover 数 / 受保护跨度总数
    total_spans = 0
    if protected:
        total_spans = sum(len(s.get("_formula_map", {}) or {})
                          for s in protected.get("segments", []))
    leftovers = sum(len(s.get("_restore_leftovers", []) or [])
                    for s in segments)
    placeholder_integrity = _ratio(total_spans - leftovers, total_spans) \
        if total_spans > 0 else (1.0 if leftovers == 0 else 0.0)

    return {
        "metrics": {
            "terminology_consistency_rate": round(term_consistency, 4),
            "completeness_rate": round(completeness, 4),
            "fact_preservation_rate": round(fact_preservation, 4),
            "placeholder_integrity_rate": round(placeholder_integrity, 4),
        },
        "counts": {
            "locked_terms": len(locked_terms),
            "terms_consistent": terms_consistent,
            "segments_in_scope": n_in_scope,
            "segments_translated": n_translated,
            "segments_fact_ok": fact_ok_segments,
            "protected_spans_total": total_spans,
            "placeholder_leftovers": leftovers,
        },
        "definitions": {
            "terminology_consistency_rate":
                "锁定术语中「译名出现次数≥原文次数且无禁用译名」的比例",
            "completeness_rate":
                "计划内(不含公式原样段与跳过段)已产出译文的比例",
            "fact_preservation_rate":
                "数字/文献编号/占位符全部保留的段占计划内段的比例",
            "placeholder_integrity_rate":
                "回填后无缺失/自造占位符的比例 (分母为受保护跨度总数)",
        },
        "term_details": term_details,
        "note": "指标与题面「术语稳/段落全/关系准」对齐, 可机器复核; "
                "占位符完整性需 --protected <bilingual.json> 提供回填前跨度总数, "
                "否则以 0 跨度计且仅有 leftover 时报 0。",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description="质量指标计算")
    ap.add_argument("--bilingual", required=True)
    ap.add_argument("--protected", default=None)
    ap.add_argument("--glossary", required=True)
    ap.add_argument("--verification", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    bilingual = json.load(open(args.bilingual, encoding="utf-8"))
    protected = json.load(open(args.protected, encoding="utf-8")) \
        if args.protected else None
    glossary = json.load(open(args.glossary, encoding="utf-8"))
    verification = json.load(open(args.verification, encoding="utf-8"))

    report = compute(bilingual, protected, glossary, verification)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    m = report["metrics"]
    print("quality: term=%.3f complete=%.3f fact=%.3f placeholder=%.3f -> %s"
          % (m["terminology_consistency_rate"], m["completeness_rate"],
             m["fact_preservation_rate"], m["placeholder_integrity_rate"],
             args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
