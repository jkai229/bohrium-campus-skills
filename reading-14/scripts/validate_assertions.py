#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_assertions.py — 校验断言记录（字段 / 受控关系 / 锚点 / 去重 / 方向）。

用法:
  python3 validate_assertions.py <assertions.jsonl|.json> <pages.txt> \
      --vocab <relation_vocab.json> [--report <report.json>] [--strict]

断言文件: 每行一个 JSON 对象 (.jsonl) 或 JSON 数组 (.json)。
pages.txt: build_manifest.py 输出的页文本, 页间以换页符 \\f 分隔。

校验项:
  - 必填字段齐全且非空 (assertion_id/status/assertion/subject/predicate/object/
    polarity/evidence/source/confidence/quality)
  - predicate.relation 在受控词表 keys 中; predicate.iri 与词表一致 (不一致仅告警)
  - polarity ∈ {positive, negative}; status ∈ 枚举
  - evidence 每条 quote 在 pages.txt 中定位: verified / fuzzy / page_mismatch / not_found
  - 疑似重复 (主体+关系+客体归一化后相同)
  - 方向疑似颠倒 (方向性关系的 subject/object 互换对)

退出码: 0 全部通过; 1 存在 hard error (缺字段/关系非法/锚点 not_found/证据为空)。
仅依赖 Python 标准库。
"""
import argparse
import json
import os
import re
import sys

PAGE_SEP = "\f"
STATUS_OK = {"verified", "inferred", "uncertain", "conflict", "not_reported"}
POLARITY_OK = {"positive", "negative"}
REQUIRED = ["assertion_id", "status", "assertion", "subject", "predicate",
            "object", "polarity", "evidence", "source", "confidence", "quality"]
SUBJ_OBJ_KEYS = ["text"]
DIRECTIONAL = {"causes", "contributes_to", "increases", "decreases", "regulates",
               "part_of", "has_part", "is_a", "produces", "encodes", "expresses",
               "binds", "located_in", "measured_by", "observed_in", "compared_to",
               "predicts", "derived_from", "proposes", "equivalent_to"}


def log(msg):
    print(msg, file=sys.stderr)


def load_assertions(path):
    with open(path, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        return []
    if text[0] == "[":
        data = json.loads(text)
        if not isinstance(data, list):
            raise ValueError("JSON 顶层应为数组")
        return data
    recs = []
    for i, line in enumerate(text.splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            recs.append(json.loads(line))
        except json.JSONDecodeError as e:
            raise ValueError("第 %d 行不是合法 JSON: %s" % (i, e))
    return recs


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def norm_fuzzy(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\-–—‐_]+", "", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s


def split_pages(pages_text):
    pages = pages_text.split(PAGE_SEP)
    return [p for p in pages if p.strip()]


def locate(quote, pages):
    """在页文本中定位 quote. 返回 (best_status, best_page, match_pages).

    best_status: verified(精确)/fuzzy(模糊)/not_found; match_pages: 命中页码列表。
    """
    q_exact = norm_ws(quote)
    q_fuzzy = norm_fuzzy(quote)
    if not q_exact:
        return "not_found", None, []
    hit_pages, fuzzy_pages = [], []
    for pi, page in enumerate(pages, start=1):
        p_exact = norm_ws(page)
        p_fuzzy = norm_fuzzy(page)
        if q_exact in p_exact:
            hit_pages.append(pi)
        elif q_fuzzy and q_fuzzy in p_fuzzy:
            fuzzy_pages.append(pi)
    if hit_pages:
        return "verified", hit_pages[0], hit_pages
    if fuzzy_pages:
        return "fuzzy", fuzzy_pages[0], fuzzy_pages
    return "not_found", None, []


def key3(rec):
    s = norm_fuzzy(rec.get("subject", {}).get("text", ""))
    r = rec.get("predicate", {}).get("relation", "")
    o = norm_fuzzy(rec.get("object", {}).get("text", ""))
    return (s, r, o)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("assertions")
    ap.add_argument("pages")
    ap.add_argument("--vocab", required=True)
    ap.add_argument("--report")
    ap.add_argument("--strict", action="store_true",
                    help="fuzzy 也视为不通过 (默认仅告警)")
    args = ap.parse_args()

    try:
        recs = load_assertions(args.assertions)
    except (OSError, ValueError) as e:
        log("错误: 无法读取断言文件: %s" % e)
        return 2
    if not os.path.isfile(args.pages):
        log("错误: pages.txt 不存在: %s" % args.pages)
        return 2
    try:
        vocab = json.load(open(args.vocab, encoding="utf-8"))
        rel_keys = {r["key"] for r in vocab.get("relations", [])}
        rel_iri = {r["key"]: r.get("iri") for r in vocab.get("relations", [])}
    except (OSError, ValueError) as e:
        log("错误: 无法读取词表: %s" % e)
        return 2

    pages_text = open(args.pages, encoding="utf-8", errors="replace").read()
    pages = split_pages(pages_text)
    n_pages = len(pages)

    errors, warnings, results = [], [], []
    seen = {}
    for rec in recs:
        rid = rec.get("assertion_id", "<未命名>")
        item = {"assertion_id": rid, "checks": [], "anchor": {}}
        # 1) 必填字段
        for k in REQUIRED:
            if k not in rec or rec[k] is None or rec[k] == "" or rec[k] == []:
                item["checks"].append("missing:" + k)
                errors.append("%s: 缺字段 %s" % (rid, k))
        for side in ("subject", "object"):
            if side in rec and isinstance(rec[side], dict):
                if not rec[side].get("text"):
                    item["checks"].append("missing:%s.text" % side)
                    errors.append("%s: %s.text 为空" % (rid, side))
        pred = rec.get("predicate", {}) if isinstance(rec.get("predicate"), dict) else {}
        if not pred.get("text"):
            errors.append("%s: predicate.text 为空" % rid)
            item["checks"].append("missing:predicate.text")
        if pred.get("relation") not in rel_keys:
            errors.append("%s: relation 非法: %r (不在词表)" % (rid, pred.get("relation")))
            item["checks"].append("relation:illegal")
        elif pred.get("relation") and rel_iri.get(pred["relation"]) and \
                pred.get("iri") and pred["iri"] != rel_iri[pred["relation"]]:
            warnings.append("%s: predicate.iri 与词表不一致 (%s vs %s)"
                            % (rid, pred["iri"], rel_iri[pred["relation"]]))
            item["checks"].append("relation:iri_mismatch")
        # 2) 枚举
        if rec.get("status") not in STATUS_OK:
            errors.append("%s: status 非法: %r" % (rid, rec.get("status")))
            item["checks"].append("status:illegal")
        if rec.get("polarity") not in POLARITY_OK:
            errors.append("%s: polarity 非法: %r" % (rid, rec.get("polarity")))
            item["checks"].append("polarity:illegal")
        # 3) 证据锚点
        evs = rec.get("evidence", [])
        if not isinstance(evs, list) or not evs:
            errors.append("%s: evidence 为空" % rid)
            item["checks"].append("evidence:empty")
        else:
            for ev in evs:
                eid = ev.get("evidence_id", "?")
                quote = ev.get("quote", "")
                st, page_hit, pages_hit = locate(quote, pages)
                ev["_anchor_status"] = st
                ev["_match_pages"] = pages_hit
                item["anchor"][eid] = {"status": st, "match_pages": pages_hit,
                                       "declared_page": ev.get("page")}
                if st == "not_found":
                    errors.append("%s: 证据 %s 的 quote 在 pages.txt 未找到" % (rid, eid))
                    item["checks"].append("anchor:not_found")
                elif st == "fuzzy":
                    if args.strict:
                        errors.append("%s: 证据 %s 仅模糊匹配 (第 %s 页)" % (rid, eid, page_hit))
                        item["checks"].append("anchor:fuzzy")
                    else:
                        warnings.append("%s: 证据 %s 仅模糊匹配 (第 %s 页)" % (rid, eid, page_hit))
                        item["checks"].append("anchor:fuzzy")
                else:
                    if ev.get("page") not in (None, "") and page_hit is not None \
                            and ev["page"] != page_hit:
                        errors.append("%s: 证据 %s 声明第 %s 页, 实际第 %s 页"
                                      % (rid, eid, ev["page"], page_hit))
                        item["checks"].append("anchor:page_mismatch")
                    else:
                        item["checks"].append("anchor:verified")
                if ev.get("page") is not None and \
                        (not isinstance(ev["page"], int) or
                         ev["page"] < 1 or ev["page"] > n_pages):
                    warnings.append("%s: 证据 %s 页码越界: %r" % (rid, eid, ev.get("page")))
                    item["checks"].append("anchor:page_out_of_range")
        # 4) 去重
        k = key3(rec)
        if k[0] and k[2]:
            if k in seen:
                warnings.append("%s: 疑似与 %s 重复 (主体+关系+客体相同)"
                                % (rid, seen[k]))
                item["checks"].append("dup_candidate")
            else:
                seen[k] = rid
        # 5) 方向颠倒 (跨断言检查)
        if k[0] and k[2] and k[1] in DIRECTIONAL:
            swap = (k[2], k[1], k[0])
            if swap in seen:
                warnings.append("%s: 主体客体与 %s 互换 (方向性关系 %s, 请核对方向)"
                                % (rid, seen[swap], k[1]))
                item["checks"].append("direction_warning")
        results.append(item)

    report = {
        "total": len(recs),
        "errors": len(errors),
        "warnings": len(warnings),
        "pages": n_pages,
        "errors_list": errors,
        "warnings_list": warnings,
        "items": results,
    }
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
    for e in errors:
        log("ERROR: " + e)
    for w in warnings:
        log("WARN : " + w)
    log("总计 %d 条, errors=%d, warnings=%d" % (len(recs), len(errors), len(warnings)))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
