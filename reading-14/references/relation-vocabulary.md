# 关系受控词表与归一化（relation-vocabulary）

机器可读的权威表是 `assets/relation_vocab.json`；本文件说明用法与映射依据。

## 1. 为什么需要受控词表

自然语言的谓词表达高度多样（「导致/引起/诱发/induces/triggers」指向同一关系）。若直接
把原文短语当关系，下游无法跨论文比较、去重、合并，也破坏「读得懂」。因此：

- `predicate.text` 保留原文谓词短语（可追溯）；
- `predicate.relation` 归一化到受控 key（可计算）。

## 2. 归一化规则

1. 在 `alt_terms` 中做词形匹配（含中英同义），命中即归入对应 `key`。
2. 未命中的新谓词：若语义与既有 key 等价 → 归入该 key；若为全新关系 → 在结果中记为
   `predicate.relation` = 语义最接近的 key，并在 `confidence.basis` 说明「近似映射」。
   不得为新谓词临时生造 key（词表是封闭集合）。
3. 复合谓词（如「上调并激活」）→ 拆成两条断言（`increases` + 相应关系），不写进一条。

## 3. 关系方向（direction）

词表内关系有固定方向语义，抽断言时必须核对方向：

- 因果/调控/增减类：主语是「施加者」，宾语是「受影响者」；`increases` 方向是「主语使
  宾语增加」，反向写成 `decreases` 或另立断言。
- 隶属/组成类：`part_of` 主语是「部分」，宾语是「整体」；`has_part` 反向。
- 比较类：`compared_to` 主语是被比较对象，宾语是参照基准；「A 优于 B」→ subject=A,
  object=B，`scope` 写比较指标。

## 4. IRI 映射依据

- `causes`→RO:0002410、`contributes_to`→RO:0003302、`regulates`/`increases`/`decreases`→
  RO:0002211/0002213/0002212、`part_of`/`has_part`→BFO:0000050/0000051、`is_a`→rdf:type、
  `equivalent_to`→owl:equivalentClass、`derived_from`→prov:wasDerivedFrom：均为公开稳定的
  本体/词表术语。
- 其余无公认稳定术语的关系使用本扩展命名空间 `npx:`（http://purl.org/nanopub/x/），
  语义以 `label` 与 `alt_terms` 为准；这是本 Skill 自建命名空间，不宣称是标准本体。

## 5. 机器校验

`scripts/validate_assertions.py --vocab assets/relation_vocab.json` 检查每条断言的
`predicate.relation` ∈ keys、`predicate.iri` 与词表一致、`subject`/`object` 非空、
`polarity` 合法，并报告方向疑似颠倒（主体宾语互换的重复对）。
