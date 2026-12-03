# 机理建模

```json
{"inputs":["MechanismSpec"],"outputs":["MechanismSpec"]}
```

完善科学分析产生的 [MechanismSpec](../schemas/mechanism.schema.json)，保留 ID 和来源，将模型交给视觉指导与构图设计。

1. 为每条关系确定主体、谓词与客体。以 relation_type 区分因果、位置、先后、迁移、相互作用、一般关联、合并或拆分。predicate 说明具体过程，标出哪些关系必须从几何本身读出。
2. 把相接、分离、局部位移或跨分图持续存在的结构写入 constraints。核对约束涉及的对象和独立来源。有定量依据时 value 记录 magnitude、unit、reference_frame 和 tolerance。容差是同单位的非负对称绝对量，未给容差填 null。angle、distance、length、spacing 的已知值必须使用此结构。有向角以度或弧度记录，范围为负一周至正一周，含端点。距离、长度和间距的数值须非负。零值的科学合理性和长度单位仍需审查。定性关系可用文字。未知或待确认时整个 value 为 null。核对单位、参考系和来源是否相符。
3. 核对每个证据引用能否支持相应状态。未取得的来源不得单独支持 observed、reported 或 inferred。选出简化后仍须保留的差异。

禁止以布局角度赋予晶体学方向、把共现改为因果或把示意间距当测量。关系冲突时标记 requires_confirmation，退回科学分析并保留分歧。
