#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""export_trig.py — 把断言记录导出为 Nanopublication TriG（四图模型）。

用法:
  python3 export_trig.py <assertions.jsonl|.json> <out.trig> \
      --vocab <relation_vocab.json> [--base <uri-base>]

输出: 每条断言一个 nanopub（Head/Assertion/Provenance/PublicationInfo 四个命名图）。
本脚本只做本地结构化导出，不做签名/发布；URI 为本地占位 (base 默认
http://example.org/nanopub/)，正式发布后需替换为 Trusty URI（见 references/nanopub-model.md）。

仅依赖 Python 标准库。
"""
import argparse
import datetime
import json
import os
import re
import sys

PREFIXES = """@prefix this: <{base}{rid}/> .
@prefix sub: <{base}{rid}#> .
@prefix np: <http://www.nanopub.org/nschema#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix npx: <http://purl.org/nanopub/x/> .
"""


def log(msg):
    print(msg, file=sys.stderr)


def esc(s):
    if s is None:
        return None
    return (str(s).replace("\\", "\\\\").replace('"', '\\"')
            .replace("\n", " ").replace("\r", " "))


def source_iri(src):
    ident = (src or {}).get("identifier") or ""
    doi = (src or {}).get("doi")
    arxiv = (src or {}).get("arxiv_id")
    if doi:
        return "https://doi.org/" + str(doi).strip()
    if arxiv:
        return "https://arxiv.org/abs/" + str(arxiv).strip()
    if ident and ident.lower().startswith(("http://", "https://")):
        return ident
    if ident:
        return "npx:source-" + re.sub(r"[^A-Za-z0-9_-]+", "-", ident)[:40]
    return "npx:source-unidentified"


def render(rec, vocab_rel_iri, base, now):
    rid = rec.get("assertion_id", "A000")
    rid_safe = re.sub(r"[^A-Za-z0-9_-]+", "-", rid)
    pred = rec.get("predicate", {}) or {}
    rel = pred.get("relation", "has_property")
    rel_iri = pred.get("iri") or vocab_rel_iri.get(rel, "http://purl.org/nanopub/x/has_property")
    subj = (rec.get("subject", {}) or {}).get("text", "")
    obj = (rec.get("object", {}) or {}).get("text", "")
    polarity = rec.get("polarity", "positive")
    condition = rec.get("condition")
    scope = rec.get("scope")
    src = rec.get("source", {}) or {}

    head = PREFIXES.format(base=base, rid=rid_safe)
    head += "sub:Head {\n"
    head += "  this: a np:Nanopublication ;\n"
    head += "    np:hasAssertion sub:assertion ;\n"
    head += "    np:hasProvenance sub:provenance ;\n"
    head += "    np:hasPublicationInfo sub:pubinfo .\n"
    head += "}\n\n"

    assertion = "sub:assertion {\n"
    assertion += "  sub:subject <%s> sub:object .\n" % rel_iri
    assertion += '  sub:subject rdfs:label "%s" .\n' % esc(subj)
    assertion += '  sub:object rdfs:label "%s" .\n' % esc(obj)
    assertion += '  sub:assertion npx:polarity "%s" .\n' % esc(polarity)
    if condition:
        assertion += '  sub:assertion npx:condition "%s" .\n' % esc(condition)
    if scope:
        assertion += '  sub:assertion npx:scope "%s" .\n' % esc(scope)
    assertion += "}\n\n"

    prov = "sub:provenance {\n"
    evs = rec.get("evidence", []) or []
    for i, ev in enumerate(evs):
        ename = "evidence%d" % (i + 1) if len(evs) > 1 else "evidence"
        prov += "  sub:assertion prov:wasDerivedFrom sub:%s .\n" % ename
    for i, ev in enumerate(evs):
        ename = "evidence%d" % (i + 1) if len(evs) > 1 else "evidence"
        prov += "  sub:%s a npx:EvidenceFragment ;\n" % ename
        prov += '    npx:hasQuote "%s" ;\n' % esc(ev.get("quote", ""))
        if ev.get("page") is not None:
            prov += '    npx:page "%s"^^xsd:integer ;\n' % esc(ev.get("page"))
        if ev.get("paragraph") is not None:
            prov += '    npx:paragraph "%s"^^xsd:integer ;\n' % esc(ev.get("paragraph"))
        if ev.get("section"):
            prov += '    npx:section "%s" ;\n' % esc(ev.get("section"))
        prov += '    npx:evidenceType "%s" .\n' % esc(ev.get("relation_to_assertion", "direct"))
    prov += "  sub:assertion prov:wasAttributedTo <%s> .\n" % source_iri(src)
    prov += "}\n\n"

    pub = "sub:pubinfo {\n"
    pub += '  this: dct:created "%s"^^xsd:dateTime ;\n' % now
    pub += "    dct:creator npx:extractor ;\n"
    pub += "    npx:hasNanopubType npx:assertion .\n"
    pub += "}\n"
    return head + assertion + prov + pub


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("assertions")
    ap.add_argument("out")
    ap.add_argument("--vocab", required=True)
    ap.add_argument("--base", default="http://example.org/nanopub/")
    args = ap.parse_args()

    with open(args.assertions, encoding="utf-8") as f:
        text = f.read().strip()
    if not text:
        log("错误: 断言文件为空")
        return 2
    if text[0] == "[":
        recs = json.loads(text)
    else:
        recs = [json.loads(l) for l in text.splitlines() if l.strip()]
    try:
        vocab = json.load(open(args.vocab, encoding="utf-8"))
        rel_iri = {r["key"]: r.get("iri") for r in vocab.get("relations", [])}
    except (OSError, ValueError) as e:
        log("错误: 无法读取词表: %s" % e)
        return 2

    now = datetime.datetime.now(datetime.timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ")
    base = args.base.rstrip("/") + "/"
    parts = []
    for rec in recs:
        parts.append(render(rec, rel_iri, base, now))
    trig = "\n".join(parts) + "\n"
    with open(args.out, "w", encoding="utf-8") as f:
        f.write(trig)
    log("导出 %d 个 nanopub → %s" % (len(recs), args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
