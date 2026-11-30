#!/usr/bin/env python3
"""Conservative, evidence-checked incremental updates; no automatic entity merging.

Existing IDs and assertions survive. Only an explicit, source-anchored decision
can map a new node ID to an existing node. A failed update writes a change report
and leaves any existing output graph untouched. Python 3.9+ standard library.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import sys

from kg import audit_graph, doi_value, read_json, write_json

VERSION = "1.1.0"
PROTECTED_NODE_FIELDS = {
    "type", "scope", "value", "reported_value", "unit", "units", "conditions",
    "method", "normalization", "reference_electrode", "dataset_version", "version",
    "sample_id", "experiment_id", "metric", "uncertainty_value",
}
NODE_APPEND_FIELDS = {"id", "label", "aliases", "source_ids", "evidence", "identity_evidence"}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def distinct(existing, additions):
    """Append only genuinely new JSON values, retaining original record order."""
    result = copy.deepcopy(existing)
    seen = {canonical(x) for x in result}
    for item in additions:
        key = canonical(item)
        if key not in seen:
            seen.add(key)
            result.append(copy.deepcopy(item))
    return result


class UpdateConflict(ValueError):
    def __init__(self, code, item, detail):
        super().__init__(detail)
        self.record = {"code": code, "item": item, "detail": detail}


def reject(code, item, detail):
    raise UpdateConflict(code, item, detail)


def exact_evidence(corpus, evidence, item):
    """Decision identity evidence is checked independently of graph edge evidence."""
    if not isinstance(evidence, list) or not evidence:
        reject("missing_decision_evidence", item, "An identity decision needs exact source paragraph evidence.")
    sources = {s["source_id"] for s in corpus["sources"]}
    paragraphs = {}
    for p in corpus["paragraphs"]:
        paragraphs.setdefault((p["source_id"], p["paragraph_id"]), []).append(p["text"])
    for number, ev in enumerate(evidence):
        name = item + ".evidence[" + str(number) + "]"
        if not isinstance(ev, dict):
            reject("decision_evidence_shape", name, "Evidence must be an object.")
        sid, pid, quote = ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote")
        if not all(isinstance(x, str) and x for x in (sid, pid, quote)):
            reject("decision_evidence_fields", name, "source_id, paragraph_id and quote must be nonempty strings.")
        if sid not in sources or not any(quote in text for text in paragraphs.get((sid, pid), [])):
            reject("decision_quote_not_found", name, "Decision quote is not an exact substring at its cited source/paragraph.")


def edge_signature(edge):
    """A separate paper's assertion is not deduplicated into another paper's edge."""
    core = {k: v for k, v in edge.items() if k not in {"id", "evidence"}}
    core["__evidence_sources"] = sorted({ev["source_id"] for ev in edge["evidence"]})
    return canonical(core)


def source_versions(graph, corpus, name, report):
    """Do not replace an old source's identity/bytes with a newer declaration."""
    records = graph.get("sources", [])
    if not isinstance(records, list):
        reject("graph_sources_shape", name + ".sources", "Optional graph sources must be a list.")
    known = {s["source_id"]: s for s in corpus["sources"]}
    for index, source in enumerate(records):
        item = name + ".sources[" + str(index) + "]"
        if not isinstance(source, dict) or source.get("source_id") not in known:
            reject("unknown_graph_source", item, "Source metadata must identify a source in the combined corpus.")
        expected = known[source["source_id"]]
        supplied_doi, expected_doi = doi_value(source.get("doi")), doi_value(expected.get("doi"))
        if supplied_doi and (not expected_doi or supplied_doi.casefold() != expected_doi.casefold()):
            reject("source_doi_mismatch", item, "Graph source DOI disagrees with the combined corpus; do not reuse the source ID for another paper.")
        supplied_hash = source.get("sha256")
        expected_hashes = {r.get("sha256") for r in [expected] + expected.get("representations", [])
                           if isinstance(r, dict) and isinstance(r.get("sha256"), str)}
        if supplied_hash and supplied_hash not in expected_hashes:
            reject("source_hash_mismatch", item,
                   "This source version's SHA256 is absent from the combined corpus. Retain the original source/version declaration rather than replacing its bytes.")
        report["source_version_checks"].append({"graph": name, "source_id": source["source_id"],
                                                "sha256": supplied_hash,
                                                "status": "matched_corpus_declaration" if supplied_hash else "hash_not_supplied"})


def merge_node(old, incoming, explicit, identity_evidence, corpus, report):
    item = incoming["id"] + " -> " + old["id"]
    if old["type"] != incoming["type"] or old["scope"] != incoming["scope"]:
        reject("incompatible_entity_kind", item, "Entity type and concept/instance scope must agree.")
    if not explicit and old["label"] != incoming["label"]:
        reject("node_id_collision", item, "Same node ID has a different label. Keep distinct objects under distinct IDs.")
    sources = set(old["source_ids"]) | set(incoming["source_ids"])
    for key in sorted(PROTECTED_NODE_FIELDS):
        if key in old and key in incoming and canonical(old[key]) != canonical(incoming[key]):
            reject("scientific_attribute_conflict", item + "." + key,
                   "Existing and incoming scientific attributes differ; preserve separate observations instead of overwriting.")
        if len(sources) > 1 and (key in old) != (key in incoming):
            reject("unscoped_scientific_attribute", item + "." + key,
                   "A scientific attribute is reported for only one source; do not assign it globally across the merged papers.")
    if old["scope"] == "instance" and len(sources) > 1:
        identity = identity_evidence or old.get("identity_evidence")
        if not identity:
            reject("instance_identity_required", item,
                   "Cross-paper instance merging requires explicit identity_evidence and scientific review.")
        exact_evidence(corpus, identity, item + ".identity_evidence")
        old["identity_evidence"] = distinct(old.get("identity_evidence", []), identity)
        report["review_required"] = distinct(report["review_required"], [
            {"item": old["id"], "reason": "Exact identity quotes are anchored; the Agent must still verify that they establish the same actual instance."}])
    previous_evidence = len(old["evidence"])
    old["evidence"] = distinct(old["evidence"], incoming["evidence"])
    report["evidence_added"]["nodes"] += len(old["evidence"]) - previous_evidence
    old["source_ids"] = distinct(old["source_ids"], incoming["source_ids"])
    aliases = list(incoming["aliases"])
    if explicit and incoming["label"] != old["label"]:
        aliases.append(incoming["label"])
    old["aliases"] = distinct(old["aliases"], aliases)
    if incoming.get("identity_evidence"):
        exact_evidence(corpus, incoming["identity_evidence"], item + ".identity_evidence")
        old["identity_evidence"] = distinct(old.get("identity_evidence", []), incoming["identity_evidence"])
    # Preserve old attributes. A different textual description can be retained
    # as a source-scoped variant, never as a replacement of the old description.
    for key, value in incoming.items():
        if key in NODE_APPEND_FIELDS:
            continue
        if key == "attribute_variants":
            if not isinstance(value, list):
                reject("attribute_variants_shape", item, "attribute_variants must be a list.")
            old[key] = distinct(old.get(key, []), value)
            continue
        if key not in old:
            old[key] = copy.deepcopy(value)
        elif canonical(old[key]) != canonical(value):
            if key in PROTECTED_NODE_FIELDS:
                reject("scientific_attribute_conflict", item + "." + key, "Scientific attribute differs.")
            variant = {"field": key, "value": value, "source_ids": incoming["source_ids"],
                       "evidence": incoming["evidence"]}
            old["attribute_variants"] = distinct(old.get("attribute_variants", []), [variant])


def update(base, delta, corpus, decisions=None):
    report = {"schema_version": "1.0", "status": "failed", "mechanical_checks_only": True,
              "added": {"nodes": [], "edges": []}, "merged": [],
              "reused": {"nodes": [], "edges": []}, "conflicts": [],
              "evidence_added": {"nodes": 0, "edges": 0},
              "id_mapping": {"nodes": {}, "edges": {}}, "review_required": [],
              "source_version_checks": [],
              "limits": ["No automatic name/similarity merging or unit conversion.",
                         "Quote anchoring and compatibility checks do not prove scientific identity or entailment.",
                         "Source hashes are compared with combined corpus declarations; verify actual source bytes when constructing that corpus.",
                         "Different papers, conditions, and epistemic states retain separate assertions."]}
    try:
        for name, graph in (("base", base), ("delta", delta)):
            audit = audit_graph(corpus, graph)
            report[name + "_audit"] = audit
            if not audit["valid"]:
                reject("invalid_input_graph", name, "Input graph failed source/structure checks; see its audit.")
            source_versions(graph, corpus, name, report)
        if decisions is None:
            decisions = []
        if isinstance(decisions, dict):
            decisions = decisions.get("decisions")
        if not isinstance(decisions, list):
            reject("decisions_shape", "decisions", "Expected a list, or {decisions:[...]}.")
        result = copy.deepcopy(base)
        old_nodes = {n["id"]: n for n in result["nodes"]}
        new_nodes = {n["id"]: n for n in delta["nodes"]}
        state = copy.deepcopy(result.get("update_state", {"node_id_aliases": {}, "edge_id_aliases": {}}))
        if not isinstance(state, dict) or not all(isinstance(state.get(k, {}), dict) for k in ("node_id_aliases", "edge_id_aliases")):
            reject("update_state_shape", "update_state", "Stored aliases must be dictionaries.")
        state.setdefault("node_id_aliases", {})
        state.setdefault("edge_id_aliases", {})
        accepted = {}
        for number, decision in enumerate(decisions):
            name = "decisions[" + str(number) + "]"
            if not isinstance(decision, dict) or decision.get("decision") not in {"merge", "keep_separate", "unresolved"}:
                reject("decision_shape", name, "Use merge, keep_separate or unresolved.")
            if not (decision.get("rationale") or decision.get("basis") or decision.get("reason")):
                reject("decision_rationale", name, "Record the source-grounded identity rationale.")
            if decision.get("evidence"):
                exact_evidence(corpus, decision["evidence"], name)
            elif decision["decision"] != "unresolved":
                reject("missing_decision_evidence", name, "Merge/keep_separate decisions need source evidence.")
            if decision["decision"] != "merge":
                continue
            candidate, target = decision.get("candidate_id"), decision.get("canonical_id")
            if candidate not in new_nodes or target not in old_nodes:
                reject("unknown_merge_endpoint", name, "candidate_id must identify a delta node and canonical_id an existing base node.")
            if candidate in old_nodes and candidate != target:
                reject("existing_id_removal_forbidden", name, "An existing base node cannot be removed by remapping its ID.")
            if candidate in accepted and accepted[candidate]["canonical_id"] != target:
                reject("conflicting_merge_decisions", name, "A delta ID cannot map to multiple old IDs.")
            if state["node_id_aliases"].get(candidate, target) != target:
                reject("historical_id_mapping_conflict", name, "An accepted prior ID mapping cannot be silently changed.")
            accepted[candidate] = decision
        for nid, node in new_nodes.items():
            decision = accepted.get(nid)
            historical_target = state["node_id_aliases"].get(nid)
            target = decision["canonical_id"] if decision else historical_target or nid
            if historical_target and target not in old_nodes:
                reject("dangling_historical_mapping", nid, "Stored canonical node no longer exists.")
            if historical_target and decision is None:
                backing = [record for record in base.get("alignment_log", [])
                           if isinstance(record, dict) and record.get("decision") == "merge"
                           and record.get("candidate_id") == nid and record.get("canonical_id") == target]
                if not backing:
                    reject("unproven_historical_mapping", nid,
                           "Stored ID mapping has no corresponding accepted source-bound merge record.")
                exact_evidence(corpus, backing[0].get("evidence"), nid + ".historical_decision")
            report["id_mapping"]["nodes"][nid] = target
            if target in old_nodes:
                merge_node(old_nodes[target], node, bool(decision or historical_target),
                           decision.get("identity_evidence") if decision else None, corpus, report)
                if target != nid:
                    state["node_id_aliases"][nid] = target
                    report["merged"].append({"candidate_id": nid, "canonical_id": target,
                                              "decision": "newly_accepted" if decision and not historical_target else "reused_mapping"})
                else:
                    report["reused"]["nodes"].append(nid)
            else:
                old_nodes[nid] = copy.deepcopy(node)
                result["nodes"].append(old_nodes[nid])
                report["added"]["nodes"].append(nid)
                report["evidence_added"]["nodes"] += len(node["evidence"])
        node_map = report["id_mapping"]["nodes"]
        old_edges = {e["id"]: e for e in result["edges"]}
        signatures = {edge_signature(e): e["id"] for e in result["edges"]}
        for incoming in delta["edges"]:
            edge = copy.deepcopy(incoming)
            eid = edge["id"]
            edge["source"], edge["target"] = node_map[edge["source"]], node_map[edge["target"]]
            signature = edge_signature(edge)
            historical_target = state["edge_id_aliases"].get(eid)
            if eid in old_edges:
                target = eid
                if edge_signature(old_edges[eid]) != signature:
                    reject("edge_id_collision", eid, "An existing edge ID identifies another source/condition/status/assertion. Keep the new assertion under a new ID.")
            elif historical_target:
                target = historical_target
                if target not in old_edges or edge_signature(old_edges[target]) != signature:
                    reject("historical_edge_mapping_conflict", eid, "Incoming assertion differs from its previously accepted ID mapping.")
            else:
                target = signatures.get(signature)
            if target:
                before = len(old_edges[target]["evidence"])
                old_edges[target]["evidence"] = distinct(old_edges[target]["evidence"], edge["evidence"])
                report["evidence_added"]["edges"] += len(old_edges[target]["evidence"]) - before
                report["reused"]["edges"].append(target)
                report["id_mapping"]["edges"][eid] = target
                if target != eid:
                    state["edge_id_aliases"][eid] = target
            else:
                old_edges[eid] = edge
                result["edges"].append(edge)
                signatures[signature] = eid
                report["added"]["edges"].append(eid)
                report["id_mapping"]["edges"][eid] = eid
                report["evidence_added"]["edges"] += len(edge["evidence"])
        if "update_state" in result or state["node_id_aliases"] or state["edge_id_aliases"]:
            result["update_state"] = state
        # A decision is retained even after a mapped candidate is absent from the
        # final node set; candidate_id is explicitly a historical delta ID.
        result["alignment_log"] = distinct(result.get("alignment_log", []), delta.get("alignment_log", []) + decisions)
        result["uncertainty"] = distinct(result.get("uncertainty", []), delta.get("uncertainty", []))
        if "sources" in delta:
            result["sources"] = distinct(result.get("sources", []), delta["sources"])
        for key, value in delta.items():
            if key in {"nodes", "edges", "alignment_log", "uncertainty", "sources", "update_state"}:
                continue
            if key not in result:
                result[key] = copy.deepcopy(value)
            elif canonical(result[key]) != canonical(value):
                result["input_metadata_variants"] = distinct(result.get("input_metadata_variants", []), [{"field": key, "value": value}])
        audit = audit_graph(corpus, result)
        report["output_audit"] = audit
        if not audit["valid"]:
            reject("invalid_updated_graph", "output", "Updated graph failed validation; no graph is committed.")
        report["changed"] = canonical(result) != canonical(base)
        report["status"] = "updated" if report["changed"] else "unchanged"
        report["result_graph_sha256"] = hashlib.sha256(canonical(result).encode("utf-8")).hexdigest()
        return result, report
    except UpdateConflict as exc:
        report["conflicts"].append(exc.record)
        report["changed"] = False
        return None, report
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        report["conflicts"].append({"code": "malformed_update_input", "item": "input", "detail": str(exc)})
        report["changed"] = False
        return None, report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("base", "delta", "corpus", "output", "changes"):
        parser.add_argument("--" + flag, required=True)
    parser.add_argument("--decisions", help="JSON list or {decisions:[...]}; no automatic name merging.")
    parser.add_argument("--version", action="version", version=VERSION)
    args = parser.parse_args(argv)
    paths = [Path(getattr(args, name)).resolve() for name in ("base", "delta", "corpus")]
    input_paths = paths + ([Path(args.decisions).resolve()] if args.decisions else [])
    if Path(args.output).resolve() in input_paths or Path(args.changes).resolve() in input_paths or Path(args.output).resolve() == Path(args.changes).resolve():
        parser.error("Output and changes paths must differ from one another and all input paths.")
    try:
        base, delta, corpus = [read_json(x) for x in paths]
        decisions = read_json(args.decisions) if args.decisions else None
        result, report = update(base, delta, corpus, decisions)
    except (OSError, ValueError) as exc:
        result = None
        report = {"status": "failed", "changed": False, "mechanical_checks_only": True,
                  "conflicts": [{"code": "unreadable_input", "item": "input", "detail": str(exc)}]}
    report["graph_written"] = result is not None
    write_json(args.changes, report)
    if result is not None:
        # A failed update never overwrites an existing graph artifact.
        destination = Path(args.output)
        temporary = destination.with_name(destination.name + ".new")
        write_json(temporary, result)
        temporary.replace(destination)
    print(json.dumps({"status": report["status"], "graph_written": report["graph_written"],
                      "conflicts": len(report.get("conflicts", [])), "changed": report["changed"]}))
    return 0 if result is not None else 2


if __name__ == "__main__":
    sys.exit(main())
