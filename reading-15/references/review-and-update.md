# Reading coverage, semantic review, and incremental changes

These helpers use Python 3.9+ standard library and the graph/corpus interface in `graph-contract.md`. They make actual work auditable; they do not provide automatic scientific entailment judgments or hidden-case answers.

## Reading and review ledger

`review_graph.py plan --corpus corpus.json --output reading-plan.json [--max-chars 14000]` groups whole paragraphs by source, preserving original order, text and IDs. A paragraph larger than the target stays whole and is marked `exceeds_target`; it is not silently cut. Chunk IDs depend on source and content. The returned review template starts **unread**, never reviewed.

Complete the draft graph and its source-bound numeric `field_evidence` before final review; see [scientific-bindings.md](scientific-bindings.md). Capture the current inputs:

```bash
python3 scripts/review_graph.py fingerprint --corpus corpus.json --graph graph.json --output inputs-to-review.json
```

Read those actual sources and graph, then write a ledger object with the captured `reviewed_input_hashes`, `paragraph_reviews`, and `edge_reviews`. A schematic entry is:

```json
{
  "reviewed_input_hashes": {"algorithm":"sha256","serialization":"canonical-json-v1","corpus_sha256":"replace with captured corpus hash","graph_sha256":"replace with captured graph hash"},
  "paragraph_reviews": [{"source_id":"paper-a","paragraph_id":"p3","status":"extracted","reason":"Reports the measured rate and its temperature; cited by e1."}],
  "edge_reviews": [{"edge_id":"e1","decision":"accepted","checks":{"entailment":"pass","direction":"pass","negation":"pass","attribution":"pass","conditions":"pass","numeric_scope":"pass"},"reason":"The cited paragraph explicitly reports this measurement under the retained temperature and method."}]
}
```

This is a schema example only. Replace the placeholder hashes, teaching IDs, and explanation with actual input fingerprints and reading decisions; do not copy the example's pass decisions. The fingerprint command computes hashes, not reviews, and never edits or automatically rebinds an old ledger.

`canonical-json-v1` hashes parsed JSON serialized as UTF-8 with sorted object keys, compact separators, and non-ASCII text preserved. Whitespace and object-key ordering changes alone do not alter the binding. Source text, graph fields, array order, or other content changes do. Legacy bindings without a serialization declaration are accepted only if both declared SHA256 values match the current raw file bytes exactly. Optional `edge_fingerprint` on an edge review can use the command's `edge_fingerprints` entry; it includes the edge and complete referenced endpoint-node records. It does not replace the required whole-input binding.

Actual paragraph/edge review entries require a valid current binding. Missing/stale bindings return exit 2 and an `invalidated` report with no effective accepted edge records and zero applicable completed reading coverage. Keep old decisions as historical records. After a change, review the changed content and affected conclusions and create a newly bound ledger; do not fix a failed review by copying in new hashes alone.

Paragraph statuses are `extracted`, `no_relevant_facts`, `uncertain`, `unread`. Every completed reading assessment needs a concrete task-specific reason. `extracted` requires an actual node/edge citation of that paragraph; `no_relevant_facts` cannot contradict graph citations. A relevant but not yet extracted observation should remain `uncertain` with its omission identified. Do not classify every uncited paragraph as irrelevant merely because the current graph omits it.

Edge decisions are `accepted`, `rejected`, `uncertain`; six checks use `pass`, `fail`, `unknown`, `not_applicable`. The first four (entailment, direction, negation, attribution) must pass for an accepted edge; no accepted check may remain `fail` or `unknown`. Conditions/numeric scope may be explicitly inapplicable when the statement has no such content. Independently check the numeric value, its unit/scale, source context, qualifiers, and the population or protocol to which it applies; a passing `field_evidence` check cannot establish that scientific interpretation. Use source-specific explanations. A rejected/uncertain review of a still-positive assertion is flagged for revision. Reviewers must also check whether important task-relevant facts were omitted.

`review_graph.py review --corpus corpus.json --graph graph.json [--ledger review-ledger.json] --output review-report.json` checks these records and reports both graph-cited paragraphs and self-reported reading coverage. Omitting the ledger honestly reports `not_reviewed`; it does not authorize factual validation. Missing ledger entries remain unreviewed with coverage warnings. `reported_review_complete` is an Agent's recorded assessment, **not** independently measured accuracy. A complete reading ledger can coexist with omissions or uncertain edges; preserve them rather than claiming full extraction recall. Neither the ledger checker nor the quantity checker can detect all unsupported relations, reversed directions, causal errors, or omitted findings.

Use the finished current ledger for factual validation and queries:

```bash
python3 scripts/kg.py validate --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --output audit.json
python3 scripts/kg.py query --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --queries queries.json --output query-results.json
```

Default `validate` requires accepted current reviews of all direct/reported/negated assertions, in addition to source/structure/field checks. During drafting, `validate --structural-only` explicitly runs the limited checks and leaves `scientific_ready:false`. A clean draft audit does not approve factual answers. In queries, matching unapproved records are `unverified`; stale/invalid review or failed source/field checks produces errors. Inspect approved answer collections and unresolved/unreviewed records rather than promoting the full diagnostic subgraph to scientific prose.

## Incremental update

```bash
python3 scripts/update_graph.py --base old.json --delta new.json --corpus combined-corpus.json --decisions decisions.json --output updated.json --changes changes.json
```

`decisions.json` is optional when no identity mapping is needed. It is an array, or `{"decisions":[...]}`. An explicit merge has:

```json
[{"decision":"merge","candidate_id":"delta-method-id","canonical_id":"old-method-id","rationale":"Both sources explicitly define the same generic method.","evidence":[{"source_id":"paper-b","paragraph_id":"p4","quote":"Exact defining phrase"}]}]
```

The quotation must actually occur in the combined corpus. It establishes a candidate's provenance, not semantic identity by itself: the reading Agent must justify that identity. Cross-paper **instances** additionally need anchored `identity_evidence` that establishes the same actual dataset/sample/model instance. Do not map different measurements merely because they share a method or label. Existing graph `alignment_log` preserves accepted decisions and their evidence.

Old IDs, values, units, conditions, scientific attributes and prior evidence survive. Different IDs are not automatically merged by label. Incompatible same-ID records or explicit mappings are conflicts, reported with exit code 2; a pre-existing output is left intact. Append new evidence without overwriting old observations. Equivalent same-paper assertions may reuse the original edge ID, but different papers, predicates, conditions and epistemic states remain distinct. Repeated identical updates preserve graph content and report no new changes. The change log records ID mappings, added/reused records, added evidence, preserved attributes and conflicts.

Optional `graph.sources` DOI/hash records must match the combined corpus. A changed source hash must be retained explicitly as a known representation/version; it cannot silently replace old bytes. This check compares declarations in the corpus, **not** source-file bytes on disk. Recompute original hashes separately when the source files are available. An existing historical ID mapping must have its accepted source-bound merge decision, not just a bare mapping table.

Update output is mechanically checked for structure, provenance, and numeric field bindings. It does not acquire scientific approval, prove semantic identity, or resolve scientific disagreements. Carry source-bound `field_evidence` with every quantitative addition or revision. The updated corpus/graph invalidate the old review binding. Rerun source verification and draft checks, actually review the revised content and affected conclusions, retain the historical ledger, and write a newly bound ledger before strict validation and the original factual queries. Preserve unclear cases as separate or unresolved, and identify partial work honestly.
