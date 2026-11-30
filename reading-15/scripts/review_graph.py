#!/usr/bin/env python3
"""Plan source-bounded reading and audit self-reported coverage/semantic review."""
import argparse
import collections
import hashlib
import json
from pathlib import Path
import sys

CHECKS = ("entailment", "direction", "negation", "attribution", "conditions", "numeric_scope")
HASH_SERIALIZATION = "canonical-json-v1"


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def save(path, value):
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def content_fingerprint(value):
    """Bind parsed JSON content, independent of whitespace and object-key order."""
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def input_fingerprints(corpus, graph):
    return {"algorithm": "sha256", "serialization": HASH_SERIALIZATION,
            "corpus_sha256": content_fingerprint(corpus),
            "graph_sha256": content_fingerprint(graph)}


def edge_fingerprints(graph):
    """Include referenced node records so changed measurements also invalidate review."""
    nodes = {n["id"]: n for n in graph["nodes"]}
    return {e["id"]: content_fingerprint({"edge": e,
                "source_node": nodes.get(e.get("source")),
                "target_node": nodes.get(e.get("target"))}) for e in graph["edges"]}


def fingerprint(args):
    corpus, graph = load(args.corpus), load(args.graph)
    result = {"schema_version": "1.2", "reviewed_input_hashes": input_fingerprints(corpus, graph),
              "edge_fingerprints": edge_fingerprints(graph),
              "purpose": "Capture current inputs before an actual review. This command does not review content, validate scientific claims, or rebind earlier judgments.",
              "limits": "Hashes bind the supplied parsed corpus/graph JSON, not the authenticity of external source files or the truth of review decisions."}
    save(args.output, result)
    print(json.dumps({"serialization": HASH_SERIALIZATION,
                      "edges_fingerprinted": len(result["edge_fingerprints"])}))
    return 0


def verify_binding(ledger, corpus, graph, args, required, errors):
    declared = ledger.get("reviewed_input_hashes")
    actual = input_fingerprints(corpus, graph)
    result = {"required": required, "verified": False,
              "actual_input_hashes": actual,
              "scope": "Exact input-version binding, not semantic correctness or source-file authenticity."}
    if declared is None and not required:
        result["status"] = "not_required_no_completed_reviews"
        return result
    if not isinstance(declared, dict):
        errors.append("review_binding_missing: Actual reviews require reviewed_input_hashes for both corpus and graph.")
        result["status"] = "missing"
        return result
    result["declared_input_hashes"] = declared
    if str(declared.get("algorithm", "sha256")).lower() != "sha256":
        errors.append("review_binding_algorithm: Only sha256 is supported.")
        result["status"] = "unsupported"
        return result
    method = declared.get("serialization")
    if method == HASH_SERIALIZATION:
        expected = actual
        result["mode"] = HASH_SERIALIZATION
    elif method is None:
        # Older ledgers recorded raw-file hashes. Accept only an exact byte match;
        # never reinterpret a mismatching old digest as a new content digest.
        expected = {"corpus_sha256": hashlib.sha256(Path(args.corpus).read_bytes()).hexdigest(),
                    "graph_sha256": hashlib.sha256(Path(args.graph).read_bytes()).hexdigest()}
        result["mode"] = "legacy-raw-bytes"
    else:
        errors.append("review_binding_serialization: Unsupported hash serialization; perform a new review with the current fingerprint interface.")
        result["status"] = "unsupported"
        return result
    for key in ("corpus_sha256", "graph_sha256"):
        value = declared.get(key)
        if not isinstance(value, str) or len(value) != 64 or value.lower() != expected[key]:
            errors.append("review_binding_mismatch: " + key + " does not match current inputs; old judgments must be reviewed again.")
    result["verified"] = not any(e.startswith("review_binding_") for e in errors)
    result["status"] = "verified" if result["verified"] else "stale_or_invalid"
    return result


def plan(args):
    corpus = load(args.corpus)
    chunks, grouped = [], collections.defaultdict(list)
    if args.max_chars < 100:
        raise ValueError("max-chars must be at least 100; paragraphs are never silently cut.")
    for p in corpus["paragraphs"]:
        grouped[p["source_id"]].append(p)
    for sid, paragraphs in grouped.items():
        batch, length = [], 0
        def flush():
            if batch:
                identity = json.dumps([[p["paragraph_id"], p["text"]] for p in batch], ensure_ascii=False)
                chunks.append({"chunk_id": "chunk-" + hashlib.sha256((sid + identity).encode()).hexdigest()[:16],
                               "source_id": sid, "paragraph_ids": [p["paragraph_id"] for p in batch],
                               "characters": sum(len(p["text"]) for p in batch),
                               "exceeds_target": sum(len(p["text"]) for p in batch) > args.max_chars,
                               "paragraphs": list(batch)})
        for paragraph in paragraphs:
            if batch and length + len(paragraph["text"]) > args.max_chars:
                flush()
                batch, length = [], 0
            batch.append(paragraph)
            length += len(paragraph["text"])
        flush()
    save(args.output, {"schema_version": "1.1", "sources": corpus["sources"], "chunks": chunks,
                       "paragraph_review_template": [{"source_id": p["source_id"], "paragraph_id": p["paragraph_id"],
                           "status": "unread", "reason": ""} for p in corpus["paragraphs"]],
                       "edge_review_checklist": list(CHECKS),
                       "limits": "Source-local reading plan only. Unread template entries do not assert completed reading or extracted facts."})
    print(json.dumps({"sources": len(grouped), "paragraphs": len(corpus["paragraphs"]), "chunks": len(chunks)}))
    return 0


def review(args):
    corpus, graph = load(args.corpus), load(args.graph)
    ledger = load(args.ledger) if args.ledger else {}
    errors, warnings = [], []
    if not isinstance(ledger, dict):
        raise ValueError("Ledger must be an object with paragraph_reviews and edge_reviews lists.")
    for key in ("paragraph_reviews", "edge_reviews"):
        if not isinstance(ledger.get(key, []), list):
            errors.append(key + " must be a list.")
    declared_paragraphs = ledger.get("paragraph_reviews", [])
    declared_edges = ledger.get("edge_reviews", [])
    required = (bool(declared_edges) or any(not isinstance(r, dict) or r.get("status") != "unread"
                for r in declared_paragraphs)) if not errors else True
    binding = verify_binding(ledger, corpus, graph, args, required, errors)
    invalidated = bool(errors) or (required and not binding["verified"])
    if invalidated:
        # Do not carry stale accepted/check-pass records into the effective report.
        ledger_rows = {"paragraph_reviews": [], "edge_reviews": []}
        warnings.append("Prior review decisions were not applied because their input binding is missing, invalid, or stale; perform a new review.")
    else:
        ledger_rows = ledger
    paragraphs = {(p["source_id"], p["paragraph_id"]): p for p in corpus["paragraphs"]}
    nodes, edges = {n["id"]: n for n in graph["nodes"]}, {e["id"]: e for e in graph["edges"]}
    anchored = set()
    for item in list(nodes.values()) + list(edges.values()):
        anchored.update((e["source_id"], e["paragraph_id"]) for e in item.get("evidence", []))
    reviewed = {}
    for row in ledger_rows.get("paragraph_reviews", []):
        if not isinstance(row, dict):
            errors.append("Paragraph review must be an object.")
            continue
        key = (row.get("source_id"), row.get("paragraph_id"))
        if key not in paragraphs or key in reviewed:
            errors.append("Unknown or duplicate paragraph review: " + repr(key))
            continue
        status = row.get("status")
        if status not in {"extracted", "no_relevant_facts", "uncertain", "unread"}:
            errors.append("Invalid paragraph review status: " + repr(key))
            continue
        if status != "unread" and not str(row.get("reason", "")).strip():
            errors.append("Reading assessments require a concrete reason: " + repr(key))
        if status == "extracted" and key not in anchored:
            errors.append("Marked extracted but no graph record cites paragraph: " + repr(key))
        if status == "no_relevant_facts" and key in anchored:
            errors.append("Marked no relevant facts but graph uses paragraph: " + repr(key))
        reviewed[key] = row
    edge_reviews = {}
    current_edge_fingerprints = edge_fingerprints(graph)
    for row in ledger_rows.get("edge_reviews", []):
        if not isinstance(row, dict):
            errors.append("Edge review must be an object.")
            continue
        eid = row.get("edge_id")
        if not isinstance(eid, str) or eid not in edges or eid in edge_reviews:
            errors.append("Unknown or duplicate reviewed edge: " + repr(eid))
            continue
        if "edge_fingerprint" in row and row["edge_fingerprint"] != current_edge_fingerprints[eid]:
            errors.append("review_edge_fingerprint_mismatch: " + eid + " no longer matches its reviewed edge and endpoint nodes.")
            continue
        checks = row.get("checks", {})
        if not isinstance(checks, dict) or set(checks) != set(CHECKS) or not all(v in {"pass", "fail", "unknown", "not_applicable"} for v in checks.values()):
            errors.append("Review must explicitly cover all six semantic checks: " + eid)
            continue
        if not row.get("reason"):
            errors.append("Edge review needs a source-specific explanation: " + eid)
        decision = row.get("decision")
        if decision not in {"accepted", "rejected", "uncertain"}:
            errors.append("Invalid edge review decision: " + eid)
        if decision == "accepted" and (any(v in {"fail", "unknown"} for v in checks.values()) or any(checks[k] != "pass" for k in CHECKS[:4])):
            errors.append("Accepted review has unresolved or inapplicable core checks: " + eid)
        if decision in {"rejected", "uncertain"} and edges[eid].get("epistemic_status") in {"direct", "reported"}:
            warnings.append("Review flags a still-positive graph assertion; revise or qualify before answering: " + eid)
        edge_reviews[eid] = row
    completed = [key for key, row in reviewed.items() if row["status"] != "unread"]
    unreviewed = [dict(source_id=sid, paragraph_id=pid) for sid, pid in paragraphs if (sid, pid) not in completed]
    missing_edges = sorted(set(edges) - set(edge_reviews))
    semantic = ("not_reviewed" if not edge_reviews else "partial" if missing_edges else
                "reviewed_with_flags" if any(r.get("decision") != "accepted" for r in edge_reviews.values()) else "reported_review_complete")
    if invalidated:
        semantic = "invalidated"
    if unreviewed:
        warnings.append("Reading coverage is incomplete: " + str(len(unreviewed)) + " source paragraphs have no applicable completed review.")
    if missing_edges:
        warnings.append("Semantic review is incomplete: " + str(len(missing_edges)) + " edges have no applicable review.")
    report = {"schema_version": "1.2", "valid_ledger": not errors, "errors": errors, "warnings": warnings,
              "review_binding": binding,
              "invalidated_review_counts": {"paragraphs": len(declared_paragraphs) if isinstance(declared_paragraphs, list) and invalidated else 0,
                                            "edges": len(declared_edges) if isinstance(declared_edges, list) and invalidated else 0},
              "paragraph_coverage": {"total": len(paragraphs), "reported_reviewed": len(completed),
                    "reported_reviewed_fraction": len(completed) / len(paragraphs) if paragraphs else 0,
                    "paragraphs_with_node_or_edge_evidence": len(anchored & set(paragraphs)),
                    "status_counts": dict(collections.Counter(row["status"] for row in reviewed.values())),
                    "unreviewed": unreviewed},
              "semantic_review": {"status": semantic, "edges_total": len(edges), "edges_reported_reviewed": len(edge_reviews),
                    "unreviewed_edge_ids": missing_edges, "records": list(edge_reviews.values())},
              "assessment": "Agent self-reported reading and semantic review, with mechanical consistency checks; not independently measured extraction precision or recall.",
              "limits": "An anchored quotation does not prove entailment. Reviewed-paragraph fraction is reading coverage, not scientific fact recall or an official benchmark."}
    save(args.output, report)
    print(json.dumps({"valid_ledger": not errors, "paragraphs_reviewed": len(completed), "paragraphs_total": len(paragraphs), "semantic_review": semantic, "errors": len(errors)}))
    return 0 if not errors else 2


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("plan", help="Create source-local chunks, preserving every paragraph and original locator.")
    cmd.add_argument("--corpus", required=True)
    cmd.add_argument("--output", required=True)
    cmd.add_argument("--max-chars", type=int, default=14000)
    cmd.set_defaults(function=plan)
    cmd = sub.add_parser("fingerprint", help="Capture canonical input/edge fingerprints before actual review; never auto-rebind existing judgments.")
    for key in ("corpus", "graph", "output"):
        cmd.add_argument("--" + key, required=True)
    cmd.set_defaults(function=fingerprint)
    cmd = sub.add_parser("review", help="Audit actual Agent reading/review records; never assume missing entries are reviewed.")
    for key in ("corpus", "graph", "output"):
        cmd.add_argument("--" + key, required=True)
    cmd.add_argument("--ledger")
    cmd.set_defaults(function=review)
    args = p.parse_args()
    try:
        return args.function(args)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("review_graph.py: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
