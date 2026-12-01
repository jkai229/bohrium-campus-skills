# 校验协议 (verification-protocol)

## 1. 锚点校验 (机器可判)

每次生成 evidence_index.jsonl 后立即执行:

```bash
python3 <SKILL>/scripts/validate_anchors.py \
  /app/work/evidence_index.jsonl /app/work/pages.txt \
  --report /app/work/anchor_report.json
```

处理规则:

| 校验结果 | 处置 |
|---|---|
| verified | 保持 reported, 锚点可信 |
| verified_fuzzy | 检查 matched 片段是否为同一表述 (换行/连字符差异), 是则保留, 否则按 not_found 处理 |
| page_mismatch | 页码 ±1 偏差: 把锚点改为 suggested_page, 再复核段落号 |
| wrong_page | 引文在其他页: 改为 suggested_page, 重查段落号 |
| not_found | 不得保留该断言为 reported: 降级为 uncertain, 或删去断言并在 uncertainty 记录; 引文必须重新从 pages.txt 复制 |

目标: 提交前 anchor_report.json 中 not_found = 0 或全部已降级处理。

## 2. 内容自检清单 (提交前逐条过)

- [ ] 每章标题与顺序与论文原文一致 (对照证据包章节索引)。
- [ ] 每个数值断言都有 quote + 锚点, 数值与单位与 quote 一致。
- [ ] 卡片覆盖: 研究问题、数据、方法、主要发现、结论、限制六要素。
- [ ] 术语缩写首次出现有全称与出处。
- [ ] 知识点无重复条目 (同义已合并), 无自相矛盾未标注的条目。
- [ ] 未报告/不确定/冲突清单非空且逐条有原因。
- [ ] 摘要内容未被当作章节结论引用。
- [ ] 引文逐字 (对照 pages.txt), 无转述冒充引文。
- [ ] 材料有多份时锚点带来源前缀。
- [ ] result.json 含 case.json 全部 output_contract 字段 + case_id + status + sources + uncertainty + changes。
- [ ] 状态词使用正确 (reported 只用于有引文+锚点的断言)。
- [ ] 无编造数字、无猜测页码。

## 3. 矛盾处理 (conflicting)

1. 原文两处数值/表述矛盾: 两处都记录, 各带锚点与引文, status=conflicting, 并注明"以哪处为准无法判断"或"疑似笔误 (依据: …)"。
2. 摘要与正文矛盾: 以正文为准记录, 矛盾在 uncertainty 中登记。
3. 图与文字矛盾: 文字为准, 图中数值记 uncertain (文本层读图不可靠)。

## 4. 部分完成 (partial) 的收尾标准

即使超时/超请求预算, 也必须:

1. 把已完成的产物写入 /app/output。
2. result.json 状态 = partial, status_detail 写明: 已完成哪些章节/字段、缺哪些、为什么缺、人工可从哪里接手。
3. 已写入但未校验的断言全部降级为 uncertain 或在 evidence_index 中标注 unverified。
