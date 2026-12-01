# 输出契约与运行环境（output-contract）

## 1. 运行环境事实（以题面运行契约为准）

- 输入：`/input/case.json`（含 case_id、output_contract、材料路径）与 `/input/task.md`；
  环境清单 `environment/resources.yaml`（若提供）声明实际 `scientific-python` 解释器与工具路径。
- 材料：本案例输入是**两篇独立真实论文的 JSON 文本**（`corpus-manifest.json`、
  `material.json`、`primary-material.json`、`secondary-material.json`，可能含
  `secondary-publisher.xml`），**不是 PDF**；位置是 JATS 段落 ID，无 PDF 页码。
- 工作目录：`/app/work`；输出目录：`/app/output`。
- 评测将本技能安装在 `/skills/weekly-skill`；引用技能内文件用该路径（本地开发用实际路径）。
- **解释器**：本文所有 `python3` 指 resources.yaml 声明的 `scientific-python` 解释器，
  不假设系统 python3 的版本/路径；用 `platform_runtime.py check` 记录实际版本。
- 预算：每案例 64 次模型请求、900 秒、每次响应 ≤ 16384 tokens（含推理）。
- 资源限制：≤ 50 个 UTF-8 文本文件，单文件 ≤ 500KB，合计 ≤ 2MB，无符号链接。
- 本技能脚本只用 **Python 3.9+ 标准库**（已按 3.9 语法校验），不 pip/npm 安装；
  不依赖本地个人文件、令牌或外部服务；不解析 YAML（resources.yaml 由 Agent 按文本读）。

## 2. 工作流预算记账（64 请求 / 900 秒）

| 阶段 | 请求数上限 |
|---|---|
| 读 case.json + task.md + scaffold_contract | 1~2 |
| load_corpus（脚本，读 corpus.json 记来源与段落） | 1~2 |
| 读语料段落（按 source 分段读，每段 1 次） | ≤ 16 |
| 抽取节点/边（确定性脚手架 + 逐条落盘） | ≤ 24 |
| 跨篇对齐裁定 + 冲突记录 | ≤ 6 |
| validate_graph + 修复 | ≤ 6 |
| 写查询 + query_graph + export_graph | ≤ 4 |
| 组装 result.json + 自检 | ≤ 4 |
| 余量 | ~0 |

超限信号：剩余请求 < 8 且还有段落未覆盖 → 停止新增，按 §4 收尾并如实标注覆盖范围。

## 3. 渐进保存策略（预算内必保）

| 里程碑 | 必须落盘 |
|---|---|
| load_corpus 后 | `work/corpus.json`、`work/corpus.txt` |
| 每条节点/边 | 立即追加写 `output/graph.json`（不全也写） |
| 校验后 | `work/validate_report.json` + 修正图 |
| 查询后 | `output/query_results.json` |
| 导出后 | `output/graph.svg`、`output/graph_summary.md` |
| 收尾 | `output/result.json`（含 status） |

任何时刻中断，已落盘产物可用；每 3~5 分钟重算剩余时间决定是否收尾。

## 4. result.json 组装规则

1. 阶段 0 跑 `scaffold_contract.py /input/case.json /app/work`，得 `contract.json` 与
   `result_skeleton.json`。
2. result.json 顶层 = output_contract 的**每个**字段（照契约名，类型照契约）∪ 标准信封
   （见 `assets/result_json_template.json`）。契约字段放顶层，不嵌套。
3. `graph` 信封字段放节点/边/对齐/冲突/查询五块；`sources` 放来源元数据；`artifacts` 写
   相对 `/app/output` 的文件名。
4. 契约字段拿不到值：保持 null 并在 `uncertainty` 注明，不省略字段。
5. `status`：success（完成且校验无 error）/ partial（部分完成或仅有 warning）/ failed
   （材料不可用或无法继续）。
6. `changes`：追加式记录每次写产物/修正的 {step, reason}。

## 5. 契约字段兜底策略

`scaffold_contract.py` 只忠实提取 case.json 里出现的字段名，不替你改名。若契约字段与
本技能 schema 命名不同：

1. 读 task.md 对每个字段的描述，按语义最接近的字段回填（如 `graph`→nodes/edges、
   `triples`→edges、`entities`→nodes、`queries`→graph.queries），映射写进 `changes`。
2. 拿不到值保持 null + `uncertainty` 说明。
3. result.json 顶层字段集合必须 = 契约字段 ∪ 标准信封，缺一个即 incomplete（status=partial）。

## 6. 禁止事项

- 不提交预制答案、正式测试输出或白板。
- 不依赖本机个人文件、令牌、密钥；脚本只用材料与标准库。
- 不编造模型、来源版本、运行时、预算或分数。
- 不把 paragraph_id 当 PDF 页码；本包无页码，不得自造页面 1 称原 PDF 页。
- 材料与题面为唯一事实依据；标签与文件内容不符时以文件为准并记录差异。
- 不推断被线性化公式之外的数值；未报告与源内冲突明确保留。
