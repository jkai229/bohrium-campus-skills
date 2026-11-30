# 翻译协议 (translation-protocol)

## 1. 占位符保护规则

翻译前把三类内容替换为 `{vN}` 占位符 (映射存在 `_formula_map`), 译后严格回填:

| 保护对象 | 规则 | 目的 |
|---|---|---|
| 数字+单位簇 | `3.5 nm`、`5%`、`300 K`、`25°C` 整体保护 | 数字与单位不可被改坏 |
| 文献编号 | `[12]`、`[1,2]`、`[1-3]`、`(Smith et al., 2020)` | 引用标记不丢、不改 |
| 化学式 | 平写元素符号式 `CO2`/`H2O`/`Fe2O3`/`Na2SO4` (至少含一个数字), 无数字化学式 `NaCl`/`HCl`/`KOH`/`MgO` (元素符号语法判定 + 大写英文词黑名单, 不误伤 US/IF/NO/CHINA), Unicode 上下标式 `CO₂`/`SO₄²⁻`, ASCII/LaTeX 上下标写法 `CO_2`/`H$_2$O`/`SO_4^{2-}`/`^{14}C`/`x^2` | 原样保留 (含上下标), 不译写 (不改成"二氧化碳"), 不丢下标 |
| 公式/符号 | 显示公式、LaTeX 命令、上下标、希腊字母、数学字母数字符号 (𝑂, 𝑁, 𝑑)、运算符 (± × ≤ ∑ …) | 公式原样保留 |

- 占位符对模型是**不透明 token**: 模型只能翻译周围文字, 不能进入 token 内部。
- 回填用 `restore --strict`: 任一占位符缺失或重复 → 拒绝回填 (exit≠0),
  重新翻译该段; 模型自造的 `{vN}` → 拒绝回填并报告。
- 段类型 `verbatim` (独立编号公式) 不翻译、原样保留。

## 2. 术语锁定协议

1. 脚手架生成 `glossary_candidates.json` (频次候选: 缩写/短语/高频词/中文 n-gram,
   以及「全称-缩写」配对如 recurrent neural networks (RNN), 全称与缩写须同步锁定)。
2. Agent 逐个确定译名写 `glossary.json` (模板见 assets/glossary_template.json):
   - 每术语一个译名, `status: "locked"`; 拿不准的领域术语译名留空并标 `needs_review`, 不硬译;
   - 已知常见错译写入 `forbidden_variants`;
   - 关键/易混术语补 `note` (译法依据) 与可选 `context` (原文语境句),
     两者随该术语写进对应批次提示词, 并汇总进 result.json 的 `translation_notes`。
3. 用 `--glossary` 重跑脚手架: 锁定术语表嵌入每个批次提示词,
   **只列出本批原文实际出现的术语** (全表在 glossary.json), 省 token 少干扰。
4. 译后核验脚本检查:
   - 锁定译名在译文中出现次数 (0 次 → `term_translation_not_found`);
   - 出现次数不足 (`term_partial_coverage`);
   - 禁用译名出现 (`forbidden_variant`): 英文词边界判定 → **failed**;
     中文子串匹配置信度低 → **needs_review** 交人工复核, 不强制改写。
5. 术语在标题/摘要/正文/图注/结论必须同一译名; 术语表未收录的词也要全篇一致,
   发现不一致时人工复核后统一。

## 3. 批次协议

- 每个 `prompts/part_NN.md` 自包含: 规则 + 本批相关锁定术语表 + 本批受保护原文。
- Agent 读一批 → 下一轮回复输出译文 JSON → 保存到 `translations/batch_NN.json`;
  同一轮顺手读取下一批文件 (省往返)。
- 译文 JSON 格式: `{"<seg_id>": "<译文>", ...}`, 可选 `"_status": {"<seg_id>": "translated|uncertain"}`。
- 段号与原文一一对应: 不加段、不漏段、不合并、不拆段。
- 每批内段数 ≤ 20, 受保护原文总长 ≤ batch-chars (默认 3200 字符), 保证单轮 16k tokens 内可完成。
- 批次超过 38 个时 summary.md 会警告: 重跑加 `--max-batches 38` 或加大 `--batch-chars`。

## 4. 译文质量规则 (写入每个批次提示词)

1. `{vN}` 原样保留: 不增、不减、不改。
2. 术语用锁定译名; 未收录术语按学科惯例, 全篇一致。
3. 否定、限定 (only/except/unless/不超过/至少/唯一等)、因果与让步关系不丢失、不反转。
4. 数字与原文一致, 不做单位换算。
5. 译不准处标 `〔待核:原因〕`, 不猜测掩盖。

## 5. 核验语义 (verify_translation.py)

| 级别 | 项 | 处置 |
|---|---|---|
| failed | missing_translation (漏段)、leftover_placeholder (自造 token)、forbidden_variant (禁用译名, **英文词边界命中**)、missing_citation (文献编号丢失)、missing_number (独立数字缺失, uncertain 段降级)、not_translated (译文与原文完全相同) | 必须修复后重跑 |
| needs_review | near_copy (与原文相似度>0.85, 疑似未完整翻译)、wrong_language (目标语言汉字占比异常)、repeated_target (连续 4 段译文相同)、forbidden_variant (**中文子串命中**, 需人工复核)、term 未出现/次数不齐、unit/greek/math 缺失、negation/scope 标记缺失、〔待核〕标记 | 复核后**如实保留**进 uncertainty, 不硬改 |

防误报约定 (机器只判高置信项):

- **词内数字不强制保留**: CO2/H2O/S4 等标识符内的数字翻译后字形可变, 不检查;
  独立数字 (28.4 / 3.5) 仍必须一致。
  (CO2/H2O 等化学式已由占位符保护、原样回填, 不依赖这项检查;
  豁免只影响未保护的字母数字词, 如 B2B、3D。)
- **公式/符号密集段豁免**: 字母占比 < 55% 的段不查 not_translated/near_copy/wrong_language,
  数学符号多时汉字占比天然低、技术词保留导致相似度高。
- **单位允许中文等价**: m→米、s→秒、eV→电子伏 等不算缺失 (UNIT_ZH 映射)。
- **时间义连词不计**: "while training"、"since 2018" 不作让步/因果标记;
  "No. 5" 不作否定词; "if" 在数学语境 (当…时) 不作条件标记。
- **双栏拆列保守化**: 同行拆列支持行占比 ≥30%、右列文字占比 ≥70% 才拆;
  左列碎片化 (中位行长 <12) 或右列近空 → 回退单栏, 宁可不拆也不拆错。

退出码 0=无 failed, 1=有 failed。needs_review 不计入失败, 但不能被静默忽略。

## 6. 标注词表 (诚实标注)

| 标记 | 含义 |
|---|---|
| `〔待核:原因〕` | 译法不确定, 需人工确认 (计数进 uncertainty) |
| `status: uncertain` | 段级不确定 (含待核标记或核验提示) |
| `skipped` + reason | 未翻译段及原因 (范围外/预算耗尽/参考文献默认不译) |
| `verbatim` | 公式等原样保留段 |
| `未报告` | 材料中不存在该信息 (不得编造) |

## 7. 语言方向

- `--lang-in` / `--lang-out` 默认 en→zh; 方向以 task.md 为准 (可能 zh→en 或回译检查)。
- 双语对照文档永远保留原文引用块, 不因方向改变。
- 回译检查类任务: 译文生成后按 task.md 要求回译并对照, 差异清单附证据, 不作自动判定。
