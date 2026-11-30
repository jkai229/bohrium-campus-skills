#!/usr/bin/env python3
"""Evidence-bound literature graphs: index, verify, query, and export.

Python >=3.9, standard library only. Semantic extraction and identity decisions
belong to the reading Agent; this utility never invents entities or relations.
"""
import argparse
import collections
import csv
import hashlib
import html
import json
import math
import re
import sys
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path

VERSION = "1.3.0"
EPISTEMIC = {"direct", "reported", "inferred", "uncertain", "negated"}
TEXT_KEYS = ("text", "paragraph_text", "original_text", "content", "body")
SOURCE_KEYS = ("source_id", "paper_id", "document_id", "article_id")
PARAGRAPH_KEYS = ("paragraph_id", "para_id", "pid", "id")


def read_json(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def norm(text):
    return " ".join(unicodedata.normalize("NFC", str(text)).split())


def first(obj, keys, default=None):
    return next((obj[k] for k in keys if obj.get(k) not in (None, "", [])), default)


def doi_value(value):
    if not isinstance(value, str):
        return None
    return re.sub(r"^https?://(?:dx\.)?doi\.org/|^doi:\s*", "", value.strip(), flags=re.I)


def iter_objects(value):
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from iter_objects(child)
    elif isinstance(value, list):
        for child in value:
            yield from iter_objects(child)


def index_material(args):
    root = Path(args.input).resolve()
    if not root.exists():
        raise ValueError("Input does not exist: " + str(root))
    paths = sorted(root.rglob("*")) if root.is_dir() else [root]
    base = root if root.is_dir() else root.parent
    output_path = Path(args.output).resolve()
    files = [p for p in paths if p.is_file() and not p.is_symlink()
             and p.suffix.lower() in {".json", ".md", ".txt", ".xml"}
             and p.resolve() != output_path]
    corpus = {"schema_version": "1.0", "sources": [], "paragraphs": [],
              "files": [], "warnings": []}
    sources = {}
    by_doi = {}
    source_aliases = collections.defaultdict(set)
    source_redirects = {}
    file_bindings = collections.defaultdict(set)
    parsed = {}

    def warn(code, path, detail):
        corpus["warnings"].append({"code": code, "path": str(path), "detail": detail})

    def canonical_sid(sid):
        while sid in source_redirects:
            sid = source_redirects[sid]
        return sid

    def register(meta, path, fallback=False, context_sid=None):
        raw = first(meta, SOURCE_KEYS)
        raw_sid = str(raw) if raw is not None else None
        doi = doi_value(first(meta, ("doi", "DOI")))
        doi_key = doi.casefold() if doi else None
        aliases = {canonical_sid(s) for s in source_aliases.get(raw_sid, set())}
        if raw_sid in sources:
            aliases.add(canonical_sid(raw_sid))
        if doi_key in by_doi:
            # A paper can have multiple organizer IDs and formats. Its DOI takes
            # precedence over a format-specific ID when establishing identity.
            sid = canonical_sid(by_doi[doi_key])
            for alias in sorted(aliases):
                if alias == sid or alias not in sources:
                    continue
                previous = sources[alias]
                if previous.get("doi") and doi_value(previous["doi"]).casefold() != doi_key:
                    warn("source_identity_conflict", path,
                         "Source ID is reused across different DOIs; paper identities remain separate: " + str(raw_sid))
                    continue
                # An aggregate may have introduced the ID before paper metadata
                # was read. Redirect that provisional record and all paragraphs.
                current = sources[sid]
                for key in ("title", "authors", "license"):
                    if current.get(key) and previous.get(key) and current[key] != previous[key]:
                        warn("source_metadata_conflict", path,
                             "DOI-based source reconciliation found differing " + key + "; representations retained: " + alias)
                for key, value in previous.items():
                    if key in {"source_id", "identity_status", "file_paths", "alternate_source_ids", "representations"}:
                        continue
                    if not current.get(key) and value:
                        current[key] = value
                for key in ("file_paths", "alternate_source_ids", "representations"):
                    current.setdefault(key, [])
                    for value in previous.get(key, []):
                        if value not in current[key]:
                            current[key].append(value)
                if alias not in current["alternate_source_ids"]:
                    current["alternate_source_ids"].append(alias)
                source_redirects[alias] = sid
                del sources[alias]
                warn("same_doi_source_alias", path,
                     "Source IDs refer to one DOI; preserve both representations under " + sid + ": " + alias)
        elif raw_sid:
            compatible = [s for s in aliases if s in sources and
                          (not doi_key or not sources[s].get("doi") or
                           doi_value(sources[s]["doi"]).casefold() == doi_key)]
            context_sid = canonical_sid(context_sid) if context_sid else None
            if context_sid in compatible:
                sid = context_sid
            elif len(compatible) == 1:
                sid = compatible[0]
            elif len(compatible) > 1:
                # Reused IDs without DOI or file context cannot choose a paper.
                sid = "unresolved:" + hashlib.sha256((str(path) + "|" + raw_sid).encode()).hexdigest()[:12]
                fallback = True
                warn("ambiguous_source_alias", path,
                     "Source ID matches multiple papers; explicit DOI/file context is required: " + raw_sid)
            else:
                sid = raw_sid
                if sid in sources or sid in source_redirects:
                    # The same organizer ID was reused for different DOIs.
                    sid += ":" + hashlib.sha256((doi_key or str(path)).encode()).hexdigest()[:8]
                    warn("source_identity_conflict", path,
                         "Same source_id has different DOI; papers remain separate: " + raw_sid)
        else:
            sid = "doi:" + doi if doi else "file:" + hashlib.sha256(str(path).encode()).hexdigest()[:12]
        declared_path = first(meta, ("path", "file", "filename", "material_path", "json_path", "text_path"))
        actual_path = str(declared_path) if isinstance(declared_path, str) and (base / declared_path).is_file() else str(path)
        item = {"source_id": sid, "doi": doi,
                "title": first(meta, ("title", "article_title", "paper_title")),
                "authors": meta.get("authors", []), "path": actual_path,
                "sha256": digest(base / actual_path) if (base / actual_path).is_file() else None}
        if "license" in meta:
            item["license"] = meta["license"]
        if fallback:
            item["identity_status"] = "file_local_unresolved"
        representation = {"original_source_id": raw_sid or sid, "path": actual_path,
                          "metadata_path": str(path), "sha256": item["sha256"]}
        for key in ("doi", "title", "authors", "license"):
            if item.get(key):
                representation[key] = item[key]
        item["representations"] = [representation]
        item["file_paths"] = list(dict.fromkeys((actual_path, str(path))))
        item["alternate_source_ids"] = [raw_sid] if raw_sid and raw_sid != sid else []
        if sid in sources:
            old = sources[sid]
            if doi and old.get("doi") and doi.casefold() != old["doi"].casefold():
                warn("source_identity_conflict", path,
                     "Same source_id has different DOI; file requires manual disambiguation: " + sid)
                # Do not combine independent papers under a conflicting identifier.
                sid += ":" + hashlib.sha256(doi.encode()).hexdigest()[:8]
                item["source_id"] = sid
            else:
                for key in ("title", "authors", "license"):
                    if old.get(key) and item.get(key) and old[key] != item[key]:
                        warn("source_metadata_conflict", path,
                             "Same paper identity has differing " + key + "; original representations are retained: " + sid)
                for key, val in item.items():
                    if not old.get(key) and val:
                        old[key] = val
                if "manifest" in Path(old.get("path", "")).name.lower() and "manifest" not in Path(actual_path).name.lower():
                    old["metadata_path"] = old["path"]
                    old["path"], old["sha256"] = actual_path, item["sha256"]
                for key in ("file_paths", "alternate_source_ids", "representations"):
                    old.setdefault(key, [])
                    for value in item[key]:
                        if value not in old[key]:
                            old[key].append(value)
                if doi and old.get("identity_status") == "file_local_unresolved":
                    old.pop("identity_status", None)
                source_aliases[raw_sid or sid].add(sid)
                if raw_sid and raw_sid != sid:
                    warn("same_doi_source_alias", path,
                         "Alternate source_id maps to existing paper identity " + sid + ": " + raw_sid)
                if doi:
                    by_doi.setdefault(doi.casefold(), sid)
                return sid
        sources[sid] = item
        source_aliases[raw_sid or sid].add(sid)
        if doi:
            by_doi.setdefault(doi.casefold(), sid)
        return sid

    # Inventory bytes before parsing. Manifests bind paper identities to files;
    # the first paper's metadata is never inherited by a second explicit source.
    for path in files:
        rel = str(path.relative_to(base))
        corpus["files"].append({"path": rel, "sha256": digest(path), "bytes": path.stat().st_size})
        if path.suffix.lower() == ".json":
            try:
                parsed[path] = read_json(path)
            except (ValueError, UnicodeError) as exc:
                warn("unreadable_json", rel, str(exc))
    manifest_files = [p for p in parsed if "manifest" in p.name.lower()]
    for path in manifest_files:
        rel = str(path.relative_to(base))
        for obj in iter_objects(parsed[path]):
            if not (first(obj, SOURCE_KEYS) or first(obj, ("doi", "DOI"))):
                continue
            sid = register(obj, rel)
            for key in ("path", "file", "filename", "material_path", "json_path", "text_path"):
                value = obj.get(key)
                if isinstance(value, str):
                    file_bindings[value].add(sid)
                    file_bindings[Path(value).name].add(sid)
            for key in ("files", "paths", "artifacts"):
                values = obj.get(key, [])
                if isinstance(values, list):
                    for value in values:
                        name = value if isinstance(value, str) else first(value, ("path", "file", "filename")) if isinstance(value, dict) else None
                        if name:
                            file_bindings[str(name)].add(sid)
                            file_bindings[Path(str(name)).name].add(sid)

    seen = {}

    def add_para(sid, pid, text, section, path, generated=False, original_sid=None):
        if not isinstance(text, str) or not text.strip():
            return
        original_sid = str(original_sid or sid)
        sid, pid = canonical_sid(str(sid)), str(pid)
        key = (sid, pid)
        if key in seen and seen[key]["text"] == text:
            rec = seen[key]
            rec.setdefault("duplicate_paths", [])
            if str(path) != rec["path"] and str(path) not in rec["duplicate_paths"]:
                rec["duplicate_paths"].append(str(path))
            if original_sid not in rec["original_source_ids"]:
                rec["original_source_ids"].append(original_sid)
            return
        rec = {"source_id": sid, "paragraph_id": pid, "text": text,
               "section": section or "", "path": str(path),
               "original_source_ids": [original_sid],
               "locator_kind": "generated_text_block" if generated else "supplied_paragraph_id"}
        if generated:
            rec["locator_note"] = "Locally generated block ID, not an original JATS ID or PDF page."
        if key in seen:
            warn("paragraph_text_conflict", path,
                 "Different texts share source_id/paragraph_id " + sid + "/" + pid + "; inspect originals.")
            rec["conflicting_variant"] = True
        else:
            seen[key] = rec
        corpus["paragraphs"].append(rec)

    def bound_source(path):
        rel = str(path.relative_to(base))
        found = {canonical_sid(s) for s in
                 file_bindings.get(rel, set()) | file_bindings.get(path.name, set())}
        if len(found) == 1:
            return next(iter(found))
        if len(found) > 1:
            warn("ambiguous_file_identity", rel, "Manifest binds multiple sources to file; use per-paragraph IDs.")
        return None

    for path, data in parsed.items():
        if path in manifest_files or path.name.lower() in {"case.json", "result.json", "graph.json", "audit.json", "queries.json", "answers.json", "arm_manifest.json"}:
            continue
        rel = str(path.relative_to(base))
        initial = bound_source(path)
        fallback = None
        counter = [0]

        def local_source():
            nonlocal fallback
            if fallback is None:
                fallback = register({}, rel, fallback=True)
                warn("unresolved_source_identity", rel,
                     "No independent paper identity found; file-local source is provisional. Do not treat copies as independent papers.")
            return fallback

        def walk(value, sid=None, section="", context="", original_sid=None):
            if isinstance(value, list):
                for child in value:
                    walk(child, sid, section, context, original_sid)
                return
            if not isinstance(value, dict):
                # String paragraphs in a recognized paragraphs array need explicit
                # local locators; arbitrary metadata strings are not body text.
                if isinstance(value, str) and context in {"paragraphs", "paragraph", "body", "texts"}:
                    counter[0] += 1
                    add_para(sid or local_source(), "block-" + str(counter[0]), value, section, rel, True, original_sid)
                return
            explicit = first(value, SOURCE_KEYS)
            own_doi = doi_value(first(value, ("doi", "DOI")))
            if explicit or own_doi:
                # Explicit child IDs override ancestor metadata. Register only this
                # object's metadata, never copy the ancestor's DOI or authors.
                original_sid = str(explicit) if explicit is not None else original_sid
                sid = register(value, rel, context_sid=sid)
            section = first(value, ("section", "section_title", "heading"), section)
            if isinstance(section, dict):
                section = first(section, ("title", "name"), "")
            text = first(value, TEXT_KEYS)
            pid = first(value, PARAGRAPH_KEYS)
            if isinstance(text, str) and (pid is not None or context in {"paragraphs", "paragraph", "body", "texts"}):
                counter[0] += 1
                add_para(sid or local_source(), pid if pid is not None else "block-" + str(counter[0]),
                         text, section, rel, pid is None, original_sid)
            # The own text was already consumed; metadata strings must not be
            # indexed as standalone paragraphs, but nested paper objects must be.
            for key, child in value.items():
                if key in TEXT_KEYS and isinstance(child, str):
                    continue
                if key in {"references", "bibliography", "citations", "authors", "output_contract"}:
                    continue
                if isinstance(child, (dict, list)):
                    walk(child, sid, section, key, original_sid)

        walk(data, initial)

    for path in files:
        if path.suffix.lower() == ".json":
            continue
        rel = str(path.relative_to(base))
        sid = bound_source(path)
        # A same-stem Markdown mirror is the same paper, not another source.
        mirror = [s for s in sources.values() if Path(s.get("path", "")).stem == path.stem
                  and s.get("path") != rel]
        if sid is None and len(mirror) == 1:
            sid = mirror[0]["source_id"]
        if path.suffix.lower() == ".xml":
            try:
                xml = ET.parse(path).getroot()
            except (ET.ParseError, UnicodeError) as exc:
                warn("unreadable_xml", rel, str(exc)); continue
            tag = lambda el: el.tag.rsplit("}", 1)[-1]
            article_meta = next((e for e in xml.iter() if tag(e) == "article-meta"), None)
            if article_meta is not None:
                doi = next(("".join(e.itertext()).strip() for e in article_meta.iter()
                            if tag(e) == "article-id" and e.get("pub-id-type") == "doi"), None)
                title = next(("".join(e.itertext()).strip() for e in article_meta.iter() if tag(e) == "article-title"), None)
                authors = []
                for contrib in article_meta.iter():
                    if tag(contrib) != "contrib" or contrib.get("contrib-type") != "author":
                        continue
                    names = [e for e in contrib if tag(e) in {"name", "string-name"}]
                    author = None
                    if names:
                        name = names[0]
                        given = next(("".join(e.itertext()).strip() for e in name if tag(e) == "given-names"), "")
                        surname = next(("".join(e.itertext()).strip() for e in name if tag(e) == "surname"), "")
                        suffix = next(("".join(e.itertext()).strip() for e in name if tag(e) == "suffix"), "")
                        author = " ".join(v for v in (given, surname, suffix) if v)
                        if not author:
                            author = "".join(name.itertext()).strip()
                    else:
                        author = next(("".join(e.itertext()).strip() for e in contrib if tag(e) == "collab"), None)
                    if author and author not in authors:
                        authors.append(author)
                if not authors:
                    warn("unresolved_xml_authors", rel,
                         "No explicit contrib-type=author personal or collective name was found; inspect publisher metadata.")
                if doi:
                    sid = register({"doi": doi, "title": title, "authors": authors}, rel)
            if sid is None:
                sid = register({}, rel, True)
                warn("unresolved_source_identity", rel, "XML has no resolvable article DOI or manifest binding.")
            body = next((e for e in xml.iter() if tag(e) == "body"), None)
            if body is None:
                warn("no_xml_body", rel, "No JATS body found; not indexing metadata as research evidence."); continue
            count = [0]
            def walk_xml(element, section_titles):
                current_titles = section_titles
                if tag(element) == "sec":
                    title_element = next((e for e in element if tag(e) == "title"), None)
                    if title_element is not None:
                        sec_title = "".join(title_element.itertext()).strip()
                        if sec_title:
                            current_titles = section_titles + [sec_title]
                if tag(element) == "p":
                    count[0] += 1
                    supplied = element.get("id")
                    add_para(sid, supplied or "xml-block-" + str(count[0]),
                             "".join(element.itertext()), " / ".join(current_titles), rel, not supplied)
                for child in element:
                    walk_xml(child, current_titles)
            walk_xml(body, [])
        else:
            # Avoid indexing task/readme/instructions as a paper.
            if path.name.lower() in {"task.md", "readme.md", "skill.md", "github_url.txt", "requirements.txt", "challenge.md"}:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeError as exc:
                warn("unreadable_text", rel, str(exc)); continue
            if sid is None:
                sid = register({}, rel, True)
                warn("unresolved_source_identity", rel, "Text file has no manifest paper binding; source identity is provisional.")
            section, count = "", 0
            for block in re.split(r"\n\s*\n", text):
                if not block.strip():
                    continue
                if re.match(r"^#{1,6}\s+", block):
                    section = re.sub(r"^#{1,6}\s+", "", block).strip()
                    continue
                count += 1
                add_para(sid, "text-block-" + str(count), block, section, rel, True)

    # DOI metadata may arrive after an aggregate's paragraphs. Rebind those
    # earlier records, preserving original source IDs and format-specific paths.
    rebound, paragraph_keys, locator_texts = [], {}, collections.defaultdict(set)
    for paragraph in corpus["paragraphs"]:
        previous_sid = paragraph["source_id"]
        paragraph["source_id"] = canonical_sid(previous_sid)
        if previous_sid != paragraph["source_id"] and previous_sid not in paragraph["original_source_ids"]:
            paragraph["original_source_ids"].append(previous_sid)
        key = (paragraph["source_id"], paragraph["paragraph_id"], paragraph["text"])
        if key in paragraph_keys:
            kept = paragraph_keys[key]
            for field, values in (("original_source_ids", paragraph["original_source_ids"]),
                                  ("duplicate_paths", [paragraph["path"]] + paragraph.get("duplicate_paths", []))):
                kept.setdefault(field, [])
                for value in values:
                    if value not in kept[field] and (field != "duplicate_paths" or value != kept["path"]):
                        kept[field].append(value)
            continue
        locator = key[:2]
        if locator_texts[locator] and paragraph["text"] not in locator_texts[locator]:
            paragraph["conflicting_variant"] = True
            warn("paragraph_text_conflict", paragraph["path"],
                 "Same DOI and paragraph locator have different texts across representations; inspect originals: " + "/".join(locator))
        locator_texts[locator].add(paragraph["text"])
        paragraph_keys[key] = paragraph
        rebound.append(paragraph)
    corpus["paragraphs"] = rebound
    corpus["source_id_aliases"] = [
        {"original_source_id": alias,
         "canonical_source_ids": sorted({canonical_sid(s) for s in targets}),
         "ambiguous": len({canonical_sid(s) for s in targets}) > 1}
        for alias, targets in sorted(source_aliases.items())
        if {canonical_sid(s) for s in targets} != {alias}]
    used = {p["source_id"] for p in corpus["paragraphs"]}
    corpus["sources"] = [v for k, v in sources.items() if k in used]
    corpus["summary"] = {"files": len(corpus["files"]), "sources": len(corpus["sources"]),
                         "paragraphs": len(corpus["paragraphs"]),
                         "identity_resolved_sources": sum(s.get("identity_status") != "file_local_unresolved" for s in corpus["sources"])}
    corpus["limits"] = ["Indexing does not extract semantic relations or prove that papers are independent.",
                        "Generated block IDs are local text locators, never PDF page numbers.",
                        "Review source mapping and paragraph conflicts before building the graph."]
    write_json(args.output, corpus)
    print(json.dumps(corpus["summary"], ensure_ascii=False))
    return 0 if corpus["paragraphs"] else 2


def audit_graph(corpus, graph):
    errors, warnings = [], []
    def err(code, item, detail):
        errors.append({"code": code, "item": item, "detail": detail})
    def warn(code, item, detail):
        warnings.append({"code": code, "item": item, "detail": detail})
    stats = {"nodes": 0, "edges": 0, "evidence": 0, "exact_evidence": 0, "normalized_evidence": 0}
    def early_failure():
        return {"schema_version": "1.1", "valid": False, "errors": errors,
                "warnings": warnings, "stats": stats,
                "verified_scope": "Malformed input; scientific content has not been verified."}
    if not isinstance(corpus, dict):
        err("corpus_shape", "corpus", "Corpus must be an object.")
        return early_failure()
    if not isinstance(graph, dict):
        err("graph_shape", "graph", "Graph must be an object.")
        return early_failure()
    for key in ("sources", "paragraphs"):
        if not isinstance(corpus.get(key), list):
            err("corpus_fields", key, "Expected a list.")
    if errors:
        return early_failure()
    source_ids, doi_sources = set(), {}
    for index, source in enumerate(corpus["sources"]):
        loc = "sources[" + str(index) + "]"
        if not isinstance(source, dict) or not isinstance(source.get("source_id"), str) or not source["source_id"]:
            err("source_shape", loc, "Source needs a nonempty string source_id.")
            continue
        sid = source["source_id"]
        if sid in source_ids:
            err("duplicate_source_id", loc, sid)
        source_ids.add(sid)
        doi = doi_value(source.get("doi"))
        if doi:
            prior = doi_sources.setdefault(doi.casefold(), sid)
            if prior != sid:
                err("duplicate_paper_identity", loc, "One DOI has multiple source IDs; reconcile the representations before counting independent papers.")
    paras = collections.defaultdict(list)
    for index, paragraph in enumerate(corpus["paragraphs"]):
        loc = "paragraphs[" + str(index) + "]"
        if not isinstance(paragraph, dict) or not all(isinstance(paragraph.get(k), str) for k in ("source_id", "paragraph_id", "text")):
            err("paragraph_shape", loc, "source_id, paragraph_id and text must be strings.")
            continue
        if paragraph["source_id"] not in source_ids:
            err("paragraph_source", loc, "Paragraph points to an unknown source.")
        paras[(paragraph["source_id"], paragraph["paragraph_id"])].append(paragraph)

    def evidence_check(item, name):
        evidence = item.get("evidence")
        if not isinstance(evidence, list) or not evidence:
            err("missing_evidence", name, "Every substantive node and edge requires evidence.")
            return set()
        used = set()
        for index, ev in enumerate(evidence):
            loc = name + ".evidence[" + str(index) + "]"
            if not isinstance(ev, dict):
                err("evidence_shape", loc, "Evidence must be an object."); continue
            sid, pid, quote = ev.get("source_id"), ev.get("paragraph_id"), ev.get("quote")
            if not isinstance(sid, str) or not isinstance(pid, str) or not isinstance(quote, str) or not quote.strip():
                err("evidence_fields", loc, "source_id, paragraph_id and a nonempty exact quote must be strings."); continue
            stats["evidence"] += 1
            used.add(sid)
            candidates = paras.get((sid, pid), [])
            if sid not in source_ids:
                err("unknown_source", loc, "Unknown independent paper source_id: " + sid)
            if not candidates:
                err("unknown_paragraph", loc, "No matching source_id/paragraph_id in corpus."); continue
            if any(quote in p["text"] for p in candidates):
                stats["exact_evidence"] += 1
            elif any(norm(quote) in norm(p["text"]) for p in candidates):
                stats["normalized_evidence"] += 1
                warn("whitespace_normalized_quote", loc, "Quote matches only after NFC/whitespace normalization; prefer exact text.")
            else:
                err("quote_not_found", loc, "Quote is not a substring of the cited paragraph.")
            if len({p["text"] for p in candidates}) > 1:
                warn("source_paragraph_conflict", loc, "Corpus has conflicting text variants for this locator; inspect original material.")
            if any(k in ev for k in ("page", "pdf_page", "page_number")):
                matching = [p for p in candidates if quote in p["text"]]
                if not matching or not any(p.get("pdf_page") == ev.get("pdf_page", ev.get("page", ev.get("page_number"))) for p in matching):
                    err("unverified_pdf_page", loc, "Corpus has no matching original PDF page; JATS IDs are not PDF pages.")
        return used

    node_by_id, edge_ids = {}, set()
    for kind in ("nodes", "edges"):
        if not isinstance(graph.get(kind), list):
            err("graph_fields", kind, "Expected a list.")
    for index, node in enumerate(graph.get("nodes", []) if isinstance(graph.get("nodes"), list) else []):
        name = "nodes[" + str(index) + "]"
        if not isinstance(node, dict):
            err("node_shape", name, "Node must be an object."); continue
        stats["nodes"] += 1
        nid = node.get("id")
        if not isinstance(nid, str) or not nid:
            err("node_id", name, "Node ID must be a nonempty string.")
        elif nid in node_by_id:
            err("duplicate_node_id", name, nid)
        else:
            node_by_id[nid] = node
        for key in ("label", "type"):
            if not isinstance(node.get(key), str) or not node[key].strip():
                err("node_field", name, key + " must be a nonempty string.")
        if not isinstance(node.get("scope"), str) or node["scope"] not in {"concept", "instance"}:
            err("node_scope", name, "Use concept for general terms and instance for specific samples/datasets/results/experiments.")
        if not isinstance(node.get("aliases"), list) or not all(isinstance(a, str) for a in node.get("aliases", [])):
            err("aliases_shape", name, "aliases must be a list of strings.")
        used = evidence_check(node, name)
        declared = node.get("source_ids")
        if not isinstance(declared, list) or not all(isinstance(s, str) for s in declared):
            err("node_sources", name, "source_ids must be a list of independent paper IDs.")
        elif set(declared) != used:
            err("node_source_mismatch", name, "source_ids must equal the paper IDs in the node's evidence.")
        if node.get("scope") == "instance" and len(used) > 1:
            if not isinstance(node.get("identity_evidence"), list) or not node.get("identity_evidence"):
                err("cross_paper_instance_merge", name, "Shared terms do not prove identical physical samples/model instances; provide explicit identity_evidence or split instances.")
            else:
                evidence_check({"evidence": node["identity_evidence"]}, name + ".identity_evidence")
                warn("instance_identity_requires_review", name, "Quoted identity evidence must explicitly establish the same instance; source anchoring alone cannot establish identity.")
        if node.get("scope") == "concept" and len(used) > 1 and not graph.get("alignment_log"):
            warn("unlogged_alignment", name, "Record the explicit cross-paper concept alignment decision.")
    triples = set()
    for index, edge in enumerate(graph.get("edges", []) if isinstance(graph.get("edges"), list) else []):
        name = "edges[" + str(index) + "]"
        if not isinstance(edge, dict):
            err("edge_shape", name, "Edge must be an object."); continue
        stats["edges"] += 1
        eid = edge.get("id")
        if not isinstance(eid, str) or not eid:
            err("edge_id", name, "Edge ID must be a nonempty string.")
        elif eid in edge_ids:
            err("duplicate_edge_id", name, eid)
        edge_ids.add(eid if isinstance(eid, str) else str(eid))
        for key in ("source", "target"):
            if not isinstance(edge.get(key), str) or edge[key] not in node_by_id:
                err("dangling_endpoint", name, key + " does not identify a node.")
        if not isinstance(edge.get("relation"), str) or not edge.get("relation", "").strip():
            err("relation_type", name, "relation must be a nonempty directed predicate.")
        if not isinstance(edge.get("conditions"), dict):
            err("missing_conditions", name, "conditions must be an object; use {} only if the source supplies no relevant constraint.")
        if not isinstance(edge.get("epistemic_status"), str) or edge["epistemic_status"] not in EPISTEMIC:
            err("epistemic_status", name, "Allowed: " + ", ".join(sorted(EPISTEMIC)))
        evidence_check(edge, name)
        if edge.get("epistemic_status") in ("inferred", "uncertain"):
            warn("non_direct_relation", name, "Keep this edge visibly qualified in all answers; lexical evidence is not proof of entailment.")
        signature = (str(edge.get("source")), str(edge.get("target")), str(edge.get("relation")),
                     json.dumps(edge.get("conditions"), sort_keys=True, ensure_ascii=False), str(edge.get("epistemic_status")),
                     json.dumps(edge.get("evidence"), sort_keys=True, ensure_ascii=False))
        if signature in triples:
            warn("duplicate_assertion", name, "Identical assertion and evidence already occur.")
        triples.add(signature)
    stats["node_edge_evidence"] = stats["evidence"]
    alignment = graph.get("alignment_log", [])
    if not isinstance(alignment, list):
        err("alignment_log_shape", "alignment_log", "Expected a list.")
    else:
        for index, decision in enumerate(alignment):
            name = "alignment_log[" + str(index) + "]"
            if not isinstance(decision, dict) or decision.get("decision") not in ("merge", "keep_separate", "unresolved"):
                err("alignment_decision", name, "Use merge, keep_separate or unresolved.")
                continue
            if not (decision.get("rationale") or decision.get("reason") or decision.get("basis")):
                err("alignment_basis", name, "State the basis for merging or keeping objects separate.")
            if decision["decision"] == "merge":
                canonical = decision.get("canonical_id")
                if not isinstance(canonical, str) or canonical not in node_by_id:
                    err("alignment_canonical_id", name, "Merged canonical_id must identify an existing node.")
            for key in ("entity_ids", "node_ids"):
                if key in decision and (not isinstance(decision[key], list) or not all(isinstance(v, str) and v in node_by_id for v in decision[key])):
                    err("alignment_node_reference", name, key + " must reference graph node IDs; source-local candidate names belong in candidates.")
            if decision["decision"] in {"merge", "keep_separate"} or "evidence" in decision:
                evidence_check(decision, name)
    if not isinstance(graph.get("uncertainty", []), list):
        err("uncertainty_shape", "uncertainty", "Expected a list.")
    else:
        for index, record in enumerate(graph.get("uncertainty", [])):
            name = "uncertainty[" + str(index) + "]"
            if not isinstance(record, (str, dict)):
                err("uncertainty_record", name, "Use an explicit description or a structured uncertainty record.")
            elif isinstance(record, dict) and ("evidence" in record or record.get("kind") == "source_conflict"):
                evidence_check(record, name)
    stats["auxiliary_evidence"] = stats["evidence"] - stats["node_edge_evidence"]
    if not node_by_id:
        err("empty_graph", "nodes", "No substantive nodes were extracted.")
    safe_edges = graph["edges"] if isinstance(graph.get("edges"), list) else []
    represented = {ev.get("source_id") for item in list(node_by_id.values()) + safe_edges
                   if isinstance(item, dict) and isinstance(item.get("evidence"), list)
                   for ev in item["evidence"] if isinstance(ev, dict) and isinstance(ev.get("source_id"), str)}
    missing_sources = sorted(s for s in source_ids - represented if isinstance(s, str))
    if missing_sources:
        warn("unrepresented_sources", "graph", "No node or edge evidence represents corpus sources: " + ", ".join(missing_sources))
    from claim_validation import audit_claims
    quantitative = audit_claims(corpus, graph, strict=True)
    errors.extend(quantitative.get("errors", []))
    warnings.extend(quantitative.get("warnings", []))
    return {"schema_version": "1.2", "valid": not errors, "errors": errors,
            "warnings": warnings, "stats": stats,
            "field_validation": quantitative,
            "scientific_status": "requires_current_semantic_review",
            "source_coverage": {"corpus_sources": sorted(s for s in source_ids if isinstance(s, str)),
                                "represented_sources": sorted(s for s in represented if isinstance(s, str)),
                                "missing_sources": missing_sources},
            "verified_scope": "Structural consistency and source quote anchoring only.",
            "requires_reading_review": ["Relation entailment, direction, attribution and negation.",
                                        "Alias identity, source independence, experimental conditions and quantitative units.",
                                        "Coverage of requested entities and queries; an anchored quote can still be irrelevant."]}


def validate(args):
    result = audit_graph(read_json(args.corpus), read_json(args.graph))
    result["structural_and_field_valid"] = result["valid"]
    result["scientific_ready"] = False
    if not getattr(args, "structural_only", False):
        from scientific_gate import assess_review
        reviewed = assess_review(args.corpus, args.graph, getattr(args, "review_ledger", None))
        result["review"] = reviewed
        current = reviewed.get("valid_ledger") and reviewed.get("review_binding", {}).get("verified")
        if not current:
            result["errors"].append({"code": "scientific_review_missing_or_stale", "item": "review_ledger",
                                     "detail": "A current input-bound review is required; use --structural-only only for an explicitly unreviewed draft."})
            result["valid"] = False
            result["scientific_status"] = "unreviewed_or_invalidated"
        else:
            approved = {row["edge_id"] for row in reviewed.get("semantic_review", {}).get("records", []) if row.get("decision") == "accepted"}
            required = {e["id"] for e in read_json(args.graph).get("edges", []) if e.get("epistemic_status") in {"direct", "reported", "negated"}}
            missing = sorted(required - approved)
            result["unreviewed_factual_edge_ids"] = missing
            if missing:
                result["valid"] = False
                result["errors"].append({"code":"unreviewed_factual_assertions", "item":"edges", "detail":"Factual graph assertions require current accepted review: " + ", ".join(missing)})
            result["scientific_ready"] = result["valid"] and not missing
            result["scientific_status"] = "current_agent_review_with_limits" if result["scientific_ready"] else "incomplete_factual_review"
    else:
        result["scientific_status"] = "structural_only_not_approved_for_factual_answers"
    write_json(args.output, result)
    print(json.dumps({"valid": result["valid"], "errors": len(result["errors"]),
                      "warnings": len(result["warnings"]), "stats": result["stats"]}, ensure_ascii=False))
    return 0 if result["valid"] else 2


def query_graph(args):
    from query_engine import execute_queries
    from scientific_gate import factual_gate
    args.scientific_gate = factual_gate(getattr(args, "corpus", None), args.graph, getattr(args, "review_ledger", None))
    return execute_queries(args)


def export_graph(args):
    graph = read_json(args.graph)
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    write_json(output / "graph.json", graph)
    nodes, edges = graph.get("nodes", []), graph.get("edges", [])
    for name, records, fields in (
        ("nodes.csv", nodes, ["id", "label", "type", "scope", "source_ids", "aliases", "evidence"]),
        ("edges.csv", edges, ["id", "source", "target", "relation", "conditions", "epistemic_status", "evidence"]),
    ):
        extra_fields = sorted({key for item in records for key in item} - set(fields))
        fields = fields + extra_fields
        with open(output / name, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for item in records:
                # Formula-like CSV cells are escaped for safe spreadsheet viewing.
                row = {}
                for field in fields:
                    value = item.get(field, "")
                    if isinstance(value, (dict, list)):
                        value = json.dumps(value, ensure_ascii=False)
                    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
                        value = "'" + value
                    row[field] = value
                writer.writerow(row)
    namespace = "http://graphml.graphdrawing.org/xmlns"
    ET.register_namespace("", namespace)
    graphml = ET.Element("{" + namespace + "}graphml")
    for key, target in (("node_data", "node"), ("edge_data", "edge")):
        ET.SubElement(graphml, "{" + namespace + "}key", {"id": key, "for": target,
                      "attr.name": "record_json", "attr.type": "string"})
    body = ET.SubElement(graphml, "{" + namespace + "}graph", {"id": "literature", "edgedefault": "directed"})
    for node in nodes:
        el = ET.SubElement(body, "{" + namespace + "}node", {"id": node["id"]})
        ET.SubElement(el, "{" + namespace + "}data", {"key": "node_data"}).text = json.dumps(node, ensure_ascii=False)
    for edge in edges:
        el = ET.SubElement(body, "{" + namespace + "}edge", {"id": edge["id"], "source": edge["source"], "target": edge["target"]})
        ET.SubElement(el, "{" + namespace + "}data", {"key": "edge_data"}).text = json.dumps(edge, ensure_ascii=False)
    ET.ElementTree(graphml).write(output / "graph.graphml", encoding="utf-8", xml_declaration=True)
    # The overview is a real editable vector artifact. It deliberately does not
    # attempt to resemble paper figures or claim pixel-level source comparison.
    shown_nodes = nodes[:48]
    shown_ids = {n["id"] for n in shown_nodes}
    shown_edges = [e for e in edges if e["source"] in shown_ids and e["target"] in shown_ids][:120]
    count = len(shown_nodes)
    box_width, box_height, gap = 192, 76, 24
    dense = count > 16
    radius_x, radius_y = (410.0, 260.0) if dense else (410.0, 410.0)
    unit_positions = [(math.cos(2 * math.pi * i / max(count, 1) - math.pi / 2),
                       math.sin(2 * math.pi * i / max(count, 1) - math.pi / 2))
                      for i in range(count)]
    # Every pair must separate on at least one axis by the box size + gap.
    # Compute the required scale rather than assuming a fixed circumference;
    # this also works at the ellipse's top/bottom where boxes are widest.
    scale = 1.0
    for i, (ux, uy) in enumerate(unit_positions):
        for vx, vy in unit_positions[i + 1:]:
            dx, dy = abs(radius_x * (ux - vx)), abs(radius_y * (uy - vy))
            need_x = (box_width + gap) / dx if dx > 1e-9 else float("inf")
            need_y = (box_height + gap) / dy if dy > 1e-9 else float("inf")
            scale = max(scale, min(need_x, need_y))
    radius_x, radius_y = radius_x * scale, radius_y * scale
    width = math.ceil(max(1500, 2 * radius_x + box_width + 120))
    height = math.ceil(max(1200, 2 * radius_y + box_height + 240))
    center_x, center_y = width / 2, (height - 20) / 2
    positions = {}
    for index, node in enumerate(shown_nodes):
        ux, uy = unit_positions[index]
        positions[node["id"]] = (center_x + (radius_x * ux if count > 1 else 0),
                                  center_y + (radius_y * uy if count > 1 else 0))
    esc = lambda value: html.escape(str(value), quote=True)
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
           '<defs><marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0 0 L8 4 L0 8 Z" fill="#64748b"/></marker></defs>',
           '<rect width="100%" height="100%" fill="#f8fafc"/>',
           '<g font-family="Arial, sans-serif"><text x="40" y="45" font-size="25" fill="#0f172a">Evidence-bound literature graph</text>',
           f'<text x="40" y="75" font-size="15" fill="#475569">Overview: {len(shown_nodes)}/{len(nodes)} nodes, {len(shown_edges)}/{len(edges)} edges. Full records and evidence are in JSON / GraphML.</text>']
    for edge in shown_edges:
        x1, y1 = positions[edge["source"]]
        x2, y2 = positions[edge["target"]]
        dx, dy = x2 - x1, y2 - y1
        start_t = 1 / max(abs(dx) / (box_width / 2 + 2), abs(dy) / (box_height / 2 + 2), 1e-9)
        end_t = 1 / max(abs(dx) / (box_width / 2 + 6), abs(dy) / (box_height / 2 + 6), 1e-9)
        ax, ay, bx, by = x1 + dx * start_t, y1 + dy * start_t, x2 - dx * end_t, y2 - dy * end_t
        dash = ' stroke-dasharray="7 5"' if edge.get("epistemic_status") in {"inferred", "uncertain", "negated"} else ""
        tooltip = json.dumps(edge, ensure_ascii=False)
        edge_label = "" if dense else f'<text x="{(ax+bx)/2:.1f}" y="{(ay+by)/2:.1f}" text-anchor="middle" font-size="12" fill="#475569" stroke="#f8fafc" stroke-width="3" paint-order="stroke">{esc(edge.get("relation", ""))}</text>'
        svg.append(f'<g class="edge"><title>{esc(tooltip)}</title><line x1="{ax:.1f}" y1="{ay:.1f}" x2="{bx:.1f}" y2="{by:.1f}" stroke="#94a3b8" stroke-width="1.5" marker-end="url(#arrow)"{dash}/>{edge_label}</g>')
    colors = {"concept": "#dbeafe", "instance": "#fef3c7"}
    for node in shown_nodes:
        x, y = positions[node["id"]]
        label = str(node.get("label", node["id"]))
        words = [label[i:i+23] for i in range(0, min(len(label), 69), 23)] or [""]
        tooltip = json.dumps(node, ensure_ascii=False)
        svg.append(f'<g id="{esc(node["id"])}"><title>{esc(tooltip)}</title><rect x="{x-96:.1f}" y="{y-38:.1f}" width="192" height="76" rx="12" fill="{colors.get(node.get("scope"), "#e2e8f0")}" stroke="#64748b"/>')
        for line, word in enumerate(words):
            svg.append(f'<text x="{x:.1f}" y="{y-15+line*16:.1f}" text-anchor="middle" font-size="13" fill="#0f172a">{esc(word)}</text>')
        svg.append(f'<text x="{x:.1f}" y="{y+31:.1f}" text-anchor="middle" font-size="10" fill="#64748b">{esc(node.get("type", ""))}</text></g>')
    if dense:
        svg.append(f'<text x="40" y="{height-85}" font-size="14" fill="#475569">Dense overview: hover an edge for its predicate, conditions and evidence; complete records remain in CSV / GraphML.</text>')
    svg.extend([f'<text x="40" y="{height-60}" font-size="14" fill="#475569">Blue: general concept. Amber: paper-specific instance. Dashed: inferred, uncertain or negated relation.</text>',
                f'<text x="40" y="{height-35}" font-size="14" fill="#475569">Hover records for source quotes. This is a derived graph visualization, not an original paper figure.</text>', '</g></svg>'])
    (output / "graph.svg").write_text("\n".join(svg), encoding="utf-8")
    summary = {"artifacts": ["graph.json", "nodes.csv", "edges.csv", "graph.graphml", "graph.svg"],
               "nodes": len(nodes), "edges": len(edges),
               "preview": {"nodes_shown": len(shown_nodes), "edges_shown": len(shown_edges),
                           "width": width, "height": height, "edge_labels": "tooltip" if dense else "visible",
                           "note": "Editable SVG; render to PNG/PDF using an available renderer before final visual inspection."}}
    write_json(output / "export-summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("index", help="Index actual JSON, JATS XML, Markdown or text; no semantic extraction.")
    cmd.add_argument("--input", required=True, help="Material directory or a single file.")
    cmd.add_argument("--output", required=True)
    cmd.set_defaults(function=index_material)
    cmd = sub.add_parser("validate", help="Check graph structure and source quote anchors; not semantic truth.")
    cmd.add_argument("--corpus", required=True)
    cmd.add_argument("--graph", required=True)
    cmd.add_argument("--output", required=True)
    cmd.add_argument("--review-ledger", help="Current input-bound scientific review; required unless --structural-only.")
    cmd.add_argument("--structural-only", action="store_true", help="Check an unreviewed draft; never indicates scientific approval.")
    cmd.set_defaults(function=validate)
    cmd = sub.add_parser("query", help="Execute nodes, relations, neighbors and bounded path queries.",
                         description="Input: a JSON list, or {queries:[...]}. Each query has id and type. "
                         "nodes uses filters:{label,type,scope,source_id}; label matches substrings. "
                         "relations uses source,target,relation; neighbors uses node (or source) and direction=in|out|both; "
                         "path uses source,target,max_hops,directed,max_paths,max_expansions. Node selectors match exact ID,label or alias; "
                         "ambiguous names return candidates, never combined answers. Scoped selectors use {label,type,source_id}. "
                         "Optional relation,source_id,epistemic_status,conditions filter edges. Case-insensitive fallback requires case_insensitive=true. "
                         "Unknown query fields are errors. include_uncertain=true exposes "
                         "qualified inferred/uncertain edges; default excludes them. Negated edges never count as positive answers.")
    cmd.add_argument("--graph", required=True)
    cmd.add_argument("--queries", required=True)
    cmd.add_argument("--output", required=True)
    cmd.add_argument("--corpus", help="Source corpus for bound field checks.")
    cmd.add_argument("--review-ledger", help="Current input-bound review required for factual answers.")
    cmd.set_defaults(function=query_graph)
    cmd = sub.add_parser("export", help="Write JSON, CSV, GraphML and editable SVG.")
    cmd.add_argument("--graph", required=True)
    cmd.add_argument("--output-dir", required=True)
    cmd.set_defaults(function=export_graph)
    args = parser.parse_args(argv)
    try:
        return args.function(args)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        print("kg.py: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
