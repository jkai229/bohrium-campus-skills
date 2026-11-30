# Helper contract (v1.2)

The Agent performs semantic extraction; `scripts/kg.py` performs deterministic bookkeeping. Runtime dependency: Python 3.9+ standard library. JSON is UTF-8. Commands report malformed input without replacing it with a fabricated success. Read `--help` and subcommand help for exact supported filters.

## Source corpus

```json
{
  "sources": [{"source_id":"paper-a","doi":"supplied-doi","title":"actual title","authors":[],"path":"source.json","sha256":"actual-file-sha256"}],
  "paragraphs": [{"source_id":"paper-a","paragraph_id":"publisher-p3","text":"Exact paragraph text.","section":"Results","path":"source.json"}],
  "warnings": []
}
```

The indexer supports supplied JSON, JATS/XML, Markdown, and plain text. Do not assume it knows arbitrary organizer schemas: inspect its warnings and compare its grouping and paragraph IDs with the manifest. For another schema, write this small corpus interface from the actual files; do not change scientific text to make a quotation pass. Keep the actual source files and hashes for independent checking. If the source has several text representations, use a consistent one for quotes and preserve the representation/path. Original publisher XML has precedence for symbol ambiguity.

One normalized DOI means one independent paper, even when formats declare different source IDs. The index retains `alternate_source_ids`, `file_paths`, and `representations` (including original ID, metadata and hash), plus paragraph `original_source_ids` and a `source_id_aliases` mapping. Conflicting titles or paragraph text remain visible with warnings. Different DOIs sharing a supplied ID remain separate and require disambiguation. Do not treat mirrored source IDs as independent-paper coverage.

## Evidence and graph

Every substantive node/edge has an `evidence` array of `{source_id, paragraph_id, quote}`. The quotation must occur exactly in the indexed paragraph. A source ID must map to an independent paper, not just a format. Additional `section`, `table`, `figure`, or explicit local locators can improve provenance; do not invent PDF pages.

```json
{
  "nodes": [{"id":"n-method-a","label":"Example method","type":"method","scope":"concept","source_ids":["paper-a"],"aliases":[],"evidence":[{"source_id":"paper-a","paragraph_id":"publisher-p3","quote":"Exact paragraph text."}]}],
  "edges": [],
  "alignment_log": [],
  "uncertainty": []
}
```

An edge has `id`, `source` (node ID), `target` (node ID), `relation`, `conditions` (object), `epistemic_status` (`direct`, `reported`, `inferred`, `uncertain`, or `negated`), and `evidence`. A measurement node may add `value`, `unit`, `conditions`, and `method`. Missing conditions are null/unknown, not borrowed values. Use source-local measurement IDs. JSON numbers lose printed precision; also keep `reported_value` as the actual source text when relevant, with its own field binding. An annotation about normalization does not authorize an unsupported conversion.

Every numeric `value`, `reported_value`, and numeric condition on a node or edge requires `field_evidence`. A non-null quantity `unit` requires a unit binding to the same source evidence and context as the quantity binding. Each entry identifies a JSON pointer such as `/value` or `/conditions/temperature_C`, its `kind` (`number` or `unit`), exact `literal`, short source `context`, and one `{source_id, paragraph_id, quote}` evidence object. For example, given the actual source sentence “Sample A weighs 4 g at 20 °C.”:

```json
{
  "value": 4,
  "unit": "g",
  "conditions": {"temperature_C":20},
  "field_evidence": [
    {"field":"/value","kind":"number","literal":"4","context":"4 g","evidence":{"source_id":"teaching-a","paragraph_id":"p1","quote":"Sample A weighs 4 g at 20 °C."}},
    {"field":"/unit","kind":"unit","literal":"g","quantity_field":"/value","context":"4 g","evidence":{"source_id":"teaching-a","paragraph_id":"p1","quote":"Sample A weighs 4 g at 20 °C."}},
    {"field":"/conditions/temperature_C","kind":"number","literal":"20","unit_literal":"°C","context":"20 °C","evidence":{"source_id":"teaching-a","paragraph_id":"p1","quote":"Sample A weighs 4 g at 20 °C."}}
  ]
}
```

This is fabricated teaching text, not a case fact. Bindings must resolve to the actual original text. A unit cannot be borrowed across another quantity or clause. Duplicate occurrences require explicit occurrence selectors. Physical condition names require their source `unit_literal` in the same clause. Retain complete numbers, printed precision, operators for inequalities/ranges/approximation, and original units. Explicit range and plus/minus objects can bind the complete expression instead of independently interpreting its component numbers. For counts or scores without a physical unit, use `unit:null` and an explicit `quantity_kind`; a descriptive scale name is not a physical unit. Version and identifier fields are not measurements. See [scientific-bindings.md](scientific-bindings.md) for supported forms, occurrence selectors, and fixed conversion rules. These checks establish field support, not the scientific meaning of the quantity.

`alignment_log` entries contain `decision` (`merge`, `keep_separate`, `unresolved`), candidate node IDs or source-local names, canonical ID if merged, rationale, and evidence. Evidence records the scientific basis for identity or separation, not merely two matching spellings. Use a separate conflict record to distinguish contradictory assertions, unequal conditions, and genuinely unknown identity.

`merge` requires an existing `canonical_id`; `entity_ids` and `node_ids`, when provided, must identify actual graph nodes. `candidates` may contain historical/source-local names. Merge and separation evidence, plus supplied uncertainty evidence, undergo the same paragraph/quote checks as node/edge evidence. A source-conflict uncertainty record requires supporting evidence. The audit reports `node_edge_evidence` separately from `auxiliary_evidence`; total matching evidence is not an extraction precision metric.

## Queries

`queries.json` is an array of query objects or the wrapper described by `query --help`. Each has a unique `id` and `type` (`nodes`, `relations`, `neighbors`, or `path`). Use a human `question` to state the scientific purpose. Filters, source/target selectors, and relation values must be based on the graph's actual labels/IDs. Never use a function or model-generated code as a selector.

Representative forms (replace teaching IDs and predicates):

```json
[
  {"id":"q1","question":"Which paper uses this method?","type":"relations","target":"n-method-a","relation":"uses"},
  {"id":"q2","question":"What observations are connected to this sample?","type":"neighbors","source":"n-sample-a"},
  {"id":"q3","question":"What evidence links the two studies?","type":"path","source":"n-paper-a","target":"n-paper-b"}
]
```

Execute factual queries with the actual corpus and current input-bound ledger:

```bash
python3 scripts/kg.py query --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --queries queries.json --output query-results.json
```

Check the actual query output and schema with the helper before adapting a query. Returned evidence belongs to the returned edge/node, and remains source-local. Direct/reported edges need current accepted review to substantiate positive factual relations; reported citations retain attribution. Accepted negated edges support only their explicit negation. Node answers also need approval through accepted incident edges. Inferred/uncertain records remain unresolved. Matching records without current approval are `unverified`; stale review or failed source/field validation produces `error`. The result subgraph may still contain unreviewed candidates for inspection: do not treat every returned record or path as an approved fact. Use the status, `positive_edges`, `negated_edges`, `supported_paths`, and unreviewed records to interpret the result.

An `unknown` no-match means the graph/query has not established an answer, not scientific falsity. Preserve conditions, attribution, negation, and unresolved alternatives in prose. Connectivity alone does not establish a new causal relation.

Entity selection uses exact ID, label or alias by default. `case_insensitive:true` permits fallback only when no exact match exists. More than one matching object returns `ambiguous` and candidate IDs with no union answer. Use scoped selectors such as `{"alias":"CE","type":"method","source_id":"paper-b"}` to disambiguate. A `nodes` label filter is an explicit substring search that lists separate records; it never merges them.

For edge/path queries, `conditions:{"temperature_C":20}` matches reported nested keys/values and excludes missing conditions. No implicit unit conversion, numeric range or scientific inference occurs. Unknown or misplaced query keys are errors. Positive and negated assertions with identical endpoints, predicate and conditions return `conflicted`; unequal conditions alone do not establish contradiction. `max_hops` (1–8), `max_paths` (1–100), and `max_expansions` (1–100000; default 5000) bound path enumeration. `complete:false` discloses truncation; a bounded no-match never establishes scientific falsity.

## Validation and exports

The validator checks IDs, endpoints, evidence pointers and quotations, source coverage, mandatory fields and scope, false page claims, and the required numeric/unit field bindings. A quote that matches only after whitespace/NFC normalization produces a warning; use the actual exact substring to clear that warning.

```bash
# Draft check, including fields; no factual approval.
python3 scripts/kg.py validate --corpus corpus.json --graph graph.json --structural-only --output draft-audit.json

# Factual validation requires actual current review.
python3 scripts/kg.py validate --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --output audit.json
```

The default strict command rejects a missing/stale ledger and direct/reported/negated edges without current accepted review. `--structural-only` leaves `scientific_ready:false` even if `valid:true`. Review ledgers use SHA256 `canonical-json-v1` bindings for both current inputs; canonical whitespace/object-key order changes are harmless, but content changes invalidate the old binding. See [review-and-update.md](review-and-update.md) for the actual review workflow.

Neither field support nor recorded Agent acceptance proves relation entailment, entity identity, causality, or completeness. The checks cannot detect every direction error or omission. They also cannot establish that a manifest's declared DOI actually belongs to a file; inspect source metadata and title. Report the applicable review status, coverage, warnings, and remaining unknowns alongside `valid`.

Exported graph.json, nodes.csv, edges.csv, and graph.graphml retain the evidence and extra attributes. The SVG is a diagram of this graph, not a paper-original image. Render and inspect an actual PNG/PDF preview before claiming preview completion. Resource exports should be linked from result.json; return the case-specific scientific answer in the original output_contract fields as well.
