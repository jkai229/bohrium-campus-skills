# 最小调用示例 (EXAMPLE — 示意输出, 非任何案例的答案)

> 本节为接口演示。所有内容均为人工构造的示意输入/输出, 与正式案例无关。
> 运行时请以 /input/case.json、/input/task.md 与实际材料为准。

## 1. 示意输入

`/input/case.json` (构造):

```json
{
  "case_id": "demo-0001",
  "material": "/input/demo-paper.pdf",
  "output_contract": {
    "summary": "string",
    "key_points": "list",
    "fields": "list"
  }
}
```

`/input/task.md` (构造): "阅读给定论文, 输出结构化笔记: 章节对齐的总结 (summary)、关键知识点 (key_points)、并抽取指定字段 (fields: 研究问题、数据、方法、主要发现、局限)。"

## 2. 调用流程 (真实命令)

```bash
# 0. 读 /input/case.json 与 task.md (1 次模型请求)
# 1. 提取 + 构建证据包 (脚本, 不计模型请求)
python3 /skills/weekly-skill/scripts/build_manifest.py /input/demo-paper.pdf /app/work
# 2. 分块读 /app/work/evidence*.md 与 manifest.json (≤6 次)
# 3. 按模板撰写 /app/work/paper_card.md、chapter_summaries.md、
#    knowledge_points.md、evidence_index.jsonl (≤25 次)
# 4. 校验锚点 (脚本)
python3 /skills/weekly-skill/scripts/validate_anchors.py \
  /app/work/evidence_index.jsonl /app/work/pages.txt \
  --report /app/work/anchor_report.json
# 5. 组装 /app/output/result.json, 复制全部产物到 /app/output
```

## 3. 示意输出 (构造; 仅演示字段与锚点格式)

`evidence_index.jsonl` 一行 (构造):

```json
{"claim_id":"c01","kind":"finding","text":"体系在 300 K 下的平衡晶格常数为 3.615 Å",
 "quote":"the equilibrium lattice constant is 3.615 Å at 300 K",
 "page":3,"para":7,"section":"Results","status":"reported"}
```

`anchor_report.json` (构造):

```json
{"total": 1, "results": [
  {"claim_id": "c01", "page": 3, "status": "verified", "score": 1.0}]}
```

`result.json` 片段 (构造; 完整信封见 assets/result_json_template.json):

```json
{
  "case_id": "demo-0001",
  "status": "partial",
  "status_detail": "演示: 全部章节已写, 尚未人工复核",
  "contract": {"summary": "…", "key_points": ["…"], "fields": ["…"]},
  "sources": [{"path": "/input/demo-paper.pdf", "pages": 8,
               "extraction": "pdftotext-layout", "warning": null}],
  "uncertainty": ["演示: 无"],
  "changes": [{"at": "2026-11-26T00:00:00Z", "what": "演示初始版本"}]
}
```
