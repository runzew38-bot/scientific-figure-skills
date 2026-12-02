# 科学分析

```json
{"inputs":["Brief"],"outputs":["MechanismSpec"]}
```

把要解释的现象压缩为一个问题和一条可追溯的核心论断，交给机理建模。

1. 按 [MechanismSpec](../schemas/mechanism.schema.json) 建立来源表。记录来源类型、阅读范围和 locator。metadata 填标题、作者、年份、标识符与 location。文献尽量定位到页、图、分图、表或段落。没有年份或标识符填 null，作者未知用空列表。只看到用户说明就登记 user_brief。原文未取得时，不能登记为已阅读。
2. 为论断、对象、关系和约束分别记录 evidence。reported 表示来源如此表述，observed 要有已核实的直接观测，inferred 指从证据推导，proposed 指候选解释。来源类型与阅读范围都不能决定论断强度。
3. 在 context.material 与 experimental_conditions 分别记录材料和实验条件的值及证据。对象用 object_type 表达科学类别，分类不明填 unknown。未知量标为 unknown，存在歧义或冲突标为 requires_confirmation。对应约束值填 null，在 forbidden_additions 写明不可补画的内容。

禁止从风格图反推证据、把图形相似当作机理成立，或为满足必填项虚构关系。无法识别核心对象或关系时，报告缺项并退回需求确认。
