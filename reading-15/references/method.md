# Method, example, and limits

Version: 1.3.0, 2026-11-27. Maintainer: the submitting project. Code and instructions are authored for this challenge, licensed MIT (see LICENSE). Use the scientific-python interpreter and browser-automation tool declared by the actual case environment. Core helpers and SVG export use Python standard library only; no installation, Node/sharp, external model service or separate environment is required. Public resource labels do not disclose exact image/package versions; record actual availability at runtime. See [platform-environment.md](platform-environment.md). The official harness supplies scientific reading and extraction capability; no standalone automatic extraction claim is made.

## Minimal interface example

Run `python3 scripts/example.py --output-dir /tmp/literature-graph-example`, relative to the skill directory. It creates two explicitly synthetic source records and a small source-bound graph, then actually executes draft validation (`--structural-only`), three queries, and exports. Its matching query records remain `unverified` without an actual current review; successful execution is not factual approval. Example results are teaching output only, and are generated at runtime rather than submitted as official case answers. Inspect corpus.json, graph.json, queries.json, audit.json, query-results.json, and export/.

The example illustrates why a generic method can be shared while same-named sample instances and different measurements remain separate. A phrase match establishes provenance, not relation entailment. Before a scientific use, the Agent must read actual papers, choose the useful ontology and relation directions, and review evidence semantics.

## What is checked

Deterministic checks reject nonexistent paragraph IDs, source swaps, altered quotes, unsupported endpoints, duplicate IDs, missing evidence, and misleading PDF page numbers in text-only sources. Query execution and machine-readable exports make the workflow independently runnable. No local synthetic check is a platform benchmark, extraction precision estimate, or comparison to a baseline Agent.

Version 1.2 binds numeric values, reported precision, units, and numeric conditions to their actual source clauses through `field_evidence`. A nearby number or unit elsewhere in the quotation is insufficient. Supported inequalities, ranges, approximation, and fixed conversions retain their source notation; unsupported interpretations remain unverified. See [scientific-bindings.md](scientific-bindings.md) for the field contract and limits.

Scientific review is bound to the current corpus and graph with SHA256 `canonical-json-v1` fingerprints. A source or graph change requires a new review of the affected content and conclusions; generating fresh hashes alone cannot carry forward old decisions. Whitespace and object-key order alone do not invalidate canonical bindings. Legacy raw-byte bindings require exact current file hashes. Missing/stale bindings cannot authorize factual answers.

`kg.py validate` requires a valid current review ledger and accepted reviews for every direct, reported, and negated edge. `--structural-only` explicitly checks an unreviewed draft, including its required numeric field bindings, and leaves `scientific_ready:false`. Factual CLI queries require the corpus and a current ledger as well: matching unapproved records are `unverified`, while invalid inputs or stale review produce errors. Inspect the validation scope, review decisions, query status, and remaining warnings; `valid:true` is not a proof of scientific truth.

Version 1.1 adds executable incremental updates, reading plans and review ledgers, exact/scoped entity selection and condition filters, provenance checks on alignment/uncertainty, and one-paper identity across same-DOI formats. The staged extraction/review and incremental organization were informed by source inspection of KGGen (`6259b4c`), iText2KG (`840aba2`), GraphRAG (`bc7c828`), and SciKGExtract (`5f803fe`). These are design references, not runtime dependencies; no third-party implementation code was copied. The project-level comparison records pinned full commit URLs and implementation boundaries. See [review-and-update.md](review-and-update.md) for the executable interfaces.

## Limits and recovery

- The source indexer is conservative and schema-dependent. Correct ambiguous mapping using the original corpus manifest; never fix an error by inventing metadata or changing source text.
- Relation entailment and direction, scientific causality, author disambiguation, chemical identity, and relevant omissions still require the Agent's reading and judgment. A passing field check and an accepted Agent review cannot detect every reversed relation, causal error, or omitted fact. Missing information stays unknown.
- Review coverage is self-reported reading coverage, not extraction recall. A complete ledger can retain uncertain statements and unextracted information; do not fill blanket pass decisions to make the report look complete.
- Concept identity does not establish instance identity. Matching labels alone cannot merge samples, model fits, measurements, or conditions.
- Queries answer the represented graph; no-match does not establish absence in nature or even full absence in the paper.
- Graph diagrams are evidence maps. Reproducing a scientific plot requires actual underlying values and original comparison targets. Text-only sources do not provide hidden pixels, supplements, or numerical series.
- Use the preinstalled case browser for previews. Retain editable SVG and explicitly report a missing PNG/PDF preview when the actual supplied tool cannot render. Never install another renderer or infer a successful preview from an old file.

For maintenance, fix demonstrated indexing/validation failures with a raw-input regression, preserve the graph interface, and rerun the miniature example plus actual evidence and field checks. After changing corpus/graph content, perform the necessary semantic and omission review, write a newly bound ledger, and rerun factual validation and queries. Keep historical ledgers as history rather than silently rebinding them. Keep new aliases or domain rules local to the paper when their broader applicability is unsupported.
