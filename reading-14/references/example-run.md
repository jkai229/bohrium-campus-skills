# 最小调用示例（example-run）

> 本节所有内容为**示意**，标注「示例」；不冒充正式案例结果。字段与 `field-schema.md` 一致。

## 1. 独立使用（给论文、出断言）

```bash
# 1) 解析论文 → 页文本 + 章节/图表索引 + 证据包
python3 <SKILL>/scripts/build_manifest.py paper.pdf /tmp/work

# 2) 按 SKILL.md 工作流，从 /tmp/work/evidence*.md 抽取断言，
#    逐条追加到 assertions.jsonl（每行一个断言记录，字段见 field-schema §1）

# 3) 校验断言：字段、受控关系、锚点、去重、方向
python3 <SKILL>/scripts/validate_assertions.py \
  /tmp/work/assertions.jsonl /tmp/work/pages.txt \
  --vocab <SKILL>/assets/relation_vocab.json \
  --report /tmp/work/validate_report.json

# 4) 导出 TriG 纳米出版物
python3 <SKILL>/scripts/export_trig.py \
  /tmp/work/assertions.jsonl /tmp/work/nanopubs.trig \
  --vocab <SKILL>/assets/relation_vocab.json
```

## 2. 评测环境（Harbor）

- 读 `/input/case.json` 与 `/input/task.md`；材料路径按 case.json 定位。
- 中间产物写 `/app/work`；最终结果（`result.json`、`assertions.json`、`nanopubs.trig`、
  `manifest.json` 等）写 `/app/output`。

## 3. 单条断言示意（示例）

```json
{
  "assertion_id": "S1-A001",
  "status": "verified",
  "assertion": "在乳腺癌患者中，Trastuzumab 对 HER2 阳性肿瘤表现出治疗响应。",
  "subject": {"text": "Trastuzumab", "type": "entity", "iri": null},
  "predicate": {"text": "exhibits therapeutic response against", "relation": "has_property", "iri": "http://purl.org/nanopub/x/has_property"},
  "object": {"text": "HER2-positive tumor", "type": "entity", "iri": null},
  "condition": "HER2 阳性",
  "scope": "乳腺癌患者",
  "polarity": "positive",
  "evidence": [
    {"evidence_id": "E001", "quote": "trastuzumab ... is indicated for HER2-positive breast cancer", "page": 3, "paragraph": 2, "section": "Results", "figure": null, "table": null, "relation_to_assertion": "direct", "note": null}
  ],
  "source": {"source_id": "S1", "type": "paper", "title": "示例论文", "authors": ["作者 A"], "year": 2010, "doi": null, "arxiv_id": null, "version": "v1", "venue": null, "identifier": "示例，无真实标识"},
  "confidence": {"level": "high", "basis": "原文直接陈述，证据为 direct"},
  "quality": {"over_broad": false, "evidence_sufficient": true, "subject_confused": false, "relation_direction_ok": true},
  "dup_of": null,
  "nanopub_uri": null
}
```

> 注：上面引文为占位示例，非真实论文逐字片段；真实运行必须从 pages.txt 逐字复制。

## 4. 校验报告示意（示例）

`validate_report.json` 输出各条断言的 `verified/fuzzy/page_mismatch/wrong_page/not_found`
锚点状态，以及 `relation_ok`、`dup_candidates`、`direction_warnings` 汇总；非 0 退出码
表示存在 hard error（缺字段/关系非法/锚点 not_found）。
