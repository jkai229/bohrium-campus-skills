# 最小调用示例（example-run）

> 以下全部为**合成示例**（两篇虚构材料论文），仅说明接口与完整流程，**不是**正式案例结果，
> 不冒充官方答案或测评分数。

## 输入（组织方实际会提供两篇真实论文，此处用虚构结构示意）

```text
/input/case.json          # case_id + output_contract + 材料路径
/input/task.md            # 任务说明
/input/corpus-manifest.json
/input/material.json
/input/primary-material.json
/input/secondary-material.json
```

## 调用步骤（评测环境 `<SKILL>` = `/skills/weekly-skill`）

```bash
# 0) 读任务与契约脚手架
python3 <SKILL>/scripts/scaffold_contract.py /input/case.json /app/work
# 1) 载入两篇论文语料 → 段落索引
python3 <SKILL>/scripts/load_corpus.py /input /app/work
# 2) 关系归一化脚手架（谓词短语 → 受控关系）
python3 <SKILL>/scripts/normalize_relation.py <SKILL>/assets/relation_vocab.json \
    --phrase "采用" --phrase "优于" --json
# 3) 证据定位脚手架（引文 → source_id/paragraph_id）
python3 <SKILL>/scripts/evidence_locate.py /app/work/corpus.json \
    --phrase "原文片段" --json
# 4) 模型抽取节点/边，写 /app/work/graph.json（逐条落盘）
# 5) 校验（quote 逐字、锚点、关系、方向、去重、跨篇对齐）
python3 <SKILL>/scripts/validate_graph.py /app/work/graph.json /app/work/corpus.json \
    --vocab-dir <SKILL>/assets --report /app/work/validate_report.json
# 6) 写查询并执行
python3 <SKILL>/scripts/query_graph.py /app/work/graph.json /app/work/queries.json /app/work
# 7) 导出可读图谱（JSON + SVG + 摘要）
python3 <SKILL>/scripts/export_graph.py /app/work/graph.json /app/output
# 8) 组装 result.json（以 result_skeleton.json 为底回填契约字段）
```

## 示意输出（片段，标注为示例）

`graph.json`：

```json
{
  "graph": {
    "nodes": [
      {"node_id": "N001", "type": "material", "name": "示例合金 CuNi",
       "aliases": ["Cu-Ni"], "sources": [{"evidence_id":"E001","source_id":"S1",
       "paragraph_id":"p2","quote":"示例合金 CuNi 由等摩尔 Cu 与 Ni 制备","relation_to_node":"direct"}],
       "status": "verified"}
    ],
    "edges": [
      {"edge_id": "R001", "from": "N002", "to": "N001", "relation": "uses",
       "relation_text": "采用", "direction": "forward", "polarity": "positive",
       "evidence": [{"evidence_id":"E002","source_id":"S1","paragraph_id":"p3",
       "quote":"本研究采用分子动力学模拟","relation_to_edge":"direct"}],
       "status": "verified", "confidence": {"level": "high", "basis": "原文直接陈述"}}
    ],
    "alignments": [],
    "conflicts": [],
    "queries": [
      {"query_id": "Q1", "type": "neighbors", "intent": "示例材料关联哪些方法？",
       "params": {"node": "N001"}, "answer": "N001 关联方法 N002",
       "evidence": [{"source_id":"S1","paragraph_id":"p3","quote":"采用分子动力学模拟"}]}
    ]
  },
  "sources": [{"source_id": "S1", "type": "paper", "title": "示例论文（虚构）",
               "authors": ["示例作者"], "doi": null, "license": "CC-BY"}],
  "unreported": []
}
```

`query_results.json` 对 Q1 返回结果子图（N001、N002 及 R001）与支撑证据；`graph.svg`
在浏览器打开可看到节点按类型着色、边标关系的可读图。

## 完成标准（自检）

- validate_graph.py 退出码 0（无 error，warning 已逐条处理或说明）。
- 节点/边数量与 status 一致；每条节点/边 evidence 的 quote 逐字来自语料且锚点正确。
- 至少 3 条查询执行状态 `ok`，每条结果带证据。
- result.json 字段集合 = 契约字段 ∪ 标准信封，无缺失。
