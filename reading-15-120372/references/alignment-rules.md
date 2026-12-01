# 实体对齐规则（alignment-rules）

对齐解决题面「对得齐」：同一对象在不同论文的别名、缩写、大小写、全称与简称、同名冲突
要被正确处理——既不产生重复节点，也不把不同对象错误合并。核心原则：**默认独立，合并要有
证据；不强迫每个别名都合并。**

## 0. 确定性脚手架（align_entities.py）

对齐前先跑脚本，把「找哪些实体可能同指」变成确定性计算，模型据此裁决：

```bash
python3 <SKILL>/scripts/align_entities.py abbr <corpus.json> --json
python3 <SKILL>/scripts/align_entities.py candidates <graph.json> <corpus.json> --json
```

- `abbr`：从语料段落抽「全称 (ABBR)」/「ABBR (全称)」/「中文全称（缩写）」候选对，
  带 `source_id/paragraph_id/quote` 证据。用「向后回看实词首字母」算法对齐 ABBR 与全称，
  避免把整句误当全称。只给候选，**不自动合并**。
- `candidates`：枚举节点间候选并给建议：
  - `exact_name` / `alias_overlap` / `abbreviation` → 建议 `merged`（confidence high，仍需模型确认依据）。
  - `case_variant`（仅大小写不同，如 CO/Co）→ 建议 `unresolved`（confidence low，需额外证据）。
  - `scope_mismatch`（concept vs instance 同名）→ 建议 `distinct`（通常不合并）。

## 1. 规范化键（canonical_key）

`validate_graph.py` / `align_entities.py` 计算**大小写敏感**键（仅折叠空白）。同
`canonical_key` 只说明「写法相同」，**不代表同一对象**，仅作为去重/合并候选提示。
小写回退（`canonical_key_ci`）只用于「无精确匹配时」的候选提示，不自动合并——CO 与 Co、
基因名大小写差异、氧化态等需要显式证据。

## 2. 何时合并（decision=merged）

满足**全部**条件才合并为同一节点（`aliases` 收编，`sources` 证据合并）：

1. 指称同义且可互证：全称↔缩写（如「density functional theory ↔ DFT」）、
   大小写/连字符差异、或论文明说「X 又称 Y」。
2. 属于同一物理对象/方法/数据集/模型实例（不是仅仅用了相同通用术语）。
3. 有原文依据（缩写展开、同义说明），写入 `alignments[].basis` 与 `evidence`。

合并后保留首选名 + 别名，不新建重复节点。**大小写敏感**：仅大小写不同的名称（CO/Co）需
额外证据才可合并，不得仅凭大小写折叠自动合并。

## 3. 何时不合并（decision=distinct）或待定（decision=unresolved）

以下情况**不得**合并，写入 `alignments[].decision=distinct` 并说明原因：

1. **同名不同对象**：两篇论文的同名材料/方法可能是不同样品、模型实例、数据集或实验条件。
   相同通用术语（如「MD simulation」「XRD」「BN」）不代表同一物理对象。
2. 缩写不同义：同一缩写在不同论文指向不同全称。
3. 证据不足以判断是否同指：`decision=unresolved`，`note` 写「证据不足，暂不合并」。

## 4. 跨篇对齐记录（graph.alignments）

每条对齐记录：

```json
{
  "alignment_id": "AL001",
  "nodes": ["N001", "N002"],
  "decision": "merged | distinct",
  "basis": "合并或保持独立的依据",
  "evidence": [{"source_id","paragraph_id","quote"}],
  "note": null
}
```

`validate_graph.py` 会提示两类问题：

- `dup_candidate`：同键同 type 的不同节点疑似重复（应去重或补 alignment 记录）。
- `cross_paper_alignment_missing`：跨篇同键同 type 节点缺 alignment 记录（应明确 merged 或 distinct）。

## 5. 增量更新（新论文加入时）

本案例输入为「第一篇原论文 + 第二篇新增论文」的增量场景。处置约定：

1. **保留既有节点与编号**：第一篇已有的 node_id（N001…）不重新编号；第二篇新出现的实体
   分配新 node_id（继续顺延），不覆盖、不重排既有节点。
2. **新增**：第二篇独有的实体/关系直接追加为新的 node/edge，source_id 用第二篇的标识。
3. **合并**：第二篇与第一篇同指的对象，通过 `alignments[].decision=merged` 记录合并依据，
   不新建重复节点；aliases 收编、证据合并。
4. **冲突**：第二篇与第一篇结论/数值矛盾时，保留双方节点/边并写入 `graph.conflicts`，
   不删除任一方，不合成单一结论。
5. **导出**：`export_graph.py` 输出的 graph.json 始终含全部来源的节点/边与对齐/冲突记录，
   可被后续增量复用。

## 6. 禁止事项

- 不强迫每个别名合并；合并必须有依据。
- 不把不同论文的条件、样本、数值结果合成一个结论（跨篇「相同方法/材料」≠「同一物理样品/数据集」）。
- 只存在同篇多种文件格式（JSON/Markdown/XML）不算跨篇证据。
- 数值、单位、样本量不同时，不得因名称相同而合并数值。
