#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""align_entities.py — 实体对齐的确定性脚手架（抽取缩写-全称候选 + 枚举对齐候选）。

用法:
  python3 align_entities.py abbr <corpus.json> [--json] [--min-len 2]
      从语料段落里抽取「全称 (ABBR)」与「ABBR (全称)」候选对，输出带证据位置。

  python3 align_entities.py candidates <graph.json> <corpus.json> [--json]
      枚举节点间的对齐候选（重复/大小写变体/别名/缩写/scope 冲突），
      供模型裁决 merged / distinct / unresolved，输出每条候选的建议与证据。

定位：这是「生成期脚手架」，把「找哪些实体可能同指」变成确定性计算，模型据此
写 graph.alignments 并给出合并/独立依据；脚本不自动合并任何节点。
仅依赖 Python 标准库。
"""
import argparse
import json
import re
import sys
import unicodedata


def log(msg):
    print(msg, file=sys.stderr)


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def canonical_key(s):
    """大小写敏感身份键：NFC 归一 + 视觉相近连字符统一为 '-' + 折叠空白。

    不删除连字符（保留化学键/复合词信息），不转小写（CO≠Co）。
    """
    s = unicodedata.normalize("NFC", s or "")
    # 各种连字符/减号（en-dash/em-dash/figure-dash/horizontal-bar/minus/hyphen-bullet）
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043]", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonical_key_ci(s):
    return canonical_key(s).lower()


# 英文功能词：做首字母匹配时跳过，避免「DFT (density functional theory)」因
# functional/theory 的首字母对不上而被误拒
FUNC_WORDS = {"of", "and", "the", "for", "with", "a", "an", "in", "on", "to",
              "by", "via", "using", "based", "from"}

PAREN_ABBR_RE = re.compile(r"\(\s*([A-Za-z][A-Za-z0-9]{1,7})\s*\)")
ABBR_FULL_RE = re.compile(
    r"\b([A-Z][A-Z0-9]{1,7})\s*\(\s*([A-Z][A-Za-z0-9\-–/ ]{2,64}?)\s*\)")
CN_FULL_ABBR_RE = re.compile(
    r"([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9\-]{1,30})\s*（\s*([A-Za-z][A-Za-z0-9]{1,8})\s*）")
CN_ABBR_FULL_RE = re.compile(
    r"([A-Za-z][A-Za-z0-9]{1,8})\s*（\s*([\u4e00-\u9fff][\u4e00-\u9fffA-Za-z0-9\-]{1,30})\s*）")


def initials_of(full):
    words = re.split(r"[^A-Za-z0-9]+", full or "")
    initials = []
    for w in words:
        if not w:
            continue
        if w.lower() in FUNC_WORDS:
            continue
        initials.append(w[0].upper())
    return initials


def abbr_matches(full, abbr):
    """ABBR 的每个字母是否都能在 full 的实词首字母中找到（顺序容差）。"""
    initials = initials_of(full)
    if not initials:
        return False
    abbr_letters = list(abbr.upper())
    j = 0
    for ch in abbr_letters:
        while j < len(initials) and initials[j] != ch:
            j += 1
        if j >= len(initials):
            return False
        j += 1
    return True


def _lookback_full_name(before, abbr):
    """从 (ABBR) 前文反向找全称：取最短的连续实词后缀，其首字母能按序拼出 ABBR。"""
    words = re.split(r"[^A-Za-z0-9]+", before or "")
    words = [w for w in words if w]
    if not words:
        return None
    abbr_letters = list(abbr.upper())
    # 只保留实词（跳过功能词），但保留原始词序与原文词
    significant = [(i, w) for i, w in enumerate(words) if w.lower() not in FUNC_WORDS]
    if not significant:
        return None
    # 从后往前枚举起点，找最短后缀
    for start in range(len(significant) - 1, -1, -1):
        idxs = [significant[k][0] for k in range(start, len(significant))]
        seg_words = [words[k] for k in idxs]
        if abbr_matches(" ".join(seg_words), abbr):
            # 还原为原文片段（取 words 从 idxs[0] 到 idxs[-1]，含中间功能词）
            lo, hi = idxs[0], idxs[-1]
            full = " ".join(words[lo:hi + 1])
            return full
    return None


def extract_abbr(corpus, min_len=2):
    """从语料段落抽取缩写候选对。返回 [{full, abbr, source_id, paragraph_id, quote, direction}]。"""
    pairs, seen = [], set()
    paragraphs = corpus.get("paragraphs", [])
    for p in paragraphs:
        text = p.get("text", "")
        sid, pid = p.get("source_id"), p.get("paragraph_id")
        # 1) 全称 (ABBR)：先找 (ABBR)，再向前回看全称
        for m in PAREN_ABBR_RE.finditer(text):
            abbr = m.group(1)
            if len(abbr) < min_len or not re.search(r"[A-Za-z]", abbr):
                continue
            # 只认「多为大写」的缩写（至少一半是大写或全大写）
            upper_ratio = sum(1 for c in abbr if c.isupper()) / max(1, len(abbr))
            if upper_ratio < 0.5:
                continue
            before = text[:m.start()]
            full = _lookback_full_name(before, abbr)
            if not full or len(full) < 3:
                continue
            key = (canonical_key_ci(full), canonical_key_ci(abbr))
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"full": full, "abbr": abbr, "source_id": sid,
                          "paragraph_id": pid, "direction": "full(abbr)",
                          "matched": abbr_matches(full, abbr),
                          "quote": _sentence_containing(text, full)})
        # 2) ABBR (全称)
        for abbr, full in ABBR_FULL_RE.findall(text):
            full, abbr = norm_ws(full), norm_ws(abbr)
            if len(abbr) < min_len or len(full) < 3:
                continue
            # full 必须是短语（含小写字母），排除「DFT (DFT)」或把缩写误当全称
            if not any(c.islower() for c in full):
                continue
            key = (canonical_key_ci(full), canonical_key_ci(abbr))
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"full": full, "abbr": abbr, "source_id": sid,
                          "paragraph_id": pid, "direction": "abbr(full)",
                          "matched": abbr_matches(full, abbr),
                          "quote": _sentence_containing(text, abbr)})
        # 3) 中文全称（缩写）
        for m in CN_FULL_ABBR_RE.finditer(text):
            full, abbr = norm_ws(m.group(1)), norm_ws(m.group(2))
            if len(abbr) < min_len:
                continue
            key = (canonical_key_ci(full), canonical_key_ci(abbr))
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"full": full, "abbr": abbr, "source_id": sid,
                          "paragraph_id": pid, "direction": "cn-full(abbr)",
                          "matched": True,
                          "quote": _sentence_containing(text, full)})
        # 4) 中文缩写（全称）
        for m in CN_ABBR_FULL_RE.finditer(text):
            abbr, full = norm_ws(m.group(1)), norm_ws(m.group(2))
            if len(abbr) < min_len:
                continue
            key = (canonical_key_ci(full), canonical_key_ci(abbr))
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"full": full, "abbr": abbr, "source_id": sid,
                          "paragraph_id": pid, "direction": "cn-abbr(full)",
                          "matched": True,
                          "quote": _sentence_containing(text, abbr)})
    return pairs


def _sentence_containing(text, needle):
    """返回含 needle 的最短句子片段，作为证据上下文。"""
    if not text or not needle:
        return ""
    sentences = re.split(r"(?<=[.!?。！？])\s+", text)
    for s in sentences:
        if needle in s:
            return norm_ws(s)[:240]
    # 退而求其次：取 needle 前后窗口
    i = text.find(needle)
    if i < 0:
        return norm_ws(text)[:240]
    return norm_ws(text[max(0, i - 60):i + len(needle) + 60])


def build_abbr_index(corpus):
    """返回 {ci_full: set(abbr), ci_abbr: set(full)} 与 {abbr_ci: full_ci} 首选映射。"""
    pairs = extract_abbr(corpus)
    full_to_abbr, abbr_to_full = {}, {}
    for pr in pairs:
        fk, ak = canonical_key_ci(pr["full"]), canonical_key_ci(pr["abbr"])
        full_to_abbr.setdefault(fk, set()).add(pr["abbr"])
        abbr_to_full.setdefault(ak, set()).add(pr["full"])
    return full_to_abbr, abbr_to_full, pairs


def _src_of(n):
    s = (n.get("sources") or [{}])[0]
    return str(s.get("source_id")) if s.get("source_id") else None


def candidate_pairs(graph, corpus):
    """枚举节点对齐候选。返回 [{node_a, node_b, reason, evidence, suggested}]。"""
    g = graph.get("graph", graph) if isinstance(graph, dict) else graph
    nodes = g.get("nodes", []) if isinstance(g, dict) else []
    full_to_abbr, abbr_to_full, abbr_pairs = build_abbr_index(corpus)
    # 有歧义的缩写（一个缩写对应多个全称）→ 不能作为合并证据
    ambiguous_abbrs = {k for k, v in abbr_to_full.items() if len(v) > 1}

    def names_of(n):
        return [n.get("name")] + (n.get("aliases") or [])

    cands = []
    n = len(nodes)
    for i in range(n):
        for j in range(i + 1, n):
            a, b = nodes[i], nodes[j]
            an, bn = canonical_key(a.get("name")), canonical_key(b.get("name"))
            same_type = a.get("type") == b.get("type")
            cross = _src_of(a) and _src_of(b) and _src_of(a) != _src_of(b)
            # 1) 大小写敏感同键 → 区分跨篇实例 vs 概念
            if an and an == bn:
                if same_type and cross and a.get("scope") == b.get("scope") == "instance":
                    cands.append(_cand(a, b, "same_name_instance_risk", "medium", "distinct",
                                       "跨篇同名且均为 instance（样品/模型实例/数据集），很可能是不同对象，需显式证据"))
                elif same_type:
                    cands.append(_cand(a, b, "exact_name", "high", "merged", None))
                continue
            # 2) 大小写不敏感同键（大小写不同）→ 弱候选，需证据
            if an and canonical_key_ci(an) == canonical_key_ci(bn) and an != bn:
                cands.append(_cand(a, b, "case_variant", "low", "unresolved",
                                   "仅大小写不同（如 CO/Co），需额外证据确认是否同指"))
                continue
            # 3) 别名互指：a 的名称/别名 == b 的名称/别名（大小写敏感）
            aset = {canonical_key(x) for x in names_of(a) if canonical_key(x)}
            bset = {canonical_key(x) for x in names_of(b) if canonical_key(x)}
            overlap = aset & bset
            if overlap and same_type:
                # 若重叠项是有歧义的缩写（一个缩写多个全称），不作为合并证据
                ambig_overlap = [x for x in overlap
                                 if canonical_key_ci(x) in ambiguous_abbrs]
                if ambig_overlap:
                    cands.append(_cand(a, b, "acronym_collision", "low", "unresolved",
                                       "共享缩写 %s 有多个全称（%s），不能据此合并，需按上下文确认"
                                       % (ambig_overlap[0],
                                          ", ".join(sorted(abbr_to_full[canonical_key_ci(ambig_overlap[0])])))))
                else:
                    cands.append(_cand(a, b, "alias_overlap", "high", "merged", None))
                continue
            # 4) 缩写歧义：a 的名称是有歧义的缩写，b 是其全称之一 → 需按上下文确认
            ak, bk = canonical_key_ci(a.get("name")), canonical_key_ci(b.get("name"))
            if ak in ambiguous_abbrs and bk in abbr_to_full[ak]:
                cands.append(_cand(a, b, "acronym_collision", "low", "unresolved",
                                   "缩写 %s 有多个全称（%s），需按上下文确定此处是否指 %s"
                                   % (a.get("name"), ", ".join(sorted(abbr_to_full[ak])), b.get("name"))))
                continue
            # 5) 缩写-全称互指：a 是 b 的全称（或反之），且缩写无歧义
            if ak in full_to_abbr and any(canonical_key_ci(x) == bk for x in full_to_abbr[ak]):
                cands.append(_cand(a, b, "abbreviation", "high", "merged",
                                   "语料中 %s 的定义为 %s" % (a.get("name"), b.get("name"))))
                continue
            if bk in full_to_abbr and any(canonical_key_ci(x) == ak for x in full_to_abbr[bk]):
                cands.append(_cand(a, b, "abbreviation", "high", "merged",
                                   "语料中 %s 的定义为 %s" % (b.get("name"), a.get("name"))))
                continue
            # 6) scope 冲突：同名 concept 与 instance → 提示需明确
            if same_type and canonical_key_ci(an) == canonical_key_ci(bn) and \
               a.get("scope") != b.get("scope"):
                cands.append(_cand(a, b, "scope_mismatch", "low", "distinct",
                                   "scope 不同（concept vs instance），通常不合并"))
    return cands, abbr_pairs


def _cand(a, b, reason, confidence, suggested, note):
    sa = (a.get("sources") or [{}])[0]
    sb = (b.get("sources") or [{}])[0]
    return {
        "node_a": a.get("node_id"), "node_b": b.get("node_id"),
        "name_a": a.get("name"), "name_b": b.get("name"),
        "type_a": a.get("type"), "type_b": b.get("type"),
        "reason": reason, "confidence": confidence,
        "suggested_decision": suggested, "note": note,
        "evidence": [
            {"source_id": sa.get("source_id"), "paragraph_id": sa.get("paragraph_id"),
             "quote": sa.get("quote")},
            {"source_id": sb.get("source_id"), "paragraph_id": sb.get("paragraph_id"),
             "quote": sb.get("quote")},
        ],
    }


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd")
    p_abbr = sub.add_parser("abbr")
    p_abbr.add_argument("corpus")
    p_abbr.add_argument("--json", action="store_true")
    p_abbr.add_argument("--min-len", type=int, default=2)
    p_cand = sub.add_parser("candidates")
    p_cand.add_argument("graph")
    p_cand.add_argument("corpus")
    p_cand.add_argument("--json", action="store_true")
    args = ap.parse_args()

    if args.cmd == "abbr":
        corpus = json.load(open(args.corpus, encoding="utf-8"))
        pairs = [p for p in extract_abbr(corpus, args.min_len)]
        if args.json:
            print(json.dumps({"count": len(pairs), "pairs": pairs},
                             ensure_ascii=False, indent=2))
        else:
            for p in pairs:
                flag = "OK " if p["matched"] else "~  "
                print("%s %-22s ↔ %-8s  %s::%s  %s" % (
                    flag, p["full"][:22], p["abbr"][:8], p["source_id"],
                    p["paragraph_id"], (p["quote"] or "")[:60]))
        return 0

    if args.cmd == "candidates":
        graph = json.load(open(args.graph, encoding="utf-8"))
        corpus = json.load(open(args.corpus, encoding="utf-8"))
        cands, abbr_pairs = candidate_pairs(graph, corpus)
        if args.json:
            print(json.dumps({"abbr_pairs": len(abbr_pairs),
                              "candidates": cands}, ensure_ascii=False, indent=2))
        else:
            for c in cands:
                print("[%s] %-14s %s ↔ %s → %s%s" % (
                    c["confidence"], c["reason"], c["name_a"][:24],
                    c["name_b"][:24], c["suggested_decision"],
                    ("  (%s)" % c["note"][:50]) if c["note"] else ""))
        return 0

    ap.print_help()
    return 2


if __name__ == "__main__":
    sys.exit(main())
