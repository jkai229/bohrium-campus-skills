# 输出契约与运行环境 (output-contract)

## 1. 运行环境事实 (以题面运行契约为准)

- 输入: `/input/case.json` (含 case_id、output_contract、材料路径) 与 `/input/task.md` (任务要求)。
- 工作目录: `/app/work` (中间产物)。
- 输出目录: `/app/output` (最终结果与可编辑产物)。
- 评测将本技能安装在 `/skills/weekly-skill`, 引用本技能内文件用该路径 (本地开发时用实际安装路径)。
- 预算: 每案例 64 次模型请求、900 秒、每次响应 ≤ 16384 tokens (含推理)。
- 资源限制: ≤ 50 个 UTF-8 文本文件, 单文件 ≤ 500KB, 合计 ≤ 2MB, 无符号链接。
- 平台自带工具: pdf-text-tool、pdf-render-tool、ocr-tool、scientific-python 等; 本技能脚本只用 Python 标准库 + pdftotext。

## 2. result.json 组装规则

1. 先读 `/input/case.json`, 记下 `case_id` 与 `output_contract` 的全部字段名。
2. result.json 顶层必须包含 output_contract 的**每个**字段 (字段名、类型照契约), 契约外附加标准信封字段 (见模板 `assets/result_json_template.json`)。
3. 契约字段拿不到值: 写 `null` 并在 `uncertainty` 注明原因, 不得省略字段。
4. `status`: success (全部完成且校验通过) / partial (部分完成) / failed (材料不可用或无法继续) / stuck (卡住, 说明卡点)。
5. `changes`: 追加式记录; 每次写任何产物都记一条 {at, what}。
6. 产物路径写相对 /app/output 的文件名 (如 `paper_card.md`)。

## 3. 渐进保存策略 (预算内必保)

| 里程碑 | 必须落盘的内容 |
|---|---|
| 提取完成 | pages.txt, manifest.json, evidence*.md |
| 每写完一个卡片小节 | 立即追加写 paper_card.md (不全也写) |
| 每写完一章 | 立即追加写 chapter_summaries.md |
| 知识点每条 | 立即追加写 knowledge_points.md |
| 断言每条 | 立即追加写 evidence_index.jsonl |
| 校验后 | anchor_report.json + 更新 paper_card.md 校验节 |
| 收尾 | result.json (含 status) |

900 秒内任何时刻中断, 已落盘产物都可用; 每 3~5 分钟重算一次剩余时间并决定是否进入收尾 (第 4 节)。

## 4. 预算记账 (64 请求 / 900 秒 / 16k tokens)

| 阶段 | 请求数上限 |
|---|---|
| 读 case.json + task.md | 1 |
| 提取 + manifest (脚本) | 1~2 |
| 读证据包 (每块 1 次) | ≤ 6 |
| 撰写三件套 (卡片/章节/知识点) | ≤ 25 |
| 校验 + 修复 | ≤ 8 |
| result.json + 自检 | ≤ 6 |
| 余量 (精读、修复、收尾) | ~16 |

超限信号: 剩余请求 < 10 且还有章节未写 → 停写新内容, 按 verification-protocol.md 第 4 节收尾。

## 5. 契约字段映射参考 (常见情况)

若 output_contract 字段与本文档命名不同, 一律以契约为准, 映射示例:

| 契约字段示例 | 填法 |
|---|---|
| summary / 总结 | 章节地图 + 结论摘要, 附锚点 |
| key_points / 要点 | knowledge_points 前 N 条 |
| translation / 翻译 | 按 task.md 指定段落逐字引用原文 + 译文 |
| qa / 问答 | 每答附锚点与引文 |
| extraction / 抽取 | 字段值 + 出处 (页码/段落/图表) |

## 6. 禁止事项

- 不提交预制答案、正式测试输出或白板。
- 不依赖本机个人文件、令牌、密钥; 脚本只用材料与标准库。
- 不编造模型、来源版本、运行时、预算或分数。
- 材料与题面为唯一事实依据; 标签错误时以实际文件为准。
