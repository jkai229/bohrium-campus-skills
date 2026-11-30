# 输出契约与运行环境（output-contract）

## 1. 运行环境事实（以题面运行契约为准）

- 输入：`/input/case.json`（含 case_id、output_contract、材料路径）与 `/input/task.md`。
- 工作目录：`/app/work`（中间产物）；输出目录：`/app/output`（最终结果与可编辑产物）。
- 评测将本技能安装在 `/skills/weekly-skill`；引用技能内文件用该路径（本地开发用实际安装路径）。
- 预算：每案例 64 次模型请求、900 秒、每次响应 ≤ 16384 tokens（含推理）。
- 资源限制：≤ 50 个 UTF-8 文本文件，单文件 ≤ 500KB，合计 ≤ 2MB，无符号链接。
- 平台自带：pdf-text-tool、pdf-render-tool、ocr-tool、scientific-python 等；本技能脚本只用
  Python 标准库，PDF 文字提取走平台 pdf-text-tool，不依赖 pdftotext/pdfplumber 等本地外部工具。

## 2. result.json 组装规则

1. 阶段 0 跑 `scripts/scaffold_contract.py /input/case.json /app/work`，得到 `contract.json`
   （契约字段清单）与 `result_skeleton.json`（每个契约字段 null 占位）。
2. result.json 顶层必须包含 output_contract 的**每个**字段（字段名、类型照契约），契约外
   附加标准信封字段（见 `assets/result_json_template.json`）。契约字段放**顶层**，不嵌套。
3. 契约字段拿不到值：保持 null 并在 `uncertainty` 注明原因，不得省略字段。
4. `status`：success（全部完成且校验通过）/ partial（部分完成）/ failed（材料不可用或无法继续）。
5. `changes`：追加式记录；每次写任何产物都记一条 {step, reason}。
6. 产物路径写相对 `/app/output` 的文件名。

## 3. 渐进保存策略（预算内必保）

| 里程碑 | 必须落盘的内容 |
|---|---|
| 提取完成 | `work/pages.txt`、`work/manifest.json`、`work/evidence*.md` |
| 每条断言 | 立即追加写 `output/assertions.jsonl`（不全也写） |
| 校验后 | `work/validate_report.json` + 修正断言 |
| 导出后 | `output/nanopubs.trig` |
| 收尾 | `output/result.json`（含 status） |

900 秒内任何时刻中断，已落盘产物都可用；每 3~5 分钟重算剩余时间决定是否进入收尾。

## 4. 预算记账（64 请求 / 900 秒 / 16k tokens）

| 阶段 | 请求数上限 |
|---|---|
| 读 case.json + task.md | 1 |
| 提取 + manifest（脚本） | 1~2 |
| 读证据包（每块 1 次） | ≤ 8 |
| 抽取断言（每条/每段 1 次，逐条落盘） | ≤ 30 |
| 校验 + 修复 | ≤ 8 |
| 导出 TriG + result.json + 自检 | ≤ 8 |
| 余量 | ~7 |

超限信号：剩余请求 < 10 且还有段落未抽取 → 停止新增断言，按 §5 收尾并如实标注覆盖范围。

## 5. 契约字段映射参考（常见情况）

若 output_contract 字段与本文档命名不同，一律以契约为准，映射示例：

| 契约字段示例 | 填法 |
|---|---|
| assertions / 断言 | `assertions` 数组（字段见 field-schema §1） |
| nanopub / triples / rdf | 指向 `nanopubs.trig` 或内联 |
| evidence / 证据 | 每条断言的 `evidence` 数组 |
| sources / 来源 | `sources` 数组 |
| summary / 总结 | 断言集合的按章节归组概述，附锚点 |

## 6. 禁止事项

- 不提交预制答案、正式测试输出或白板。
- 不依赖本机个人文件、令牌、密钥；脚本只用材料与标准库。
- 不编造模型、来源版本、运行时、预算或分数。
- 材料与题面为唯一事实依据；标签错误时以实际文件为准。
- 不伪造已发布 nanopub 的 Trusty URI 或外部可解析链接。

## 7. 契约字段兜底策略（契约字段名与预期不符时）

`scaffold_contract.py` 只忠实提取 case.json 里出现的字段名，**不替你改名字**。若契约字段
与 field-schema §1 的断言字段、或 §7 信封字段命名不同，按以下顺序处理：

1. **字段存在但语义不明**：读 task.md 对每个字段的描述；仍不明则按语义最接近的字段填值，
   并在 `changes` 记「字段 X 按 Y 语义回填，依据 task.md 第 … 句」。
2. **字段名不同但可映射**（如 `summary`→断言归组概述、`triples`→nanopub、`evidence`→断言
   evidence 数组）：按 output-contract.md §5 映射表回填，映射关系写进 `changes`。
3. **拿不到值**：保持 null，并在 `uncertainty` 写「字段 X：材料未提供，无法填写」。
4. **契约要求 JSON Schema / 严格类型**：按契约声明的类型回填；类型不符优先转换（数值
   字符串→数字），转换不了的写 null + uncertainty。
5. **无论如何**：result.json 顶层字段集合必须等于「契约字段 ∪ 标准信封字段」，缺一个即
   视为 incomplete（status=partial），在 `changes` 说明缺失原因。

这套兜底把「契约未知」从「模型凭空猜」降为「脚本提取 + 显式映射 + 显式缺省」，每个
决定都可回溯。
