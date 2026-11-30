# Bound quantities and current scientific review (v1.2)

An exact quote proves provenance. It does not by itself prove a number/unit, relation direction, or the scientific identity of an object. Version 1.2 separates quantity support, current review, and extraction coverage.

## Quantities are fields, not free-form annotations

Every numeric `value`, `reported_value`, and numeric node/edge condition needs `field_evidence`. A non-null quantity `unit` also needs a binding to the **same context** as its value. Example schema, using a fabricated teaching source:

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

The source, quote, context and literal must actually exist. Use JSON pointers into that node/edge. Duplicate occurrences require explicit zero-based `occurrence`, `context_occurrence`, or `quote_occurrence`; do not select a convenient number elsewhere in a paragraph. Unit bindings identify `quantity_field`, normally `/value`, and cannot borrow a unit across another quantity or clause. Conditions with physical names such as `temperature_C`, `potential_V`, or `concentration_M` require their source `unit_literal` in the same clause. Descriptive conditions still require semantic review.

Comma-separated numbers, complete scientific notation, and supported Unicode signs/exponents are parsed with Decimal. Source inequalities, ranges and approximation must retain explicit operators; do not drop qualifiers or report part of a larger number. Version/figure/sample IDs are not measured quantities. Use the actual reported precision; do not invent uncertainty or digits.

Keep unsupported units/interpretations unverified rather than forcing a match. Counts and ordinal scores without a physical unit may use `unit:null` and explicit `quantity_kind` (`count`, `ordinal_score`, `dimensionless`, `ratio`, `fraction`, `probability`); the classification still requires scientific review. A label such as “Jaguar convergence criterion score” belongs in a scale/description field, not a fabricated physical unit.

Conversions are optional and only use fixed supported unit pairs. A numeric binding may include `conversion:{"from_unit":"°C","to_unit":"K","original_value":20,"original_unit":"°C"}` with exact source `literal:"20"`, source `unit_literal:"°C"`, and graph value 293.15. No caller-defined formula or factor is executed. Preserve the original value/unit. Unsupported conversions/ranges remain partial, not silently approximated. Consult the module's supported unit/operator tables if needed.

## Review is bound to the exact inputs

Before an **actual** review, capture current fingerprints:

```bash
python3 <skill>/scripts/review_graph.py fingerprint --corpus corpus.json --graph graph.json --output inputs-to-review.json
```

Read the corpus and graph. Only after reviewing those contents, put the captured `reviewed_input_hashes` into the ledger alongside actual paragraph/edge decisions. The canonical form is:

```json
{"algorithm":"sha256","serialization":"canonical-json-v1","corpus_sha256":"actual hash","graph_sha256":"actual hash"}
```

The fingerprint command does not review content and must never be used to refresh an old ledger automatically. Any graph/scientific field or source change invalidates the old review. Re-review the changed content and affected conclusions, then record the new input binding. Whitespace/key ordering changes alone do not invalidate canonical JSON bindings. Legacy raw-byte bindings are accepted only when both current file-byte hashes match exactly.

Missing/stale binding yields exit 2, `invalidated`, no effective accepted edge records, and zero applicable reading coverage. Optional per-edge fingerprints also bind endpoint node content. Old judgments remain historical records and cannot authorize a revised graph.

## Draft checks and factual answers are distinct

```bash
# Unreviewed draft: explicit limited check, no factual approval.
python3 <skill>/scripts/kg.py validate --corpus corpus.json --graph graph.json --structural-only --output draft-audit.json

# Factual validation requires actual current review.
python3 <skill>/scripts/kg.py validate --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --output audit.json

python3 <skill>/scripts/kg.py query --corpus corpus.json --graph graph.json --review-ledger review-ledger.json --queries queries.json --output query-results.json
```

Only statements covered by current accepted review can be factual query answers. Missing approval appears as `unverified`; invalidated inputs/review produce errors. Unknown, inferred, uncertain and negated records retain their distinctions. A passing quantity check plus an accepted Agent review is still not an independently measured entailment score or extraction recall. Do not claim full scientific correctness from `valid:true`; report the validation scope, review status, and remaining omissions.
