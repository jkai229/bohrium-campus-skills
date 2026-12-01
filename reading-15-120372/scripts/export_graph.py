#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_graph.py — 把图谱导出为规范化 JSON、可读 SVG 与摘要 Markdown。

用法:
  python3 export_graph.py <graph.json> <outdir> [--query-results <queries.json>]

输入: 模型产出的 graph.json（nodes/edges/alignments/conflicts/queries）。
输出（写到 outdir/）:
  graph.json      规范化图谱（补 canonical_key 字段）
  graph.svg       可读 SVG 图（节点按 type 着色，边标 relation；可在浏览器打开）
  graph_summary.md  人类可读摘要（节点表、边表、对齐、冲突、查询）

布局: 节点等距排在圆周上；边为带箭头直线，标签为 relation；同源同色系。
仅依赖 Python 标准库。
"""
import argparse
import json
import math
import os
import re
import sys
import unicodedata

TYPE_COLORS = {
    "researcher": "#4e79a7", "material": "#f28e2b", "method": "#59a14f",
    "task": "#e15759", "metric": "#76b7b2", "conclusion": "#b07aa1",
}
DEFAULT_COLOR = "#9c755f"


def log(msg):
    print(msg, file=sys.stderr)


def canonical_key(s):
    """大小写敏感身份键：NFC 归一 + 连字符统一 + 折叠空白。"""
    s = unicodedata.normalize("NFC", s or "")
    s = re.sub(r"[\u2010\u2011\u2012\u2013\u2014\u2015\u2212\u2043]", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def shorten(s, n=22):
    s = (s or "").replace("\n", " ")
    return s if len(s) <= n else s[:n - 1] + "…"


def xml_escape(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def layout(nodes):
    n = len(nodes)
    if n == 0:
        return {}
    cx, cy, radius = 480, 360, 260
    pos = {}
    for i, node in enumerate(nodes):
        ang = 2 * math.pi * i / n - math.pi / 2
        pos[node["node_id"]] = (cx + radius * math.cos(ang),
                                cy + radius * math.sin(ang))
    return pos


def build_svg(graph):
    nodes = graph.get("nodes", [])
    edges = graph.get("edges", [])
    pos = layout(nodes)
    by_id = {n["node_id"]: n for n in nodes}
    W, H = 960, 720
    lines = []
    lines.append('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" '
                 'viewBox="0 0 %d %d">' % (W, H, W, H))
    lines.append('<rect width="100%" height="100%" fill="white"/>')
    lines.append('<text x="20" y="28" font-family="sans-serif" font-size="16" '
                 'font-weight="bold" fill="#333">Literature knowledge graph '
                 '(%d nodes, %d edges)</text>' % (len(nodes), len(edges)))
    # 图例
    legend_x, legend_y = 20, 44
    for i, (t, c) in enumerate(TYPE_COLORS.items()):
        lx = legend_x + i * 120
        lines.append('<rect x="%d" y="%d" width="12" height="12" fill="%s"/>'
                     % (lx, legend_y, c))
        lines.append('<text x="%d" y="%d" font-family="sans-serif" '
                     'font-size="12" fill="#333">%s</text>' % (lx + 16, legend_y + 11, t))
    # 边
    for e in edges:
        f, t = pos.get(e.get("from")), pos.get(e.get("to"))
        if not f or not t:
            continue
        color = "#e15759" if e.get("relation") == "contradicts" else "#888"
        lines.append('<line x1="%d" y1="%d" x2="%d" y2="%d" stroke="%s" '
                     'stroke-width="1.6" marker-end="url(#arrow)"/>'
                     % (f[0], f[1], t[0], t[1], color))
        mx, my = (f[0] + t[0]) / 2, (f[1] + t[1]) / 2
        lines.append('<text x="%d" y="%d" font-family="sans-serif" font-size="10" '
                     'fill="#555" text-anchor="middle">%s</text>'
                     % (mx, my - 4, xml_escape(shorten(e.get("relation", ""), 16))))
    lines.append('<defs><marker id="arrow" markerWidth="8" markerHeight="8" '
                 'refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" '
                 'fill="#888"/></marker></defs>')
    # 节点
    for nid, (x, y) in pos.items():
        node = by_id.get(nid, {})
        color = TYPE_COLORS.get(node.get("type"), DEFAULT_COLOR)
        lines.append('<circle cx="%d" cy="%d" r="16" fill="%s" stroke="#333" '
                     'stroke-width="1"/>' % (x, y, color))
        lines.append('<text x="%d" y="%d" font-family="sans-serif" font-size="11" '
                     'fill="white" text-anchor="middle" dominant-baseline="central">%s</text>'
                     % (x, y, xml_escape(shorten(node.get("name", nid), 8))))
        lines.append('<text x="%d" y="%d" font-family="sans-serif" font-size="10" '
                     'fill="#333" text-anchor="middle">%s</text>'
                     % (x, y + 30, xml_escape(shorten(node.get("name", nid), 20))))
    lines.append('</svg>')
    return "\n".join(lines)


def build_summary(graph, sources):
    g = graph.get("graph", graph) if isinstance(graph, dict) else graph
    nodes = g.get("nodes", [])
    edges = g.get("edges", [])
    aligns = g.get("alignments", [])
    conflicts = g.get("conflicts", [])
    queries = g.get("queries", [])
    out = []
    out.append("# 文献知识图谱摘要\n")
    out.append("## 来源\n")
    for s in sources:
        out.append("- %s: %s（%s）" % (s.get("source_id"),
            s.get("title") or "（标题未提供）", s.get("doi") or s.get("identifier") or "无标识"))
    out.append("\n## 节点（%d）\n" % len(nodes))
    out.append("| ID | 类型 | 名称 | 别名 | 状态 |")
    out.append("|---|---|---|---|---|")
    for n in nodes:
        out.append("| %s | %s | %s | %s | %s |" % (
            n.get("node_id"), n.get("type"), shorten(n.get("name"), 40),
            ", ".join(n.get("aliases") or []) or "-", n.get("status")))
    out.append("\n## 边（%d）\n" % len(edges))
    out.append("| ID | from | 关系 | to | 方向 | 状态 |")
    out.append("|---|---|---|---|---|---|")
    for e in edges:
        out.append("| %s | %s | %s | %s | %s | %s |" % (
            e.get("edge_id"), e.get("from"), e.get("relation"), e.get("to"),
            e.get("direction"), e.get("status")))
    if aligns:
        out.append("\n## 跨篇对齐（%d）\n" % len(aligns))
        for a in aligns:
            out.append("- **%s**: %s → %s（%s）" % (a.get("alignment_id"),
                ", ".join(a.get("nodes") or []), a.get("decision"), a.get("basis")))
    if conflicts:
        out.append("\n## 冲突（%d）\n" % len(conflicts))
        for c in conflicts:
            out.append("- **%s**: %s（%s）" % (c.get("conflict_id"),
                c.get("description"), c.get("resolution")))
    if queries:
        out.append("\n## 查询（%d）\n" % len(queries))
        for q in queries:
            out.append("- **%s**: %s" % (q.get("query_id"),
                q.get("intent") or q.get("question") or ""))
    out.append("\n")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("graph")
    ap.add_argument("outdir")
    ap.add_argument("--query-results")
    args = ap.parse_args()

    data = json.load(open(args.graph, encoding="utf-8"))
    g = data.get("graph", data) if isinstance(data, dict) else data
    nodes = g.get("nodes", []) if isinstance(g, dict) else []
    for n in nodes:
        n["canonical_key"] = canonical_key(n.get("name"))
    sources = data.get("sources", []) if isinstance(data, dict) else []

    os.makedirs(args.outdir, exist_ok=True)
    with open(os.path.join(args.outdir, "graph.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.outdir, "graph.svg"), "w", encoding="utf-8") as f:
        f.write(build_svg(g))
    with open(os.path.join(args.outdir, "graph_summary.md"), "w",
              encoding="utf-8") as f:
        f.write(build_summary(g, sources))
    log("已写: graph.json / graph.svg / graph_summary.md → %s" % args.outdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
