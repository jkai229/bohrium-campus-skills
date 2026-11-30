# 拆解、证据与质量检查规则（decomposition-rules）

这是「拆得细 / 对得上 / 追得回 / 读得懂」的判定依据，也是 `validate_assertions.py` 的
规则来源。所有判定要**可复现**：给出判据，不凭感觉。

## 1. 断言粒度判据（拆得细）

一条合法断言必须同时满足：

1. **单一主谓宾**：只含一个 `subject`、一个 `predicate`（一个受控关系）、一个 `object`。
2. **可独立判定真假**：脱离段落后仍是一个完整的、可被证伪/证实的命题。
3. **方向明确**：`subject` 与 `object` 不可互换（见 relation-vocabulary §3）。
4. **限定外置**：量化、时间、人群、剂量、物种等限定写入 `scope`/`condition`，不写进
   `assertion` 正文主谓宾。

**拆句规则**：

| 连接结构 | 处置 |
|---|---|
| 并列（and/or/且/以及/；） | 拆成多条断言 |
| 转折（but/however/但/然而） | 拆成两条，方向/极性分别标注 |
| 因果（because/therefore/从而/因此） | 原因与结果各一条，用 `causes`/`contributes_to` 连接，不可混为一条 |
| 举例（e.g./如/例如） | 例子不单独成断言，除非题目要求覆盖 |
| 引用他人工作（Previous work shows…） | 标 `inferred` 或归入 background，主体需注明是「他人报告」 |

**过宽判定（over_broad）**：若断言把「某条件下的结论」说成「普遍结论」，`quality.over_broad=true`，
并把条件补回 `condition`/`scope`。

## 2. 证据最小充分性判据（对得上）

- `quote` = 去掉它则断言无法判定、加上它即足够的**最短连续**原文片段。
- 数字、单位、方向词、显著性（p 值、置信区间）必须逐字照抄。
- 直接证据 `direct`：原文直接陈述该主谓宾。
- 间接证据 `inferred`：需要跨句/跨段拼接或推理；必须在 `confidence.basis` 写明推理链。
- 找不到支撑片段：不写 `verified`，降为 `uncertain` 或 `not_reported`。

## 3. 来源与追溯（追得回）

- 每条断言必须带 `source`（论文级元数据）与 `evidence`（片段级定位）。
- `assertion_id → evidence_id → source_id` 构成可回溯链；`nanopub_uri` 导出后回填。
- 多篇材料时，每条断言只能归属一个 `source`；同一结论在多个来源出现则分别建断言。

## 4. 去重与合并

- 主体+关系+客体语义等价（同义/缩写归并后）→ 同一条；保留证据最强的一条为主，
  其余 `dup_of` 指向主断言，证据并入主断言 `evidence`。
- 抽象 vs 正文：正文结论更具体，作为主断言；摘要作为次要证据。

## 5. 质量检查项（validate_assertions.py 机判）

| 检查 | 触发 | 处置 |
|---|---|---|
| 缺字段 | 必填字段缺失/null | 报错，补全 |
| 关系非法 | `predicate.relation` 不在词表 | 报错，归一化 |
| 锚点不存在 | `evidence.quote` 在 pages.txt 找不到 | 报错或降级 `uncertain` |
| 页码错误 | 页码越界或与 quote 所在页不符 | 报错，改页码 |
| 证据不足 | 全部 `inferred` 且无 `direct` | 状态须为 `inferred`/`uncertain` |
| 方向颠倒 | 主体客体互换后与原文矛盾 | 报错，修正方向 |
| 疑似重复 | 归一化后 (s,r,o) 相同 | 报告，交模型去重 |

## 6. 诚实边界

任何「机器判不了」的项（语义等价、方向、过宽）都在 `quality` 字段显式标记，由模型按
本文规则裁定并写入 `confidence.basis`；不伪装成脚本已自动通过。
