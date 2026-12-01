# 图谱查询指南（query-guide）

解决题面「查得到、回得去」：图谱能回答真实查询，且每个节点/边都能回到论文位置与原文片段。
本技能要求**至少 3 个实际执行**的查询，由 `query_graph.py` 确定性执行并校验。

## 1. 查询规格（queries.json，模型写）

```json
[
  {
    "query_id": "Q1",
    "type": "neighbors",
    "intent": "材料 X 与哪些方法、指标相关？",
    "params": {"node": "N001"},
    "answer": "自然语言答案（须引用真实 node_id/edge_id）",
    "evidence": [{"source_id":"S1","paragraph_id":"p1","quote":"..."}]
  }
]
```

## 2. 查询类型（query_graph.py 确定性执行）

| type | params | 返回 |
|---|---|---|
| `node` | `{node}` | 节点详情 + 出入边 + 证据 |
| `neighbors` | `{node}` | 一跳邻居子图 + 证据 |
| `type` | `{type}` | 该实体类型所有节点 + 出入边 |
| `relation` | `{relation}` | 该关系所有边 + 端点节点 |
| `path` | `{from, to}` | 两节点最短路径（无向 BFS） |
| `alias` | `{name}` | 按 name/alias/规范化键匹配节点 + 对齐记录 |

`query_graph.py` 输出 `query_results.json`，每条含执行结果子图（nodes/edges/evidence）与
校验状态：

- `ok`：执行成功，answer 引用的 node_id/edge_id 全部真实存在。
- `no_result`：查询无结果（如实保留，不编造）。
- `answer_refs_unverified`：answer 引用了不存在的 ID（需修正）。

## 3. 推荐查询组合（覆盖「抽/连/对/回」四个问题）

1. **关系查询**：`neighbors` 查某个材料/方法关联哪些指标、结论（检验「连得对」）。
2. **类型查询**：`type` 列出某类实体（如全部 `metric` 或 `method`），检验覆盖完整性。
3. **对齐查询**：`alias` 查同一概念在两篇论文的写法，返回节点 + `alignments` 记录（检验「对得齐」）。
4. **路径查询**：`path` 查从方法到结论的因果/支撑链（检验「回得去」）。

## 4. 查询结果回得去

每条查询结果的 `evidence` 必须回到 `corpus.json` 的 `source_id`+`paragraph_id`+原文 quote；
answer 里引用的 node_id/edge_id 必须在图中真实存在。查询无结果时如实写「无结果」，并在
`unreported`/`uncertainty` 说明，不得编造子图。
