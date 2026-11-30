#!/usr/bin/env python3
"""Executable SYNTHETIC interface example; never use as scientific evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    out = Path(args.output_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    texts = {
        "synthetic-a": "In this synthetic example, sample A was examined with Example Spectroscopy (ES). Its reported signal was 4 mA at 20 degrees C.",
        "synthetic-b": "In this synthetic example, sample A was examined with Example Spectroscopy (ES). Its reported signal was 7 mA at 30 degrees C. This sample was independently prepared.",
    }
    sources, paragraphs = [], []
    for sid, text in texts.items():
        path = out / (sid + ".txt")
        path.write_text(text, encoding="utf-8")
        sources.append({"source_id": sid, "doi": None, "title": "SYNTHETIC teaching record " + sid,
                        "authors": [], "path": str(path), "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                        "license": "MIT; fabricated example"})
        paragraphs.append({"source_id": sid, "paragraph_id": "local:p1", "text": text,
                           "section": "Synthetic example", "path": str(path)})

    def ev(sid, quote):
        return {"source_id": sid, "paragraph_id": "local:p1", "quote": quote}

    method_evidence = [ev(sid, "Example Spectroscopy (ES)") for sid in texts]
    nodes = [{"id": "method-es", "label": "Example Spectroscopy", "type": "method", "scope": "concept",
              "source_ids": list(texts), "aliases": ["ES"], "evidence": method_evidence}]
    edges = []
    for sid, value, temperature in [("synthetic-a", 4, 20), ("synthetic-b", 7, 30)]:
        sample, measurement = sid + "-sample", sid + "-signal"
        nodes.extend([
            {"id": sample, "label": "sample A (" + sid + ")", "type": "sample", "scope": "instance",
             "source_ids": [sid], "aliases": ["sample A"], "evidence": [ev(sid, "sample A was examined")]},
            {"id": measurement, "label": str(value) + " mA (" + sid + ")", "type": "measurement", "scope": "instance",
             "source_ids": [sid], "aliases": [], "value": value, "unit": "mA",
             "conditions": {"temperature_C": temperature},
             "evidence": [ev(sid, "Its reported signal was %s mA at %s degrees C." % (value, temperature))]},
        ])
        edges.extend([
            {"id": sid + "-uses", "source": sample, "target": "method-es", "relation": "uses",
             "conditions": {"temperature_C": temperature}, "epistemic_status": "direct",
             "evidence": [ev(sid, "sample A was examined with Example Spectroscopy (ES)")]},
            {"id": sid + "-has-signal", "source": sample, "target": measurement, "relation": "has_measurement",
             "conditions": {"temperature_C": temperature}, "epistemic_status": "direct",
             "evidence": [ev(sid, "Its reported signal was %s mA at %s degrees C." % (value, temperature))]},
        ])
        source_ev = ev(sid, "Its reported signal was %s mA at %s degrees C." % (value, temperature))
        temp_binding = {"field":"/conditions/temperature_C", "kind":"number", "literal":str(temperature),
                        "unit_literal":"degrees C", "context":str(temperature)+" degrees C", "evidence":source_ev}
        nodes[-1]["field_evidence"] = [
            {"field":"/value", "kind":"number", "literal":str(value), "context":str(value)+" mA", "evidence":source_ev},
            {"field":"/unit", "kind":"unit", "literal":"mA", "quantity_field":"/value", "context":str(value)+" mA", "evidence":source_ev},
            temp_binding,
        ]
        for item in edges[-2:]:
            item["field_evidence"] = [dict(temp_binding)]
    graph = {"example_only": True, "sources": sources, "nodes": nodes, "edges": edges,
             "alignment_log": [
                 {"decision": "merge", "candidates": ["synthetic-a:ES", "synthetic-b:ES"], "canonical_id": "method-es",
                  "rationale": "Both example texts explicitly define the same generic method and acronym.", "evidence": method_evidence},
                 {"decision": "keep_separate", "candidates": ["synthetic-a-sample", "synthetic-b-sample"],
                  "rationale": "The second example explicitly describes independent preparation.",
                  "evidence": [ev("synthetic-b", "This sample was independently prepared.")]},
             ], "uncertainty": ["Fabricated teaching example; no real scientific claim or benchmark."]}
    queries = [
        {"id": "q1", "question": "Which synthetic samples use the common method?", "type": "relations", "target": "method-es", "relation": "uses"},
        {"id": "q2", "question": "What is linked to the first sample?", "type": "neighbors", "source": "synthetic-a-sample"},
        {"id": "q3", "question": "Can the two separate samples be connected through the shared method (ignoring edge direction)?", "type": "path", "source": "synthetic-a-sample", "target": "synthetic-b-sample", "directed": False},
    ]
    save(out / "corpus.json", {"sources": sources, "paragraphs": paragraphs, "warnings": []})
    save(out / "graph.json", graph)
    save(out / "queries.json", queries)
    helper = str(Path(__file__).with_name("kg.py"))
    commands = [
        ["validate", "--corpus", str(out / "corpus.json"), "--graph", str(out / "graph.json"), "--structural-only", "--output", str(out / "audit.json")],
        ["query", "--graph", str(out / "graph.json"), "--queries", str(out / "queries.json"), "--output", str(out / "query-results.json")],
        ["export", "--graph", str(out / "graph.json"), "--output-dir", str(out / "export")],
    ]
    python = [sys.executable] + (["-S"] if sys.flags.no_site else [])
    for cmd in commands:
        subprocess.run(python + [helper] + cmd, check=True)
    print("SYNTHETIC interface example completed: " + str(out))


if __name__ == "__main__":
    main()
