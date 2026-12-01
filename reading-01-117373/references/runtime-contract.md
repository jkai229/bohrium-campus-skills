# 运行契约与交付纪律

## 1. 路径与预算

- 输入：`/input/case.json`（`case_id`、`output_contract`、材料路径）、`/input/task.md`。
- 工作目录：`/app/work`（中间产物）；最终产物：`/app/output`（`result.json` 必交）。
- 预算：**64 次模型请求 / 900 秒 / 每响应 16384 token**。脚本调用按"请求"计，
  不要反复重跑同一脚本；中间产物尽早落盘，超时也能交 partial。

## 2. result.json 组装规则

1. 阶段 0 先读 `/input/case.json`，逐字记下 `output_contract` 的**全部字段名**。
2. `scaffold_contract.py` 把字段清单写到 `/app/work/contract.json`；字段名**逐字照抄**，
   不要翻译、不要"合理化"成别的名字。
3. `make_result.py` 把结构映射进契约字段；映射不到的字段留占位符并记入 `uncertainties`，
   Agent 逐字段回填后重跑 `validate_result.py`。
4. `validate_result.py` 校验：case_id 一致、status 非空、契约字段齐全、每条带 `source.page`、
   有 `uncertainties`。报缺 → 按报错补字段，不通过不交。
5. 产物路径写相对 `/app/output` 的文件名；`result.json` 之外的产物（structure.json 等）
   一并放 `/app/output` 供复核。

## 3. 诚实状态

| status | 何时用 |
| --- | --- |
| `success` | 契约字段齐全、锚点完整、无关键缺口 |
| `partial` | 有结果但缺部分内容/部分页/部分对象；在 uncertainties 写清缺什么 |
| `failed` | 无法获得文字或材料不可读；写明原因，不编造正文 |

未报告、不确定、材料冲突**分别说明**，写进 `uncertainties`；不要把"无法判断"写成事实。

## 4. 交付清单（自查）

- [ ] `/app/output/result.json` 含 case_id、status、output_contract 全部契约字段（无遗漏）
- [ ] 每个 section/table/equation/figure 带 `source.page`（可核验锚点）
- [ ] `uncertainties` 记录了未报告/不确定/冲突项
- [ ] `/app/output/structure.json`、`blocks.json`、`evidence.md` 存在
- [ ] 没有 `pip install`、没有依赖外部包（脚本 import 仅标准库）
- [ ] 页眉页脚/跨栏/跨页等存疑处已在 uncertainties 说明
