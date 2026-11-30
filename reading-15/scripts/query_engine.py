"""Evidence-preserving query execution with explicit identity and condition handling."""
import collections
import json
from pathlib import Path


def subset(actual, expected):
    """Typed, nested condition equality; no inferred unit conversion or ranges."""
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and subset(actual[k], v) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(subset(a, e) for a, e in zip(actual, expected))
    if isinstance(actual, bool) or isinstance(expected, bool):
        return type(actual) is type(expected) and actual == expected
    return actual == expected


def execute_queries(args):
    graph = json.loads(Path(args.graph).read_text(encoding="utf-8"))
    specs = json.loads(Path(args.queries).read_text(encoding="utf-8"))
    specs = specs.get("queries", []) if isinstance(specs, dict) else specs
    if not isinstance(specs, list) or not isinstance(graph, dict):
        raise ValueError("Expected a graph object and query list or {queries:[...]}.")
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    edges, answers, seen_ids = graph.get("edges", []), [], set()
    allowed = {"id", "question", "type", "filters", "source", "target", "from", "to", "node", "direction",
               "max_hops", "directed", "relation", "source_id", "epistemic_status", "include_uncertain",
               "conditions", "case_insensitive", "max_paths", "max_expansions"}

    def resolve(selector, loose, ambiguities):
        if selector is None:
            return set()
        if isinstance(selector, str):
            if selector in nodes:
                return {selector}
            found = {nid for nid, n in nodes.items() if selector == n.get("label") or selector in n.get("aliases", [])}
            if not found and loose:
                found = {nid for nid, n in nodes.items() if selector.casefold() == n.get("label", "").casefold()
                         or selector.casefold() in [v.casefold() for v in n.get("aliases", [])]}
        elif isinstance(selector, dict):
            unknown = set(selector) - {"id", "label", "alias", "type", "scope", "source_id"}
            if unknown or not selector:
                raise ValueError("Invalid entity selector fields: " + ", ".join(sorted(unknown)))
            found = set()
            for nid, n in nodes.items():
                ok = True
                for key, value in selector.items():
                    if key == "source_id":
                        ok = ok and value in n.get("source_ids", [])
                    elif key == "alias":
                        ok = ok and value in n.get("aliases", [])
                    else:
                        ok = ok and n.get(key) == value
                if ok:
                    found.add(nid)
        else:
            raise ValueError("Entity selector must be an exact ID/label/alias or an object with disambiguating fields.")
        if len(found) > 1:
            ambiguities.append({"selector": selector, "candidates": [
                {k: nodes[nid].get(k) for k in ("id", "label", "type", "scope", "source_ids")} for nid in sorted(found)]})
            return set()
        return found

    for number, spec in enumerate(specs):
        selected_nodes, selected_edges, paths, ambiguities = set(), [], [], []
        error, truncated, expanded = None, False, 0
        qid = str(spec.get("id", "q" + str(number + 1))) if isinstance(spec, dict) else "q" + str(number + 1)
        qtype = spec.get("type", "relations") if isinstance(spec, dict) else None
        try:
            if not isinstance(spec, dict):
                raise ValueError("Query must be an object.")
            if not qid or qid in seen_ids:
                raise ValueError("Query IDs must be nonempty and unique.")
            seen_ids.add(qid)
            unknown = set(spec) - allowed
            if unknown:
                raise ValueError("Unsupported query fields: " + ", ".join(sorted(unknown)))
            specific = {
                "nodes": {"filters", "conditions", "case_insensitive"},
                "relations": {"source", "target", "from", "to"},
                "edges": {"source", "target", "from", "to"},
                "neighbors": {"source", "node", "direction"},
                "path": {"source", "target", "max_hops", "directed", "max_paths", "max_expansions"},
            }
            common = {"id", "question", "type", "relation", "source_id", "epistemic_status", "include_uncertain", "conditions", "case_insensitive"}
            misplaced = set(spec) - common - specific.get(qtype, set())
            if misplaced:
                raise ValueError("Fields do not apply to this query type: " + ", ".join(sorted(misplaced)))
            for key in ("case_insensitive", "include_uncertain", "directed"):
                if key in spec and not isinstance(spec[key], bool):
                    raise ValueError(key + " must be a boolean.")
            if not isinstance(spec.get("conditions", {}), dict):
                raise ValueError("conditions must be a nested object of explicit reported values.")
            loose = spec.get("case_insensitive", False)
            candidates = [e for e in edges
                if (spec.get("include_uncertain", False) or e.get("epistemic_status") not in {"inferred", "uncertain"})
                and (not spec.get("relation") or e.get("relation") == spec["relation"])
                and (not spec.get("epistemic_status") or e.get("epistemic_status") == spec["epistemic_status"])
                and (not spec.get("source_id") or any(v.get("source_id") == spec["source_id"] for v in e.get("evidence", [])))
                and subset(e.get("conditions", {}), spec.get("conditions", {}))]
            select = lambda value: resolve(value, loose, ambiguities)
            if qtype == "nodes":
                filters = spec.get("filters", {})
                if not isinstance(filters, dict):
                    raise ValueError("filters must be an object.")
                known_fields = {k for n in nodes.values() for k in n} | {"source_id", "alias"}
                if set(filters) - known_fields:
                    raise ValueError("Unsupported node filters: " + ", ".join(sorted(set(filters) - known_fields)))
                for nid, node in nodes.items():
                    matched = subset(node.get("conditions", {}), spec.get("conditions", {}))
                    for key, value in filters.items():
                        if key == "source_id":
                            matched = matched and value in node.get("source_ids", [])
                        elif key == "alias":
                            matched = matched and value in node.get("aliases", [])
                        elif key == "label":
                            # A node-list text search is explicit; it does not merge records.
                            matched = matched and str(value).casefold() in node.get("label", "").casefold()
                        else:
                            matched = matched and key in node and subset(node[key], value)
                    if matched:
                        selected_nodes.add(nid)
            elif qtype in {"relations", "edges"}:
                src, dst = spec.get("source", spec.get("from")), spec.get("target", spec.get("to"))
                src_ids, dst_ids = select(src), select(dst)
                if not ambiguities:
                    selected_edges = [e for e in candidates if (src is None or e["source"] in src_ids) and (dst is None or e["target"] in dst_ids)]
            elif qtype == "neighbors":
                seed = select(spec.get("node", spec.get("source")))
                direction = spec.get("direction", "both")
                if direction not in {"in", "out", "both"}:
                    raise ValueError("direction must be in, out or both.")
                if not ambiguities:
                    selected_nodes.update(seed)
                    selected_edges = [e for e in candidates if (direction in {"out", "both"} and e["source"] in seed)
                                      or (direction in {"in", "both"} and e["target"] in seed)]
            elif qtype == "path":
                starts, targets = select(spec.get("source")), select(spec.get("target"))
                bounds = [("max_hops", 4, 8), ("max_paths", 20, 100), ("max_expansions", 5000, 100000)]
                limits = {}
                for key, default, maximum in bounds:
                    value = spec.get(key, default)
                    if type(value) is not int or not 1 <= value <= maximum:
                        raise ValueError(key + " must be an integer from 1 to " + str(maximum))
                    limits[key] = value
                adjacency = collections.defaultdict(list)
                for edge in candidates:
                    if edge.get("epistemic_status") != "negated":
                        adjacency[edge["source"]].append((edge["target"], edge))
                        if not spec.get("directed", True):
                            adjacency[edge["target"]].append((edge["source"], edge))
                queue = collections.deque((s, [s], []) for s in sorted(starts)) if not ambiguities else collections.deque()
                enqueued = len(queue)
                while queue and len(paths) < limits["max_paths"]:
                    current, node_path, edge_path = queue.popleft()
                    expanded += 1
                    if current in targets and edge_path:
                        paths.append({"nodes": node_path, "edges": [e["id"] for e in edge_path]})
                        selected_nodes.update(node_path)
                        selected_edges.extend(edge_path)
                        continue
                    if len(edge_path) >= limits["max_hops"]:
                        continue
                    for neighbor, edge in adjacency[current]:
                        if neighbor not in node_path:
                            if enqueued >= limits["max_expansions"]:
                                truncated = True
                                continue
                            queue.append((neighbor, node_path + [neighbor], edge_path + [edge]))
                            enqueued += 1
                truncated = truncated or bool(queue)
            else:
                raise ValueError("Unsupported query type: " + str(qtype))
        except (ValueError, TypeError, KeyError) as exc:
            error = str(exc)
            selected_nodes, selected_edges, paths = set(), [], []
        selected_edges = list({e["id"]: e for e in selected_edges}.values())
        selected_nodes.update(e[k] for e in selected_edges for k in ("source", "target") if e.get(k) in nodes)
        result_nodes = [nodes[nid] for nid in sorted(selected_nodes)]
        positive = [e for e in selected_edges if e.get("epistemic_status") in {"direct", "reported"}]
        negative = [e for e in selected_edges if e.get("epistemic_status") == "negated"]
        uncertain = [e for e in selected_edges if e.get("epistemic_status") in {"inferred", "uncertain"}]
        lookup = {e["id"]: e for e in selected_edges}
        supported_paths = [p for p in paths if all(lookup[e]["epistemic_status"] in {"direct", "reported"} for e in p["edges"])]
        signature = lambda e: (e["source"], e["target"], e["relation"], json.dumps(e.get("conditions", {}), sort_keys=True))
        conflict_keys = {signature(e) for e in positive} & {signature(e) for e in negative}
        found = bool(result_nodes if qtype == "nodes" else supported_paths if qtype == "path" else positive)
        status = ("error" if error else "ambiguous" if ambiguities else "conflicted" if conflict_keys else
                  "answered" if found else "negated" if negative else "unknown")
        reason = (error or "Entity selector has multiple meanings; choose a canonical ID or scoped selector." if status in {"error", "ambiguous"} else
                  "Both positive and negated assertions match the same objects, predicate and conditions." if conflict_keys else
                  "Supported graph records found; preserve attribution and conditions." if found else
                  "Only explicitly negated assertions matched." if negative else
                  "No supported result within this query's graph, filters and search budget; absence does not establish falsity.")
        gate = getattr(args, "scientific_gate", None)
        unreviewed_edges, unreviewed_nodes = [], []
        if gate is not None:
            accepted_edges = set(gate.get("accepted_edge_ids", [])) if gate.get("ready") else set()
            accepted_nodes = set(gate.get("accepted_node_ids", [])) if gate.get("ready") else set()
            unreviewed_edges = [e for e in positive + negative if e["id"] not in accepted_edges]
            unreviewed_nodes = [n for n in result_nodes if n["id"] not in accepted_nodes] if qtype == "nodes" else []
            if unreviewed_edges or unreviewed_nodes:
                positive = [e for e in positive if e["id"] in accepted_edges]
                negative = [e for e in negative if e["id"] in accepted_edges]
                supported_paths = [p for p in supported_paths if all(eid in accepted_edges for eid in p["edges"])]
                if status not in {"error", "ambiguous"}:
                    status = "unverified"
                    reason = "Matching records lack current bound scientific approval; inspect unreviewed records, do not use them as factual answers."
            if gate.get("status") == "invalidated" and status not in {"error", "ambiguous"}:
                status = "error"
                reason = "Scientific input/review validation failed; no factual approval is available."
        evidence = {json.dumps(ev, sort_keys=True, ensure_ascii=False): ev for item in result_nodes + selected_edges for ev in item.get("evidence", [])}
        answers.append({"query_id": qid, "query": spec, "status": status, "reason": reason,
                        "ambiguities": ambiguities, "complete": not truncated, "search_expansions": expanded,
                        "subgraph": {"nodes": result_nodes, "edges": selected_edges},
                        "positive_edges": positive, "negated_edges": negative, "unresolved_edges": uncertain,
                        "unreviewed_edges": unreviewed_edges, "unreviewed_nodes": unreviewed_nodes,
                        "scientific_gate_status": gate.get("status") if gate is not None else "low_level_graph_query_only",
                        "paths": paths, "supported_paths": supported_paths, "evidence": list(evidence.values()),
                        "interpretation": "Preserve relation direction, conditions and epistemic status. Paths express connectivity, not new causal conclusions. complete=false denotes bounded/truncated enumeration."})
    gate = getattr(args, "scientific_gate", None)
    result = {"schema_version": "1.2", "queries_executed": len(answers), "minimum_three_queries_met": len(answers) >= 3,
              "answers": answers, "uncertainty": graph.get("uncertainty", []),
              "scientific_validation": {k:gate.get(k) for k in ("ready", "status", "errors", "scope")} if gate else {"status":"low_level_graph_query_only"},
              "limits": "Query correctness is separate from evidence anchoring, semantic entailment, and extraction completeness."}
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"queries_executed": len(answers), "statuses": dict(collections.Counter(a["status"] for a in answers))}))
    return 2 if any(a["status"] == "error" for a in answers) else 0
