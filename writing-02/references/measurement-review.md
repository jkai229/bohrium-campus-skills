# 将数据源与完整文稿逐处对应

先读任务给出的原始表或材料。记录物理量、样品/条件、统计量和数据源，确定一组真正可比的测量。特别留意摘要和图注中重复出现的测量，以及表中由列标题指定单位的数字。原材料是富文本时，在赛事工作目录生成保留表头/单元格关系的文本快照，并记录原文件、页码或单元格位置。

以下例子仅演示接口。资料表写有 `Specimen F, conductance: 6.0 mS.`，改稿在结果段写 `Specimen F had a conductance of 6.0 S.`。两个数值的数字部分相同，而后者大了 1,000 倍。把实际文本片段和其中完整的测量串填入映射，另存为 `/app/work/mapping.json`。

```json
{
  "facts": [
    {
      "id": "specimen-F-conductance",
      "source": {"quote": "Specimen F, conductance: 6.0 mS.", "value": "6.0 mS"},
      "mentions": [
        {"quote": "Specimen F had a conductance of 6.0 S.", "value": "6.0 S"}
      ]
    }
  ]
}
```

```sh
python3 /skills/weekly-skill/scripts/check_measurements.py /app/work/authoritative.txt /app/work/polished/revised.txt /app/work/mapping.json > /app/work/source-audit.json
```

`quote` 取自对应文件的一行，可为整句或足以定位的连续片段。遇到重复文本时给定位对象加 `"line":7`（行号从 1 开始）。同一测量引用多次，在 `mentions` 中分别列出。单位必须包含完整的分母与幂次。在不同物理量之间仅凭数值相近建立映射会误导编辑。

对每个有差异的条目，回到实际位置核查。任务允许修订且指定来源能裁决时，修改稿件并把修改说明连到来源；遇到确实等价的单位换算，确认目标体例与有效数字；定位失败、单位不熟悉或数据源不能裁决时记录作者问题。更新稿件后重新核对。输出反映映射中列出的测量，不能据此宣称所有数据均已核实。

天文测量中，1 mag 等于 1000 mmag，1 arcsec 等于 1000 mas。换算保留正负号。例如，−0.025 mag 与 −25 mmag 应标为等价；将 −0.025 mag 写成 −0.025 mmag 则改变了星等差。输出中的 `equivalent_unit_conversion` 和 `equivalent_conversion_review` 表示量值等价，可以按目标期刊的体例保留。整数末尾的零可能表示不同的精度；要明确三位有效数字，可写作 `3.50 × 10³ mas`。从星等差推导通量比时须用星等定义；面亮度涉及单位角面积时，另行核对其对数定义。
