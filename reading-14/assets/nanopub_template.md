# 纳米出版物 TriG 模板（示意）

> `export_trig.py` 按此四图结构从 `assertions.json` 生成 nanopub；本模板仅作参考，运行时由脚本直接产出，不读取本文件。

四图模型：Head（链接）/ Assertion（主断言）/ Provenance（断言如何得来）/ PublicationInfo（本 nanopub 元数据）。

```trig
@prefix this: <http://example.org/nanopub/A001/> .
@prefix sub: <http://example.org/nanopub/A001#> .
@prefix np: <http://www.nanopub.org/nschema#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix npx: <http://purl.org/nanopub/x/> .

sub:Head {
  this: a np:Nanopublication ;
    np:hasAssertion sub:assertion ;
    np:hasProvenance sub:provenance ;
    np:hasPublicationInfo sub:pubinfo .
}

sub:assertion {
  # 语义三元组：主体 - 受控关系 - 客体
  sub:subject <http://purl.obolibrary.org/obo/RO_0002410> sub:object .
  sub:subject rdfs:label "X 的原文指称" .
  sub:object rdfs:label "Y 的原文指称" .
  sub:assertion npx:condition "前提条件（无则省略本行）" ;
    npx:scope "范围限定（无则省略本行）" ;
    npx:polarity "positive" .
}

sub:provenance {
  sub:assertion prov:wasDerivedFrom sub:evidence .
  sub:evidence a npx:EvidenceFragment ;
    npx:hasQuote "逐字证据片段" ;
    npx:page "3"^^xsd:integer ;
    npx:paragraph "2"^^xsd:integer ;
    npx:section "Results" .
  sub:assertion prov:wasAttributedTo <https://doi.org/10.xxxx/yyyy> .
}

sub:pubinfo {
  this: dct:created "2026-01-01T00:00:00Z"^^xsd:dateTime ;
    dct:creator <http://purl.org/nanopub/x/extractor> ;
    npx:hasNanopubType npx:assertion .
}
```
