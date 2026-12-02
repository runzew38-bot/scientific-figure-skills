# 机理建模

```json
{"inputs":["MechanismSpec"],"outputs":["MechanismSpec"]}
```

完善科学分析产生的 [MechanismSpec](../schemas/mechanism.schema.json)，保留 ID 和来源，将模型交给视觉指导与构图设计。

1. 为每条关系确定主体、谓词与客体。区分位置、先后与因果，标出哪些关系必须从几何本身读出。
2. 把相接、分离、局部位移或跨分图持续存在的结构写入 constraints。核对约束涉及的对象和独立来源。需要定量表达时，在已获支持的值中写明单位和参考系。
3. 核对每个证据引用能否支持相应状态。未取得的来源不得单独支持 observed、reported 或 inferred。选出简化后仍须保留的差异。

禁止以布局角度赋予晶体学方向、把共现改为因果或把示意间距当测量。关系冲突时标记 requires_confirmation，退回科学分析并保留分歧。
