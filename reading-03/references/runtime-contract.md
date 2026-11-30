# 运行环境与输出契约 (runtime-contract)

## 1. 环境事实 (以题面运行契约为准)

- 输入: `/input/case.json` (case_id、output_contract、材料路径) 与 `/input/task.md` (任务要求)。
- 工作目录: `/app/work` (中间产物); 输出目录: `/app/output` (最终结果)。
- 评测将本技能安装在 `/skills/weekly-skill`; 技能内文件用该路径引用 (本地开发用实际路径)。
- 预算: 每案例 64 次模型请求、900 秒、每次响应 ≤ 16384 tokens (含推理)。
- 资源限制: ≤ 50 个 UTF-8 文本文件, 单文件 ≤ 500KB, 合计 ≤ 2MB, 无符号链接。
- 平台工具: pdf-text-tool (pdftotext)、pdf-render-tool、ocr-tool、scientific-python 等。
  本技能脚本只用 **Python 标准库 + pdftotext**, 不安装任何第三方包。

## 2. result.json 组装规则

1. 阶段 0 先读 `/input/case.json`, 逐字记下 `output_contract` 的**全部字段名**。
2. 阶段 5 把契约字段逐个填进 `/app/work/contract_values.json`:
   `{"<契约字段名>": <值>, ...}`; 字段名与契约逐字一致。
3. `make_result.py` 保证 result.json 顶层 `output_contract` 包含契约的**每个**字段;
   拿不到值的字段写 `null` 并记入 uncertainty, **不得省略字段**。
4. `status`: `success` (要求范围内全部翻译且核验无 failed) / `partial` (部分完成,
   skipped 已列出) / `failed` (材料不可用或无法继续) / `stuck` (卡住, 说明卡点)。
5. `changes`: 追加式记录; 每次写产物记一条 {at, what} (可写 /app/work/changes.jsonl)。
6. 产物路径写相对 /app/output 的文件名。

## 3. 契约字段映射参考 (字段名以实际契约为准)

| 契约字段示例 | 填法 |
|---|---|
| translation / 译文 | 完整译文文本或 bilingual.md 内容 (按任务要求) |
| bilingual_document / 对照文档 | bilingual.md 的路径与内容摘要 |
| glossary / 术语表 | glossary.json 内容或术语-译名列表 |
| verification_report / 核验报告 | verification.json 摘要 + failed/needs_review 列表 |
| paragraphs / 段落对齐表 | segments 的 id/页码/原文/译文 |
| 其他字段 | 按任务含义从上述产物取材; 无对应产物写 null + 原因 |

## 4. 预算记账 (64 请求 / 900 秒 / 16k tokens)

| 阶段 | 请求数上限 |
|---|---|
| 阶段 0 读题 | 1 |
| 阶段 1 脚手架 (脚本 + 读 summary) | ≤ 2 |
| 阶段 2 术语锁定 + 重规划 | ≤ 2 |
| 阶段 3 逐批翻译 (每批 ≈2 次: 读批 + 输出译文; 读下一批并入本轮) | ≤ 38 |
| 阶段 4 合并/回填/核验/修复 | ≤ 10 |
| 阶段 5 产出与组装 | ≤ 8 |
| 阶段 6 自检 | ≤ 2 |
| 余量 | ~1 |

超限信号: 剩余请求 < 8 或剩余时间 < 120 秒 → 停止翻译新批, 按第 5 节收尾。

## 5. 预算将尽收尾 (partial)

1. 未译批次不再启动; 把未译段全部并入 skipped (原因: "预算耗尽" 或 "时间耗尽")。
2. 直接跑 merge_batches → restore --strict → verify (现有批次已足够收尾)。
3. verify 的 failed 项若来不及修复, 如实写进 uncertainty 并置 status=partial。
4. 组装 result.json 并复制已有产物到 /app/output。

## 6. 渐进保存 (900 秒内任何中断产物可用)

| 里程碑 | 落盘 |
|---|---|
| 脚手架完成 | pages.txt / scaffold.json / prompts/ |
| 每译完一批 | translations/batch_NN.json (立即写, 不要攒) |
| 术语锁定 | glossary.json |
| 合并/回填/核验 | bilingual.json / bilingual_restored.json / verification.json |
| 组装 | result.json + /app/output 全部产物 |

## 7. 自检清单 (阶段 6 逐条核对)

- [ ] result.json 含 case_id、status、output_contract 全部契约字段 (无遗漏)。
- [ ] 计划内段全部有译文; skipped 段有原因说明。
- [ ] verification failed=0 (或全部如实转入 uncertainty)。
- [ ] 〔待核〕标记与 uncertainty 条目对应, 没有硬改成"通过"。
- [ ] bilingual.md 段号与 scaffold 一一对应 (无漏段、错位)。
- [ ] /app/output 下 result.json、bilingual.md、bilingual.json、glossary.json、verification.json 存在。

## 8. 禁止事项

- 不提交预制答案、正式测试输出或白板; 译文必须由本运行实际产生。
- 不依赖本机个人文件、令牌、密钥; 脚本只用材料与标准库。
- 不编造模型、来源版本、运行时、预算或分数。
- 材料与题面为唯一事实依据; 标签错误时以实际文件为准。
