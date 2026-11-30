"""Apply current input-bound review to factual CLI validation and queries.

An accepted review is an explicit Agent assessment, not independent scientific
truth. Structural-only workflows never acquire a factual approval implicitly.
"""
import contextlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace


def assess_review(corpus_path, graph_path, ledger_path):
    from review_graph import review
    if not ledger_path:
        return {"valid_ledger": False, "errors": ["A current review ledger is required for factual output."],
                "review_binding": {"verified": False}, "semantic_review": {"status": "not_reviewed", "records": []}}
    with tempfile.TemporaryDirectory(prefix="literature-review-gate-") as folder:
        output = Path(folder) / "review.json"
        args = SimpleNamespace(corpus=corpus_path, graph=graph_path, ledger=ledger_path, output=output)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                review(args)
            return json.loads(output.read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError, TypeError) as exc:
            return {"valid_ledger": False, "errors": [str(exc)], "review_binding": {"verified": False},
                    "semantic_review": {"status": "invalidated", "records": []}}


def factual_gate(corpus_path, graph_path, ledger_path):
    from kg import audit_graph, read_json
    if not corpus_path or not ledger_path:
        return {"ready": False, "accepted_edge_ids": [], "accepted_node_ids": [],
                "status": "unreviewed", "errors": ["Provide --corpus and a current --review-ledger for factual answers."]}
    graph = read_json(graph_path)
    audit = audit_graph(read_json(corpus_path), graph)
    review = assess_review(corpus_path, graph_path, ledger_path)
    current = review.get("valid_ledger") and review.get("review_binding", {}).get("verified")
    edges = {e["id"]: e for e in graph.get("edges", [])}
    accepted = {row["edge_id"] for row in review.get("semantic_review", {}).get("records", [])
                if row.get("decision") == "accepted" and row.get("edge_id") in edges
                and edges[row["edge_id"]].get("epistemic_status") in {"direct", "reported", "negated"}
                } if current and audit["valid"] else set()
    nodes = {n["id"]: n for n in graph.get("nodes", [])}
    # Accepting an accurately represented hypothesis or negation does not make
    # its endpoint measurement a positive factual result in a node-only query.
    accepted_nodes = {edges[eid][k] for eid in accepted
                      if edges[eid].get("epistemic_status") in {"direct", "reported"}
                      for k in ("source", "target")
                      if nodes[edges[eid][k]].get("epistemic_status") in {None, "direct", "reported"}}
    errors = list(audit.get("errors", [])) + list(review.get("errors", []))
    return {"ready": bool(current and audit["valid"]), "accepted_edge_ids": sorted(accepted),
            "accepted_node_ids": sorted(accepted_nodes), "status": "current_review" if current and audit["valid"] else "invalidated",
            "errors": errors, "audit": audit, "review": review,
            "scope": "Bound numeric/source checks plus a current Agent review; not independently measured entailment or extraction recall."}
