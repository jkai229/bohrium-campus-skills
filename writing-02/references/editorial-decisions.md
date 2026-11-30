# 学术润色中的判断实例

## 先辨认句子的任务

| 文本位置 | 编辑时要保住的关系 | 示例 |
| --- | --- | --- |
| 工程实验方法 | 操作、对象、先后次序和参数 | “After drying, we weighed the membranes.” 的修饰对象有歧义。若上文明确干燥对象，可写 “We dried the membranes before weighing them.” |
| 观察性研究结果 | 指标、参照组、方向和证据类型 | “A was associated with lower B” 保留观测关联。将动词换为 “reduced” 会增添因果主张。 |
| 数学命题 | 条件的方向、量词和取值范围 | “The bound holds only if $p>1$” 给出必要条件。保留 “only if”，单独使用 “if” 会把它写成充分条件。 |
| 访谈研究的摘要 | 观点的陈述者和覆盖的人群 | “Some interviewees described delays” 可译为“部分受访者提到延误”。“受访者普遍遭遇延误”同时扩大范围并改变证据来源。 |
| 讨论段 | 已观察结果与机理解释的语气 | “The shift may reflect swelling” 可写成“这一偏移可能反映了溶胀”。将“可能”放在机理解释上，避免削弱前文已报告的观测。 |

## 核对中英对应句

按“谁观察／测量什么、方向、数值与单位、条件、否定落点”逐项比对。原文若是“仅在湿样中，A 与 B 呈负相关（n = 18）”，英文须把 *only* 放在湿样条件上，保留 *negative association* 和 *n = 18*。当上下文没有说明 n 指样品还是测量次数时，译文沿用 n。

“We did not detect a change” 可译“我们未检测到变化”。“检测到”限定了观察能力。“The change may not persist” 可译“这一变化可能无法持续”。把它写成“一定无法持续”会改变确定性。若两种语言原本分别写了“降低 4%”和“降低 4 个百分点”，保留两处原值，标出句子，请作者确认分母和比较基准。

## 记录术语与体例

术语决策按“原写法｜采用写法｜适用位置｜依据或待核问题”记录。例如“conductance／conductivity｜膜电导率 conductivity｜方法、结果和图注中以 S/m 表示的材料性质｜方法给出的定义为 $\sigma=L/(RA)$”。其他段落若报告器件电导（S），保留 *conductance*。缩写在文稿要求独立阅读的摘要或图注中按需另行展开。

在计量语境中，术语也可能隐含实验条件。*Repeatability* 指规定的重复性条件下重复测量的一致程度；*reproducibility* 涉及地点、操作者或测量系统等条件的变化。原文只陈述前者时，可以调整句法，保留同一概念。类似地，重复读数很接近只能支持精密度方面的描述；涉及准确度时，还需考虑与参照值的关系。修改每一个这类词时，将前后的实验条件与底稿逐一比对，尤其要注意引言中的假设句和局限中的跨实验室推论。

优先采用用户给出的期刊体例与术语表。未指定时，沿用稿内主导的英式或美式拼写、图表称谓和小数位数。在方法中用过去时叙述已完成的操作，描述图表当前展示的内容时可用现在时。保留引文紧邻其支持的分句。

## 运行双语示例

从 Skill 根目录执行。源文件是虚构的双语节选，[4] 是用于检查保真的示例引文编号。

```sh
demo_out=$(mktemp -d)
python3 scripts/apply_edits.py examples/source.md examples/edits.json "$demo_out"
python3 scripts/audit_revision.py "$demo_out/changes.json"
```

打开输出目录中的 `revised.txt`，对照两处改句与 `changes.json` 的源行号。文题、两个小节标题、段落间距及含公式和 [4] 的整句应逐字保留。审计只覆盖改句，须另行核对限定词所修饰的对象。
