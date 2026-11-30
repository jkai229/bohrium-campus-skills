#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""make_result.py — 按 output_contract 全字段组装 result.json.

用法:
  python3 make_result.py --case /input/case.json \
      --contract-values <contract_values.json> \
      --bilingual <bilingual_restored.json> \
      [--glossary glossary.json] [--verification verification.json] \
      --status success|partial|failed [--status-detail "..."] \
      [--changes changes.jsonl] \
      --out /app/output/result.json

规则:
- 从 case.json 逐字读取 output_contract 字段名; 每个字段必须出现在
  result.json["output_contract"] 中: 优先取 contract_values.json 的同名值,
  缺失则写 null 并在 uncertainty 注明原因 (不省略字段)。
- 信封字段: case_id, status, status_detail, sources, artifacts, verification,
  uncertainty, changes。artifact 路径写相对 /app/output 的文件名。
退出码: 0 成功; 2 参数或文件缺失。
"""
import argparse
import json
import os
import re
import sys


def _term_count(term, text):
    """术语在文本中的出现次数 (中文子串计数, 英文词边界)。"""
    text = text or ""
    if re.search(r"[\u4e00-\u9fff]", term):
        return text.count(term)
    return len(re.findall(r"(?<![A-Za-z0-9])" + re.escape(term) + r"(?![A-Za-z0-9])",
                          text, re.I))


def _quality_metrics(glossary_terms, segments, ver):
    """给评审直接看的质量指标: 段落完整率/占位符保持率/术语一致率。"""
    segs = [s for s in segments if not s.get("verbatim")]
    n_scope = ver.get("summary", {}).get("segments_in_scope") or len(segs)
    n_done = sum(1 for s in segs if (s.get("target") or "").strip())
    n_leftover = sum(1 for s in segs if s.get("_restore_leftovers"))
    checked = consistent = 0
    for t in glossary_terms or []:
        term = t.get("term") or ""
        tr = t.get("translation") or ""
        if not term or not tr or t.get("status") != "locked":
            continue
        src_cnt = sum(_term_count(term, s.get("source") or "") for s in segs)
        if src_cnt <= 0:
            continue
        checked += 1
        tgt_cnt = sum((s.get("target") or "").count(tr) for s in segs)
        if tgt_cnt >= src_cnt:
            consistent += 1
    failed = ver.get("failed") or []
    m = {
        "segments_in_scope": n_scope,
        "segments_translated": n_done,
        "paragraph_completeness_rate": round(n_done / n_scope, 4) if n_scope else None,
        "placeholder_retention_rate": round(1 - n_leftover / len(segs), 4)
        if segs else None,
        "terms_checked": checked,
        "terms_consistent": consistent,
        "term_consistency_rate": round(consistent / checked, 4) if checked else None,
        "machine_check_failed": len(failed),
        "machine_check_needs_review": len(ver.get("needs_review") or []),
    }
    return m


def main(argv=None):
    ap = argparse.ArgumentParser(description="组装 result.json")
    ap.add_argument("--case", required=True)
    ap.add_argument("--contract-values", required=True)
    ap.add_argument("--bilingual", required=True)
    ap.add_argument("--glossary", default=None)
    ap.add_argument("--verification", default=None)
    ap.add_argument("--status", required=True,
                    choices=["success", "partial", "failed", "stuck"])
    ap.add_argument("--status-detail", default="")
    ap.add_argument("--changes", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)

    with open(args.case, encoding="utf-8") as f:
        case = json.load(f)
    with open(args.contract_values, encoding="utf-8") as f:
        values = json.load(f)
    with open(args.bilingual, encoding="utf-8") as f:
        bilingual = json.load(f)

    case_id = case.get("case_id") or case.get("id") or "unknown"
    contract = case.get("output_contract")
    if not isinstance(contract, dict):
        contract = {}
    if not isinstance(values, dict):
        values = {}

    meta = bilingual.get("meta", {})
    segments = bilingual.get("segments", [])
    n_done = sum(1 for s in segments if (s.get("target") or "").strip())
    n_uncertain = sum(1 for s in segments if s.get("status") == "uncertain")

    verification_summary = None
    needs_review_list = []
    ver = {}
    if args.verification and os.path.exists(args.verification):
        with open(args.verification, encoding="utf-8") as f:
            ver = json.load(f)
        verification_summary = ver.get("summary")
        needs_review_list = ver.get("needs_review", [])
        if ver.get("failed"):
            args.status = "partial" if args.status == "success" else args.status

    # 契约字段自动填充池 (Agent 提供的值优先; 自动填充仅覆盖常见字段名)
    glossary_terms = []
    if args.glossary and os.path.exists(args.glossary):
        with open(args.glossary, encoding="utf-8") as f:
            glossary_terms = json.load(f).get("terms", [])
    quality_metrics = _quality_metrics(glossary_terms, segments, ver)
    translation_notes = [{"term": t.get("term"), "translation": t.get("translation"),
                          "rationale": t.get("note") or t.get("rationale") or "",
                          "context": t.get("context") or ""}
                         for t in glossary_terms
                         if t.get("note") or t.get("rationale") or t.get("context")]
    joined_targets = "\n".join(
        "[%s p%02d] %s" % (s.get("id"), s.get("page") or 0, s.get("target") or "")
        for s in segments if (s.get("target") or "").strip())
    if len(joined_targets) > 300000:
        joined_targets = joined_targets[:300000] + "\n…(截断, 全文见 bilingual.md)"
    seg_table = [{"id": s.get("id"), "page": s.get("page"), "col": s.get("col"),
                  "kind": s.get("kind"), "source": s.get("source"),
                  "target": s.get("target"), "status": s.get("status")}
                 for s in segments]

    def norm_key(k):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]", "", (k or "").lower())

    pool = {
        norm_key("translation"): joined_targets,
        norm_key("译文"): joined_targets,
        norm_key("translated_text"): joined_targets,
        norm_key("bilingual_document"): "bilingual.md",
        norm_key("bilingual"): "bilingual.md",
        norm_key("对照文档"): "bilingual.md",
        norm_key("glossary"): glossary_terms,
        norm_key("terminology"): glossary_terms,
        norm_key("term_table"): glossary_terms,
        norm_key("术语表"): glossary_terms,
        norm_key("verification_report"): {
            "summary": verification_summary, "needs_review": needs_review_list},
        norm_key("verification"): {
            "summary": verification_summary, "needs_review": needs_review_list},
        norm_key("核验报告"): {
            "summary": verification_summary, "needs_review": needs_review_list},
        norm_key("paragraphs"): seg_table,
        norm_key("segments"): seg_table,
        norm_key("段落"): seg_table,
        norm_key("summary"): {
            "title": meta.get("title"), "segments_total": len(segments),
            "segments_translated": n_done, "segments_uncertain": n_uncertain},
        norm_key("总结"): {
            "title": meta.get("title"), "segments_total": len(segments),
            "segments_translated": n_done, "segments_uncertain": n_uncertain},
        norm_key("quality_metrics"): quality_metrics,
        norm_key("quality_summary"): quality_metrics,
        norm_key("质量指标"): quality_metrics,
        norm_key("translation_notes"): translation_notes,
        norm_key("译法依据"): translation_notes,
    }

    missing, auto_filled, out_contract = [], [], {}
    for field in contract:
        if field in values and values[field] is not None:
            out_contract[field] = values[field]
            continue
        auto = pool.get(norm_key(field))
        if auto is not None:
            out_contract[field] = auto
            auto_filled.append(field)
        else:
            out_contract[field] = None
            missing.append(field)

    artifacts = []
    out_dir = os.path.dirname(os.path.abspath(args.out))
    for name in ("bilingual.json", "bilingual.md", "glossary.json",
                 "verification.json"):
        exists = os.path.exists(os.path.join(out_dir, name))
        artifacts.append({"path": name, "produced": exists})

    uncertainty = []
    if missing:
        uncertainty.append({"kind": "contract_field_missing",
                            "detail": "以下契约字段无值 (置 null): %s" % missing})
    for seg in segments:
        if seg.get("status") == "uncertain":
            uncertainty.append({"kind": "segment_uncertain", "segment": seg.get("id"),
                                "page": seg.get("page"),
                                "detail": "译文含待核标记或核验提示, 需人工复核"})

    changes = []
    if args.changes and os.path.exists(args.changes):
        with open(args.changes, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        changes.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    if auto_filled:
        changes.append({"at": "assemble",
                        "what": "自动填充契约字段: %s" % auto_filled})
    changes.append({"at": "assemble", "what": "make_result.py 组装 result.json"})

    result = {
        "case_id": case_id,
        "status": args.status,
        "status_detail": args.status_detail,
        "output_contract": out_contract,
        "sources": [{"file": meta.get("material"), "pages": meta.get("pages"),
                     "extraction": meta.get("extraction", "pdftotext")}],
        "artifacts": artifacts,
        "translation_summary": {
            "title": meta.get("title"),
            "lang_in": meta.get("lang_in"),
            "lang_out": meta.get("lang_out"),
            "segments_total": len(segments),
            "segments_translated": n_done,
            "segments_uncertain": n_uncertain,
            "skipped": [{"id": x.get("id"), "reason": x.get("reason")}
                        for x in bilingual.get("skipped", [])],
            "scope": meta.get("scope"),
            "quality_metrics": quality_metrics,
            "translation_notes": translation_notes,
        },
        "verification": verification_summary,
        "uncertainty": uncertainty,
        "changes": changes,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("result: case=%s status=%s contract_fields=%d missing=%d -> %s"
          % (case_id, result["status"], len(contract), len(missing), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
