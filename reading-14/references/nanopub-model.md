# 纳米出版物模型与词表（nanopub-model）

本节定义「断言级结构化结果」如何映射为标准 Nanopublication（四图模型）。映射由
`scripts/export_trig.py` 执行；本文件是语义说明，`assets/nanopub_template.md` 是模板。

## 1. 四图模型（W3C 社区规范，见 nanopub.org/guidelines）

一条 nanopublication 由四个命名图组成（TriG 语法）：

| 图 | 内容 | 必含约束 |
|---|---|---|
| Head | 把四图连起来 | `this: a np:Nanopublication; np:hasAssertion :assertion; np:hasProvenance :provenance; np:hasPublicationInfo :pubinfo` |
| Assertion | 主断言（领域三元组） | 至少一条语义三元组 |
| Provenance | 断言如何得来 | 至少一条引用 `:assertion` 的三元组（如 `prov:wasDerivedFrom`） |
| PublicationInfo | 本 nanopub 的元数据 | 主语必须是 nanopub URI，含 creator/created |

## 2. 词表前缀

| 前缀 | IRI | 用途 |
|---|---|---|
| `np` | `http://www.nanopub.org/nschema#` | 核心结构（Nanopublication/hasAssertion/…） |
| `prov` | `http://www.w3.org/ns/prov#` | 溯源（wasDerivedFrom/wasAttributedTo） |
| `dct` | `http://purl.org/dc/terms/` | 元数据（creator/created/title/source/isVersionOf） |
| `rdfs` | `http://www.w3.org/2000/01/rdf-schema#` | label/type |
| `xsd` | `http://www.w3.org/2001/XMLSchema#` | 数据类型 |
| `npx` | `http://purl.org/nanopub/x/` | 本扩展（EvidenceFragment/condition/scope/polarity/hasNanopubType 等） |

## 3. 断言记录 → 四图映射

- **Assertion 图**：`sub:subject <relation_iri> sub:object .` + 双方 `rdfs:label`；`condition`/
  `scope`/`polarity` 作为 `npx:` 属性挂在 `sub:assertion` 上（见模板）。
- **Provenance 图**：`sub:assertion prov:wasDerivedFrom sub:evidence`；证据片段建模为
  `npx:EvidenceFragment`，带 `npx:hasQuote/page/paragraph/section`；`prov:wasAttributedTo`
  指向论文标识符（DOI/arXiv/URL）。
- **PublicationInfo 图**：`dct:created`、`dct:creator`（抽取者，无真实 ORCID 时用
  `npx:extractor` 占位并在文档注明）、`npx:hasNanopubType npx:assertion`。

## 4. 与本赛题四问的对应

| 赛题四问 | 本模型的落点 |
|---|---|
| 拆得细 | 每条 nanopub 的 Assertion 图只含**一个**语义三元组 + condition/scope/polarity |
| 对得上 | Provenance 图 `prov:wasDerivedFrom` 指向最小证据片段（含页码/段落） |
| 追得回 | `prov:wasAttributedTo` → 论文标识符；assertion_id/evidence_id/source_id 三级链 |
| 读得懂 | TriG 是标准 RDF 序列化，可直接被 rdflib/SPARQL 解析，无需人工清洗 |

## 5. 边界与诚实

- 本 Skill 只做**从论文抽取并本地导出**，不做网络发布、签名（RSA/Trusty URI）、撤销；
  发布/签名需另接 `nanopub-java` CLI 或 `nanopub` Python 库（参考 knowledgepixels/nanopub-skill）。
- `nanopub_uri` 导出时用本地占位 URI（`http://example.org/nanopub/<id>/`）标识；正式发布
  后替换为 Trusty URI。**不得伪造已发布状态或外部可解析 URI。**
- 无稳定本体术语的关系用 `npx:` 扩展命名空间，并在 relation_vocab.json 中注明；不编造
  不存在的本体 IRI。
