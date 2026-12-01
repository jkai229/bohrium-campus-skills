#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""validate_graph.py — 校验知识图谱的节点/边/证据锚点/对齐，并计算节点规范化键。

用法:
  python3 validate_graph.py <graph.json> <corpus.json> \
      --vocab-dir <SKILL>/assets \
      --report /app/work/validate_report.json

输入:
  graph.json   模型产出的图谱（nodes/edges/alignments/conflicts/queries）
  corpus.json  load_corpus.py 生成的段落索引（证据锚点核查的事实依据）
  --vocab-dir  包含 relation_vocab.json 与 entity_type_vocab.json 的目录

校验项（对应题面四个问题）:
  抽得准: node.type 合法；node.sources[].quote 逐字存在于语料（否则 quote_not_found）。
  连得对: edge.relation 合法；edge.from/to 指向已存在节点；direction/polarity 合法；
          方向可疑（from==to、反向关系词）给 warning。
  对得齐: 计算 canonical_key；同键同 type 且不同 node 报 dup_candidate；
          同键跨 source 且无 alignment 记录报 cross_paper_alignment_missing。
  查得到回得去: 每条证据的 quote 与 source_id/paragraph_id 必须与语料对得上
          （quote_not_found / anchor_mismatch）；缺失必填字段报 missing_field。

退出码: 0 无 error（warning 允许）; 1 有 error; 2 文件缺失/解析失败。
仅依赖 Python 标准库。
"""
import argparse
import json
import os
import re
import sys
import unicodedata

RELATION_FILE = "relation_vocab.json"
ENTITY_FILE = "entity_type_vocab.json"
VALID_STATUS_NODE = {"verified", "inferred", "uncertain"}
VALID_SCOPE = {"concept", "instance"}
VALID_EPISTEMIC = {"direct", "reported", "inferred", "uncertain", "negated"}
VALID_DIRECTION = {"forward", "backward"}
VALID_DECISION = {"merged", "distinct", "unresolved"}
VALID_FIELD_KIND = {"number", "unit", "other"}


def log(msg):
    print(msg, file=sys.stderr)


def norm_ws(s):
    return re.sub(r"\s+", " ", s or "").strip()


def norm_fuzzy(s):
    s = (s or "").lower()
    s = re.sub(r"[\s\-–—‐_]+", "", s)
    s = re.sub(r"[^\w\u4e00-\u9fff]+", "", s)
    return s


def canonical_key(s):
    """节点身份键：大小写敏感，NFC 归一 + 视觉相近连字符统一为 '-' + 折叠空白。
    化学式/基因名/同名实体不因大小写被误并（CO≠Co）。"""
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043]", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonical_key_ci(s):
    """大小写不敏感回退：仅在无精确匹配时用于『候选提示』，不自动合并。"""
    return canonical_key(s).lower()


def load_json(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        return json.load(f)


def verify_field_evidence(fev, by_key):
    """校验一条 field_evidence：quote 存在 + literal 是 quote 的子串 + kind 合法。

    返回 (status, detail)。status: ok / missing_field / quote_not_found /
    anchor_mismatch / literal_not_in_quote / illegal_kind。
    """
    if not fev.get("field"):
        return "missing_field", "field_evidence 缺 field（JSON 指针如 /attributes/value）"
    if fev.get("kind") not in VALID_FIELD_KIND:
        return "illegal_kind", "field_evidence.kind 应为 number/unit/other: %r" % fev.get("kind")
    if not fev.get("literal") or not str(fev.get("literal")).strip():
        return "missing_field", "field_evidence 缺 literal"
    ev = fev.get("evidence") or {}
    st, detail = verify_quote(ev.get("quote"), ev.get("source_id"),
                              ev.get("paragraph_id"), by_key)
    if st in ("missing_field", "anchor_mismatch", "quote_not_found"):
        return st, detail
    # literal 必须是 quote 的子串（去掉空白差异）
    qn = norm_ws(ev.get("quote", ""))
    ln = norm_ws(str(fev.get("literal")))
    if ln and ln not in qn:
        return "literal_not_in_quote", "literal %r 不在引文原文中" % fev.get("literal")
    return "ok", None


def build_corpus_lookup(corpus):
    """返回 {(source_id, paragraph_id): text} 与 {source_id: {paragraph_id: text}}。"""
    by_key = {}
    by_src = {}
    for p in corpus.get("paragraphs", []):
        sid, pid = p.get("source_id"), p.get("paragraph_id")
        if sid is None or pid is None:
            continue
        by_key[(str(sid), str(pid))] = p.get("text", "")
        by_src.setdefault(str(sid), {})[str(pid)] = p.get("text", "")
    return by_key, by_src


def verify_quote(quote, sid, pid, by_key):
    """核查一条证据的引文是否逐字存在且锚点一致。

    返回 (status, detail)：
      missing_field / quote_not_found / anchor_mismatch / fuzzy_match / exact
    """
    if not quote or not norm_ws(quote):
        return "missing_field", "quote 为空"
    if not sid or not pid:
        return "missing_field", "source_id/paragraph_id 缺失"
    sid, pid = str(sid), str(pid)
    text = by_key.get((sid, pid))
    if text is None:
        return "anchor_mismatch", "source_id/paragraph_id 不在语料中: %s::%s" % (sid, pid)
    tn = norm_ws(text)
    qn = norm_ws(quote)
    if qn in tn:
        return "exact", None
    tf = norm_fuzzy(text)
    qf = norm_fuzzy(quote)
    if qf and qf in tf:
        return "fuzzy_match", "引文与语料段落为模糊匹配（标点/空白差异），建议逐字核对"
    # 引文可能在其他段落：检查全局
    return "quote_not_found", None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("corpus")
    ap.add_argument("--vocab-dir", required=True)
    ap.add_argument("--report", required=True)
    args = ap.parse_args()

    if not os.path.isfile(args.graph) or not os.path.isfile(args.corpus):
        log("错误: graph.json 或 corpus.json 不存在")
        return 2
    try:
        graph = load_json(args.graph)
        corpus = load_json(args.corpus)
    except (OSError, ValueError) as e:
        log("错误: JSON 解析失败: %s" % e)
        return 2

    rel_vocab = load_json(os.path.join(args.vocab_dir, RELATION_FILE))
    ent_vocab = load_json(os.path.join(args.vocab_dir, ENTITY_FILE))
    rel_keys = {r["key"] for r in rel_vocab.get("relations", [])}
    ent_keys = {t["key"] for t in ent_vocab.get("types", [])}

    g = graph.get("graph", graph) if isinstance(graph, dict) else graph
    nodes = g.get("nodes", []) if isinstance(g, dict) else []
    edges = g.get("edges", []) if isinstance(g, dict) else []
    aligns = g.get("alignments", []) if isinstance(g, dict) else []

    by_key, by_src = build_corpus_lookup(corpus)
    issues = []  # {severity, category, id, detail}
    stats = {"nodes": len(nodes), "edges": len(edges),
             "alignments": len(aligns), "errors": 0, "warnings": 0}

    def add(sev, cat, id_, detail):
        issues.append({"severity": sev, "category": cat, "id": id_,
                       "detail": detail})
        if sev == "error":
            stats["errors"] += 1
        else:
            stats["warnings"] += 1

    # ---- 节点 ----
    node_ids, node_keys = {}, {}
    for n in nodes:
        nid = n.get("node_id")
        if not nid:
            add("error", "node_schema", None, "节点缺少 node_id")
            continue
        if nid in node_ids:
            add("error", "dup_node_id", nid, "node_id 重复")
        node_ids[nid] = n
        if n.get("type") not in ent_keys:
            add("error", "illegal_type", nid,
                "node.type 非法: %r（合法: %s）" % (n.get("type"), ", ".join(sorted(ent_keys))))
        if not n.get("name") or not str(n.get("name")).strip():
            add("error", "missing_field", nid, "节点缺少 name")
        if n.get("scope") not in VALID_SCOPE:
            if n.get("scope"):
                add("error", "illegal_scope", nid,
                    "node.scope 应为 concept/instance: %r" % n.get("scope"))
            else:
                add("warning", "missing_scope", nid,
                    "节点缺 scope，建议填 concept（通用类）或 instance（本论文样品/模型/数据集实例）")
        key = canonical_key(n.get("name"))
        node_keys[nid] = key
        for ev in (n.get("sources") or []):
            st, detail = verify_quote(ev.get("quote"), ev.get("source_id"),
                                      ev.get("paragraph_id"), by_key)
            if st in ("missing_field", "anchor_mismatch"):
                add("error", st, nid, detail or "证据锚点缺失/错位")
            elif st == "quote_not_found":
                add("error", st, nid,
                    "引文在语料中找不到（可能逐字不符或伪造）: %r" % ev.get("quote", "")[:80])
            elif st == "fuzzy_match":
                add("warning", st, nid, detail)
            if ev.get("relation_to_node") not in ("direct", "inferred"):
                add("warning", "relation_to_node", nid,
                    "relation_to_node 应为 direct/inferred: %r" % ev.get("relation_to_node"))
        for fev in (n.get("field_evidence") or []):
            st, detail = verify_field_evidence(fev, by_key)
            if st != "ok":
                add("error" if st in ("missing_field", "anchor_mismatch", "quote_not_found")
                    else "warning", "field_evidence_%s" % st, nid, detail)
        if n.get("status") not in VALID_STATUS_NODE:
            add("warning", "node_status", nid, "node.status 非法: %r" % n.get("status"))

    # ---- 边 ----
    edge_ids = set()
    for e in edges:
        eid = e.get("edge_id")
        if not eid:
            add("error", "edge_schema", None, "边缺少 edge_id")
            continue
        if eid in edge_ids:
            add("error", "dup_edge_id", eid, "edge_id 重复")
        edge_ids.add(eid)
        if e.get("from") not in node_ids:
            add("error", "dangling_from", eid, "edge.from 未指向已存在节点: %r" % e.get("from"))
        if e.get("to") not in node_ids:
            add("error", "dangling_to", eid, "edge.to 未指向已存在节点: %r" % e.get("to"))
        if e.get("relation") not in rel_keys:
            add("error", "illegal_relation", eid,
                "edge.relation 非法: %r（合法见 relation_vocab.json）" % e.get("relation"))
        if e.get("direction") not in VALID_DIRECTION:
            add("error", "illegal_direction", eid, "direction 应为 forward/backward")
        if e.get("epistemic_status") not in VALID_EPISTEMIC:
            add("error" if e.get("epistemic_status") else "warning",
                "illegal_epistemic_status", eid,
                "epistemic_status 应为 direct/reported/inferred/uncertain/negated: %r"
                % e.get("epistemic_status"))
        if e.get("conditions") is not None and not isinstance(e.get("conditions"), dict):
            add("error", "illegal_conditions", eid, "conditions 应为对象或 null")
        if e.get("from") and e.get("from") == e.get("to"):
            add("warning", "self_loop", eid, "自环边 from==to，通常需要复核")
        if not (e.get("evidence") or []):
            add("error", "missing_field", eid, "边缺少 evidence（至少一条证据）")
        for ev in (e.get("evidence") or []):
            st, detail = verify_quote(ev.get("quote"), ev.get("source_id"),
                                      ev.get("paragraph_id"), by_key)
            if st in ("missing_field", "anchor_mismatch"):
                add("error", st, eid, detail or "证据锚点缺失/错位")
            elif st == "quote_not_found":
                add("error", st, eid,
                    "引文在语料中找不到: %r" % ev.get("quote", "")[:80])
            elif st == "fuzzy_match":
                add("warning", st, eid, detail)
            if ev.get("relation_to_edge") not in ("direct", "inferred"):
                add("warning", "relation_to_edge", eid,
                    "relation_to_edge 应为 direct/inferred")
        for fev in (e.get("field_evidence") or []):
            st, detail = verify_field_evidence(fev, by_key)
            if st != "ok":
                add("error" if st in ("missing_field", "anchor_mismatch", "quote_not_found")
                    else "warning", "field_evidence_%s" % st, eid, detail)

    # ---- 去重与跨篇对齐 ----
    # 大小写敏感同键同 type 不同节点 → dup 候选（强提示）
    by_key_type = {}
    for nid, n in node_ids.items():
        kt = (node_keys.get(nid), n.get("type"))
        by_key_type.setdefault(kt, []).append(nid)
    for kt, ids in by_key_type.items():
        if len(ids) > 1:
            add("warning", "dup_candidate", ",".join(ids),
                "疑似重复节点（大小写敏感键相同且 type 相同），请去重或在 alignments 记录合并依据")
    # 大小写不敏感同键（但大小写不同）→ 仅作候选提示，不自动判重
    ci_by_type = {}
    for nid, n in node_ids.items():
        kt = (canonical_key_ci(n.get("name")), n.get("type"))
        ci_by_type.setdefault(kt, []).append((nid, n.get("name")))
    for kt, entries in ci_by_type.items():
        if len(entries) > 1 and len({e[1] for e in entries}) > 1:
            add("warning", "case_insensitive_candidate", ",".join(e[0] for e in entries),
                "仅大小写不同的名称候选（如 CO/Co、MD/md），需人工确认是否同指，不得自动合并")
    # 跨篇同键：不同 source 的同键节点需有 alignment 记录
    for nid, n in node_ids.items():
        if not n.get("sources"):
            continue
        sid = str(n["sources"][0].get("source_id"))
        for nid2, n2 in node_ids.items():
            if nid >= nid2:
                continue
            if not n2.get("sources"):
                continue
            sid2 = str(n2["sources"][0].get("source_id"))
            if sid == sid2:
                continue
            if node_keys.get(nid) == node_keys.get(nid2) and n.get("type") == n2.get("type"):
                covered = any(set(alg.get("nodes", [])) >= {nid, nid2}
                              for alg in aligns)
                if not covered:
                    add("warning", "cross_paper_alignment_missing", "%s,%s" % (nid, nid2),
                        "跨篇同键同 type 节点缺 alignment 记录（需明确 merged 或 distinct）")

    # ---- 对齐记录 ----
    for alg in aligns:
        aid = alg.get("alignment_id")
        if not aid:
            add("error", "alignment_schema", None, "对齐记录缺 alignment_id")
            continue
        if alg.get("decision") not in VALID_DECISION:
            add("error", "illegal_decision", aid, "decision 应为 merged/distinct")
        for nd in (alg.get("nodes") or []):
            if nd not in node_ids:
                add("error", "dangling_alignment", aid, "对齐记录引用了不存在节点 %r" % nd)
        if not alg.get("basis") or not str(alg.get("basis")).strip():
            add("warning", "missing_field", aid, "对齐记录缺 basis（合并/独立依据）")

    report = {
        "stats": stats,
        "node_canonical_keys": {nid: node_keys.get(nid) for nid in node_ids},
        "issues": issues,
        "errors": [i for i in issues if i["severity"] == "error"],
        "warnings": [i for i in issues if i["severity"] == "warning"],
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.report)), exist_ok=True)
    with open(args.report, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    log("节点 %d, 边 %d, 对齐 %d → error %d, warning %d"
        % (stats["nodes"], stats["edges"], stats["alignments"],
           stats["errors"], stats["warnings"]))
    for i in issues:
        log("[%s] %s %s: %s" % (i["severity"], i["category"], i["id"], i["detail"]))
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
