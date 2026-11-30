# literature-translation — 文献翻译 Skill

把真实论文翻译成「术语稳、段落全、关系准、可核验」的双语对照结果。

## 定位与突破点

选题方向: **术语表驱动翻译 + 公式/编号保护 + 段落级对齐 + 译文机器核验**。

| 题目关注 | 本 Skill 机制 |
|---|---|
| 术语稳 | 频次+全称缩写配对候选 → Agent 锁定译名 → 译名嵌入**每个**批次提示词 → 译后脚本核验锁定译名出现次数与禁用译名 |
| 段落全 | pdftotext + 双模式双栏拆列 + 段号/页码/栏位一一对应; 漏段/空译文/照抄原文由脚本报 failed; 长段切开标「接上段」 |
| 关系准 | 公式/符号/数字单位/文献编号先换成 `{vN}` 占位符; `restore --strict` 在缺失/重复/自造时**拒绝回填**; 数字/单位/引用/限定标记译后再核验 |
| 可核验 | 每段译文指回页码+栏位+章节; 双语对照文档保留原文引用块; 核验报告分 failed / needs_review; 译不准处标 `〔待核:原因〕` |

## 设计原则

- **Agent 就是译者**: 批次提示词自包含 (规则+术语表+受保护原文), Agent 逐批翻译并逐批落盘。
- **零第三方依赖**: 只用 Python 标准库 + 赛事声明的工具 (pdftotext / pdftoppm / tesseract);
  不 pip install, 不依赖 PyMuPDF/pdfplumber。
- **预算记账**: 64 请求 / 900 秒 / 16k tokens 内分阶段执行, 每批立即落盘, 预算将尽即收尾。
- **契约优先**: result.json 逐字覆盖 output_contract 全部字段, 常见字段名自动填充,
  缺值写 null + 原因。

## 文件结构

- `SKILL.md` — 六阶段工作流、诚实规则、异常降级
- `scripts/build_scaffold.py` — 提取/双栏拆列/切段/占位符保护/术语候选/批次提示词 (--ocr)
- `scripts/protect_formulas.py` — 占位符保护与严格回填
- `scripts/merge_batches.py` — 批次译文合并 (保留受保护原文供就地重译)
- `scripts/verify_translation.py` — 完整性/占位符/术语/数字/文献编号/照抄/语言/重复核验
- `scripts/make_bilingual_md.py` — 双语对照文档
- `scripts/make_result.py` — result.json 组装 (契约字段自动填充)
- `references/` — 运行契约、翻译协议、PDF 处置、示例
- `assets/` — result.json 与术语表模板

## 本地验证记录 (真实论文)

| 材料 | 结果 |
|---|---|
| Attention Is All You Need (arXiv:1706.03762v7, 15 页单栏) | 174 段 (150 计划 + 6 公式保留 + 18 参考文献跳过), 15 批, 273 个受保护跨度; 摘要+引言端到端: 合并→严格回填→核验通过 |
| Deep Residual Learning (arXiv:1512.03385v1, 12 页混合版式) | 双栏页 [2,3,4,6,7,8] 识别 (105 L + 108 R 段), 整页表格/图页不误拆 |
| FlashAttention (arXiv:2205.14135, 34 页 NeurIPS 单栏) | 正文/公式/算法页 0 误拆, 仅双面板图页 p27 拆列 |
| 合成双栏 PDF (LaTeX twocolumn) | 分列独占行版式正确识别 (左列块在前) |
| 中文材料 (zh→en) | 3.5 nm/12 nm/45%/300 K 全部保护; 中文术语候选; 标题识别 |

机制负例验证:
- 坏模型丢弃占位符 → `restore --strict` 拒绝回填并报出段号;
- 模型照抄原文 → `not_translated` (failed); 与原文相似度 >0.85 → `near_copy` (needs_review);
- 禁用译名出现 → `forbidden_variant` (failed); 禁用译名为锁定译名子串的误报已修复;
- 目标语言汉字占比异常 → `wrong_language`; 连续 4 段译文相同 → `repeated_target`;
- 契约字段: 空 contract_values 下 translation/bilingual_document/glossary/
  verification_report/paragraphs 全部自动填充, 自定义字段置 null 并记录。

## 相比第一版的主要改进

1. 双栏拆列: 从"仅凭双列标题证据"升级为双模式 (同行拆列 / 分列独占行) +
   宽度/连贯性/多间隙三重门槛, 覆盖 CVPR/IEEE/LaTeX twocolumn 版式且不误拆表格图页。
2. 批次提示词携带章节归属与「接上段」标记, 长文分段翻译保持语境。
3. 术语候选新增「全称-缩写」配对 (recurrent neural networks (RNN) 同步锁定)。
4. 新增 --ocr 执行路径 (pdftoppm + tesseract, 赛事 pdf-render-tool + ocr-tool)。
5. 核验新增 5 项检查: 照抄原文、近复制、目标语言、连续重复、限定/让步/因果标记。
6. restore 失败可就地重译 (bilingual.json 保留受保护原文)。
7. make_result 契约字段自动填充, 减少 Agent 手填错误。

## 已知边界 (诚实声明)

- 术语一致性是字符串级核验: 能发现"锁定译名未出现/禁用译名出现/次数不齐",
  不能自动判断未登记同义译名是否正确 (needs_review)。
- 否定/限定/因果只做数量级提示 (needs_review), 不做语义判定。
- 混合版式页 (正文+表格同页) 拆列后表格行可能跨栏断开, 已在 column_warning_pages 提示。
- 扫描件 OCR 质量依赖 tesseract 与图像清晰度; 加密 PDF 如实报 failed。
- 译文质量取决于驱动模型, 本 Skill 提供保护+锁定+核验机制而非翻译模型本身。
