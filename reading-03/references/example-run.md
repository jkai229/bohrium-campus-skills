# 最小调用示例 (example-run) — 标注为示例, 不是正式案例结果

以下为本地最小调用示例, 输入输出均为示意, 不冒充任何正式案例的运行结果。

## 输入 (示意)

`/input/case.json`:

```json
{
  "case_id": "demo-translation",
  "output_contract": {
    "translation": "string",
    "glossary": "object"
  },
  "material": "/input/paper.pdf"
}
```

`/input/task.md` (示意): 把论文摘要与引言翻译为中文, 术语表随译文交付。

## 执行 (示意命令序列)

```bash
mkdir -p /app/work
python3 <SKILL>/scripts/build_scaffold.py /input/paper.pdf /app/work \
  --lang-in en --lang-out zh --only "Abstract|Introduction"
# 读 /app/work/glossary_candidates.json, 写 /app/work/glossary.json 锁定译名
python3 <SKILL>/scripts/build_scaffold.py /input/paper.pdf /app/work \
  --lang-in en --lang-out zh --only "Abstract|Introduction" \
  --glossary /app/work/glossary.json
# 逐批: 读 prompts/part_01.md → 下一轮输出译文 JSON →
#   保存 /app/work/translations/batch_01.json, 同时读 part_02.md, ...
python3 <SKILL>/scripts/merge_batches.py /app/work
python3 <SKILL>/scripts/protect_formulas.py restore \
  /app/work/bilingual.json /app/work/bilingual_restored.json --strict
python3 <SKILL>/scripts/verify_translation.py \
  /app/work/bilingual_restored.json /app/output/verification.json \
  --glossary /app/work/glossary.json
python3 <SKILL>/scripts/make_bilingual_md.py \
  /app/work/bilingual_restored.json /app/output/bilingual.md \
  --glossary /app/work/glossary.json --verification /app/output/verification.json
# 填 /app/work/contract_values.json: {"translation": "<译文全文>", "glossary": {...}}
python3 <SKILL>/scripts/make_result.py --case /input/case.json \
  --contract-values /app/work/contract_values.json \
  --bilingual /app/work/bilingual_restored.json \
  --glossary /app/work/glossary.json \
  --verification /app/output/verification.json \
  --status success --status-detail "摘要与引言翻译完成, 核验通过" \
  --out /app/output/result.json
```

## 示意输出 (节选, 非正式结果)

`result.json`:

```json
{
  "case_id": "demo-translation",
  "status": "success",
  "output_contract": {
    "translation": "<摘要与引言译文全文>",
    "glossary": {"terms": [{"term": "attention", "translation": "注意力", "status": "locked"}]}
  },
  "translation_summary": {
    "segments_total": 42,
    "segments_translated": 42,
    "segments_uncertain": 1
  },
  "verification": {"segments_in_scope": 42, "failed_count": 0, "needs_review_count": 1}
}
```

## 触发边界 (示例)

- 任务要求翻译全文: 不加 --only, 用 --max-batches 控制规模。
- 任务要求术语表驱动回译检查: 先生成译文与术语表, 再按 task.md 回译对照, 差异附原文锚点。
