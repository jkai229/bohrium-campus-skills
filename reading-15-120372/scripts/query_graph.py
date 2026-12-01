#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""query_graph.py — 对图谱执行确定性查询，输出结果子图与支撑证据。

用法:
  python3 query_graph.py <graph.json> <queries.json> <outdir>

queries.json 是模型写的查询规格（至少 3 条），每条:
  {
    "query_id": "Q1",
    "type": "node | neighbors | type | relation | path | alias",
    "intent": "自然语言查询意图",
    "params": {...},          # 由 type 决定
    "answer": "模型给出的自然语言答案",
    "evidence": [{"source_id","paragraph_id","quote"}]
  }

脚本对每条做确定性计算:
  - 按 type+params 从图里取出结果子图（nodes/edges 及它们的证据）。
  - 校验 answer/evidence 里引用的 node_id/edge_id 是否真实存在（matched/unmatched）。
  - 输出 outdir/query_results.json（含每条的执行结果、支撑证据与校验状态）。

query type 与 params:
  node      {node}             节点详情 + 出入边 + 证据
  neighbors {node}             一跳邻居子图
  type      {type}             该实体类型的所有节点 + 出入边
  relation  {relation}         该关系的所有边 + 端点节点
  path      {from, to}         最短路径（无向 BFS）
  alias     {name}             按 name/alias/规范化键匹配节点 + 对齐记录

仅依赖 Python 标准库。
"""
import argparse
import json
import os
import re
import sys
import unicodedata


def log(msg):
    print(msg, file=sys.stderr)


def canonical_key(s):
    """大小写敏感身份键：NFC 归一 + 连字符统一 + 折叠空白。"""
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043]", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def canonical_key_ci(s):
    """大小写不敏感回退：仅在无精确匹配时用于候选检索。"""
    return canonical_key(s).lower()


def node_evidence(node):
    evs = []
    for ev in (node.get("sources") or []):
        evs.append({"source_id": ev.get("source_id"),
                    "paragraph_id": ev.get("paragraph_id"),
                    "quote": ev.get("quote")})
    return evs


def edge_evidence(edge):
    evs = []
    for ev in (edge.get("evidence") or []):
        evs.append({"source_id": ev.get("source_id"),
                    "paragraph_id": ev.get("paragraph_id"),
                    "quote": ev.get("quote")})
    return evs


def incident_edges(nid, edges):
    return [e for e in edges if e.get("from") == nid or e.get("to") == nid]


def collect_subgraph(node_ids, edges):
    nset = set(node_ids)
    sel_edges = [e for e in edges
                 if e.get("from") in nset or e.get("to") in nset]
    # 包含边端点
    all_nodes = set(node_ids)
    for e in sel_edges:
        all_nodes.add(e.get("from"))
        all_nodes.add(e.get("to"))
    return all_nodes, sel_edges


def bfs_path(from_id, to_id, edges):
    adj = {}
    for e in edges:
        a, b = e.get("from"), e.get("to")
        adj.setdefault(a, []).append((b, e.get("edge_id")))
        adj.setdefault(b, []).append((a, e.get("edge_id")))
    if from_id not in adj or to_id not in adj:
        return None
    from collections import deque
    q = deque([from_id])
    parent = {from_id: (None, None)}
    while q:
        cur = q.popleft()
        if cur == to_id:
            break
        for nb, eid in adj.get(cur, []):
            if nb not in parent:
                parent[nb] = (cur, eid)
                q.append(nb)
    if to_id not in parent:
        return None
    path_edges, cur = [], to_id
    while parent[cur][0] is not None:
        prev, eid = parent[cur]
        path_edges.append(eid)
        cur = prev
    path_edges.reverse()
    return path_edges


def execute(query, graph, by_id, edges):
    qtype = query.get("type")
    params = query.get("params") or {}
    nodes = graph.get("nodes", [])
    aligns = graph.get("alignments", [])

    def emit(node_ids, sel_edges):
        all_nodes, es = collect_subgraph(node_ids, sel_edges)
        node_objs = [n for n in nodes if n.get("node_id") in all_nodes]
        edge_objs = [e for e in edges if e.get("edge_id") in
                     {x.get("edge_id") for x in es}]
        evidence = []
        for n in node_objs:
            evidence.extend(node_evidence(n))
        for e in edge_objs:
            evidence.extend(edge_evidence(e))
        return {"nodes": node_objs, "edges": edge_objs, "evidence": evidence}

    if qtype == "node":
        nid = params.get("node")
        if nid not in by_id:
            return None
        return emit([nid], incident_edges(nid, edges))
    if qtype == "neighbors":
        nid = params.get("node")
        if nid not in by_id:
            return None
        nbs = [e.get("to") if e.get("from") == nid else e.get("from")
               for e in incident_edges(nid, edges)]
        return emit([nid] + nbs, incident_edges(nid, edges))
    if qtype == "type":
        ids = [n.get("node_id") for n in nodes if n.get("type") == params.get("type")]
        return emit(ids, edges)
    if qtype == "relation":
        sel = [e for e in edges if e.get("relation") == params.get("relation")]
        ids = [e.get("from") for e in sel] + [e.get("to") for e in sel]
        return emit(ids, sel)
    if qtype == "path":
        pe = bfs_path(params.get("from"), params.get("to"), edges)
        if pe is None:
            return None
        sel = [e for e in edges if e.get("edge_id") in set(pe)]
        ids = [e.get("from") for e in sel] + [e.get("to") for e in sel]
        return emit(ids, sel)
    if qtype == "alias":
        name = params.get("name")
        qk = canonical_key(name)
        # 先大小写敏感精确匹配；无精确匹配时回退大小写不敏感并标注
        ids = [n.get("node_id") for n in nodes
               if qk and (qk == canonical_key(n.get("name"))
                          or qk in {canonical_key(a) for a in (n.get("aliases") or [])})]
        match_mode = "exact"
        if not ids:
            qk_ci = canonical_key_ci(name)
            ids = [n.get("node_id") for n in nodes
                   if qk_ci and (qk_ci == canonical_key_ci(n.get("name"))
                                 or qk_ci in {canonical_key_ci(a) for a in (n.get("aliases") or [])})]
            match_mode = "case_insensitive_fallback"
        result = emit(ids, edges)
        result["match_mode"] = match_mode
        result["alignments"] = [a for a in aligns
                                if set(a.get("nodes") or []) & set(ids)]
        return result
    return None


def check_answer_refs(query, by_id, edge_ids):
    """校验 answer 文本中引用的 node_id/edge_id 是否真实存在。"""
    text = " ".join([query.get("answer") or "",
                     json.dumps(query.get("evidence") or [], ensure_ascii=False)])
    refs = re.findall(r"\b(N\d{3,})\b", text) + re.findall(r"\b(R\d{3,})\b", text)
    matched, unmatched = [], []
    for r in dict.fromkeys(refs):
        if r in by_id or r in edge_ids:
            matched.append(r)
        else:
            unmatched.append(r)
    return matched, unmatched


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("queries")
    ap.add_argument("outdir")
    args = ap.parse_args()

    data = json.load(open(args.graph, encoding="utf-8"))
    g = data.get("graph", data) if isinstance(data, dict) else data
    nodes = g.get("nodes", []) if isinstance(g, dict) else []
    edges = g.get("edges", []) if isinstance(g, dict) else []
    by_id = {n.get("node_id"): n for n in nodes}
    edge_ids = {e.get("edge_id") for e in edges}

    raw_queries = json.load(open(args.queries, encoding="utf-8"))
    queries = []
    if isinstance(raw_queries, list):
        queries = raw_queries
    elif isinstance(raw_queries, dict):
        queries = raw_queries.get("queries", raw_queries.get("items", []))
        if not queries and isinstance(raw_queries.get("graph"), dict):
            queries = raw_queries["graph"].get("queries", [])
    if not isinstance(queries, list):
        queries = []

    results = []
    for q in queries:
        qid = q.get("query_id", "Q?")
        executed = execute(q, g, by_id, edges)
        matched, unmatched = check_answer_refs(q, by_id, edge_ids)
        if executed is None:
            status = "no_result"
        elif unmatched:
            status = "answer_refs_unverified"
        else:
            status = "ok"
        results.append({
            "query_id": qid,
            "type": q.get("type"),
            "intent": q.get("intent"),
            "status": status,
            "answer": q.get("answer"),
            "result": executed,
            "answer_refs": {"matched": matched, "unmatched": unmatched},
            "evidence": q.get("evidence") or [],
        })

    os.makedirs(args.outdir, exist_ok=True)
    with open(os.path.join(args.outdir, "query_results.json"), "w",
              encoding="utf-8") as f:
        json.dump({"queries": results}, f, ensure_ascii=False, indent=2)
    for r in results:
        log("查询 %s (%s): %s" % (r["query_id"], r["type"], r["status"]))
    n_ok = sum(1 for r in results if r["status"] == "ok")
    log("共 %d 条查询, %d 条通过执行校验" % (len(results), n_ok))
    return 0


if __name__ == "__main__":
    sys.exit(main())
