---
name: evidence-literature-graph
description: Build and query a cross-paper literature knowledge graph with exact paragraph evidence, conservative entity alignment, scoped scientific measurements, and auditable exports.
---

# Evidence-bound literature graph

Turn the supplied papers into a useful, executable graph. The Agent reads and interprets the science; the bundled Python 3.9+ standard-library helper indexes, checks, queries, and exports that interpretation. It does **not** extract semantic relations by co-occurrence or validate their truth merely because a quotation exists. No API key or installation is required. For numeric fields and current review binding, read [references/scientific-bindings.md](references/scientific-bindings.md).

Use only the case's supplied environment. Read [references/platform-environment.md](references/platform-environment.md) and the actual `environment/resources.yaml`, execution contract and tool provenance before choosing commands. In the examples below, `python3` means the interpreter provided by `scientific-python`. Do not create a virtual environment, install pip/npm packages, start Docker, download a browser, or add a second model service. The official harness supplies the Agent. Resource labels alone do not establish package versions or executable paths.

## Start from the actual case

Read `/input/case.json`, `task.md`, `environment/resources.yaml` if supplied, and all referenced material paths. Inspect the **original output_contract** and preserve all its fields and the exact `case_id` in `/app/output/result.json`. Use `/app/work` for intermediates. The installed Skill is `/skills/weekly-skill`; locate helpers relative to this SKILL.md rather than assuming a checkout location. Save an honest partial result early, then replace it as work completes. Platform budget is 64 model requests / 900 seconds: cover both papers before polishing one paper.

Before extraction, make a compact request-to-evidence checklist from the actual questions and output schema. For each requested result, record its intended subject, principal value/method, unit or count kind, required conditions and attribution. After extraction, map it to actual node/edge IDs or an explicit unknown/unavailable reason. Read the relevant Methods and figure-caption context as well as the result paragraph. This checks requested-item coverage; it does not measure whole-paper recall. Keep this checklist outside the graph so task bookkeeping cannot become a scientific claim.

Read `corpus-manifest.json`, `primary-material.json`, and `secondary-material.json` when present. Establish independent sources by DOI/title/authors and original paths/hashes. `material.json` may be an aggregate of those papers; multiple formats of one DOI are not multiple papers. Root DOI/title/authors belong to the primary paper only. Do not apply them to secondary paragraphs. If manifest/file identity disagrees, preserve the disagreement and verify the text instead of trusting a topic label.

The organizer's JATS `paragraph_id` is a paragraph location, **not a PDF page**. Do not create PDF page numbers for text-only input. Consult supplied publisher XML for flattened formulas and subscripts. Missing figures, supplements, raw experimental/clinical data, and unavailable software state stay unavailable. Do not infer their values.

## Build a source-bound interpretation

Read [references/graph-contract.md](references/graph-contract.md) for the helper interface and graph fields. Run `python3 <skill>/scripts/kg.py --help` for commands. An optional first pass is:

```bash
python3 <skill>/scripts/kg.py index --input /input --output /app/work/corpus.json
```

Inspect this index against actual source files: automated source grouping is provisional. Correct ambiguous source mappings and preserve the original paragraph text and IDs. Record sources with DOI, title, authors, supplied license, file path, and actual SHA256. If a paragraph has no organizer ID, give it an explicit local locator such as `local:body:3`; never present that as a publisher ID. Missing or unreadable papers require an explicit partial status.

Same-DOI representations now share one canonical source; inspect `alternate_source_ids`, `representations`, paragraph `original_source_ids`, and `source_id_aliases` for provenance and conflicts. They do not establish cross-paper evidence. First plan source-local reading chunks, preserving complete paragraphs:

```bash
python3 <skill>/scripts/review_graph.py plan --corpus /app/work/corpus.json --output /app/work/reading-plan.json
```

Read the actual chunks from both papers. Identify short atomic candidate facts (subject, predicate, object, conditions, attribution, negation) before aligning nodes and assembling edges. Keep each candidate tied to its original paragraph, not a chunk-generated page. Record which paragraphs were read, yielded relevant facts, had no relevant facts for this task, or remain uncertain/unread. A plan alone is not completed reading. See [references/review-and-update.md](references/review-and-update.md) for the compact ledger and update interface.

1. Choose entity and relation types that answer the case's questions. Include relevant research objects, methods, tasks, metrics, conditions, findings, and researchers where the materials support them. Do not turn every noun into a node. Every substantive node and edge needs `{source_id, paragraph_id, quote}` with a short exact substring from its own source.
2. Distinguish a **concept** (a generic method/material class) from an **instance** (this paper's sample, dataset, model run, measurement, or finding). A shared method name can link both studies to one concept; it cannot make their samples or observations the same object. Scope instances to their paper and experiment. Store quantitative results as distinct measurement/finding nodes, with original value, unit, reported precision, method, conditions, reference electrode/basis if applicable, and uncertainty. Missing units or conditions remain missing; do not copy them from another study.
3. Extract directed relations only when the cited text supports that predicate and direction. Attach conditions to that relation, including comparison baseline, population/dataset, pH, temperature, and metric where relevant. Preserve negation and distinguish authors' direct findings from citations to others (`reported`), hypotheses (`inferred`), and unresolved statements. Co-occurrence alone supplies no scientific relation. Keep unverified suggestions out of factual query answers.
4. Resolve aliases through explicit abbreviation definitions, identifiers, structures/formulas, and compatible context. Log `merge`, `keep_separate`, or `unresolved` with candidate IDs, evidence, and rationale. Case-folding and punctuation alone are insufficient for chemical formulas, gene names, authors, or homonyms. Oxidation states, positional isomers, dataset versions, sample instances, and competing meanings of an acronym need separate nodes unless actual evidence establishes identity. Preserve canonical IDs when adding a paper; append evidence and aliases without replacing prior provenance.
5. Retain source-local contradictions and cross-study differences. Differences under unequal conditions are not automatically contradictions. Do not average different papers' numbers into a new result. If a reported total and its components disagree, preserve both statements and mark the discrepancy. Record meaningful unknowns and non-merges explicitly.

Bind numeric values, their units, and numeric conditions using `field_evidence`: exact source, paragraph, quote, complete numeric `literal`, and short source `context`. Value and unit must belong to the same quantity/clause. Keep inequalities, ranges, approximation and original units. Missing/unsupported bindings are unverified, not automatically accepted. For unitless counts/scores declare their quantity kind; do not use a scientific description as a physical unit.

Write `/app/work/graph.json`, then check evidence and structure:

```bash
python3 <skill>/scripts/kg.py validate --corpus /app/work/corpus.json --graph /app/work/graph.json --structural-only --output /app/work/draft-audit.json
```

Fix validation errors. Separately review the semantics of **every edge**, especially “uses”, “outperforms”, “supports”, and “contradicts”: a matching quotation alone is not entailment. Check that evidence actually mentions the entities, that the study conducted the claimed action rather than only citing it, and that numeric conditions remain attached. Mark unsupported candidates unresolved or remove them. A clean audit establishes mechanical integrity, not extraction accuracy or benchmark performance.

Capture fingerprints of the corpus and graph with `review_graph.py fingerprint` before an actual semantic/omission review. Read the current inputs, check entailment, direction, negation, attribution, conditions and numeric scope, and save real decisions plus the captured `reviewed_input_hashes` in `/app/work/review-ledger.json`. Look back for relevant omissions. Repairs invalidate the old binding: re-review changed content and affected conclusions, not merely regenerate hashes. Never fill a blanket “all read/all correct” ledger or automatically rebind prior decisions. Run:

```bash
python3 <skill>/scripts/review_graph.py review --corpus /app/work/corpus.json --graph /app/work/graph.json --ledger /app/work/review-ledger.json --output /app/output/review-report.json
python3 <skill>/scripts/kg.py validate --corpus /app/work/corpus.json --graph /app/work/graph.json --review-ledger /app/work/review-ledger.json --output /app/output/audit.json
```

Report unread/unreviewed items and remaining concerns. Reviewed-paragraph fraction is a self-reported reading measure, not extraction recall; the script checks consistency, not the truth of the Agent's review. The validator also checks evidence inside alignment and uncertainty records, and verifies merged canonical IDs.

## Execute queries and deliver artifacts

Create `/app/work/queries.json` with at least **three actual case-relevant queries** (also answer any specific supplied questions). Include a useful cross-paper query where possible, a relation/condition query, and an evidence or uncertainty query. Run the helper; do not write imagined query results:

```bash
python3 <skill>/scripts/kg.py query --corpus /app/work/corpus.json --graph /app/work/graph.json --review-ledger /app/work/review-ledger.json --queries /app/work/queries.json --output /app/output/query-results.json
python3 <skill>/scripts/kg.py export --graph /app/work/graph.json --output-dir /app/output/graph
```

Inspect the returned subgraphs and their evidence. An empty result means “not established by this graph/material”, not “scientifically false”. Read negated relations as negations. Inferred/uncertain relations cannot support a factual answer. Preserve the query, returned node/edge IDs, evidence, conditions, and unresolved alternatives with the answer.

Draft checks do not approve factual answers. Without current input-bound review, matching records are `unverified`; stale review or failed field checks are errors. Do not turn unreviewed candidates into prose facts. Current accepted Agent review remains a scientific assessment, not an independent accuracy measurement.

Use canonical IDs for scientific objects. Labels and aliases are case-sensitive by default (`CO` and `Co` remain distinct); a multi-match returns `ambiguous` with candidate IDs. Resolve it using an ID or scoped selector such as `{"label":"CE","type":"method","source_id":"paper-b"}`. Edge queries support nested exact `conditions`, e.g. `{"temperature_C":20}`; they do not infer unit conversions. Unknown/misplaced query fields are errors. A positive and negated assertion with identical endpoints, predicate and conditions returns `conflicted`; different conditions alone do not establish contradiction. Bounded path searches disclose `complete:false` when truncated.

Deliver the corpus, graph, alignment/conflict records, executed queries, audit, JSON/CSV/GraphML exports, and editable SVG. Render the actual SVG using the preinstalled `browser-automation` tool from the case and inspect its real PNG/PDF output. For a preinstalled Chromium CLI, use `platform_runtime.py render` as documented in the environment reference. If the actual tool is unavailable or fails, retain SVG and report `preview_unavailable`; do not install a replacement environment or claim a stale preview. Figures describe the constructed graph unless actual original scientific data support reproduction. If originals/data are unavailable, say that comparison is unavailable rather than inventing a similarity score or scientific curve. Avoid exposing implementation details in the final scientific narrative.

Finish `/app/output/result.json` using the original output_contract, exact `case_id`, status/reason, sources, uncertainties, and artifact paths. Summarize the actual main result and query findings, with both papers represented and all substantive claims traceable. Status is partial if required sources, semantic coverage, validation, queries, or previews remain incomplete. Reopen the final JSON and verify referenced files exist. Do not claim official scores, speed gains, or a baseline comparison: the platform performs those runs.

Check every requested item against the supplied schema before delivery. A requested temperature belongs in its required value field even when it also appears among preparation conditions. Preserve structured ranges, approximate values and explicit count kinds internally; if the output contract requires separate endpoints, a count unit, or a method list, export that faithful representation with the same evidence. Do not drop qualifiers to satisfy a narrow format. Do not assume a downstream evaluator combines a chemical name with a separate concentration field or understands an acronym embedded in prose. Use stable method identifiers plus source labels where the contract permits. Never adapt output to undisclosed reference answers.

## Reuse and failure boundaries

For repeated runs on identical inputs, reuse IDs and deterministic exports. For incremental inputs, use the executable update helper with the combined source corpus and explicit merge decisions:

```bash
python3 <skill>/scripts/update_graph.py --base /app/work/old-graph.json --delta /app/work/new-paper-graph.json --corpus /app/work/combined-corpus.json --decisions /app/work/identity-decisions.json --output /app/work/updated-graph.json --changes /app/output/change-log.json
```

The helper retains old IDs, values, conditions, source versions, and observations. It never merges by spelling/similarity alone. Only evidence-supported explicit decisions map a delta node to an existing node; sample/model/measurement instances require identity evidence. Repeated ingestion is idempotent. Conflicts write a report, exit nonzero and leave an existing output untouched. Recheck the updated graph and rerun its queries and review. See the linked reference for source-version limits and decision fields. For missing materials, unreadable XML/PDF, ambiguous authors/acronyms, unsupported relations, or no-result queries, preserve the usable subset, identify the exact failed source/locator, and return a partial/unknown result with a concrete recovery step.

This submission includes an executable miniature **synthetic interface example**, not a prepared answer or official test output. Run `python3 <skill>/scripts/example.py --output-dir /app/work/example` to inspect the schema and exercise validation/query/export. Its fabricated teaching records must never be included in a real case graph. See [references/method.md](references/method.md) for the example, limitations, provenance, and maintenance information.
