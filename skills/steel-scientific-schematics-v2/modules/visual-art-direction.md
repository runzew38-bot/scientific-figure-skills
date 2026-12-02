# 视觉指导

```json
{"inputs":["Brief","MechanismSpec"],"outputs":["VisualSpec"]}
```

将 [MechanismSpec](../schemas/mechanism.schema.json) 中最重要的关系转成 [VisualSpec](../schemas/visual-design.schema.json)，供构图和审查共同使用。

1. 用 focus.relation_ids 定位视觉中心，hierarchy 两级引用互不重叠的科学对象。按任务选择局部交互、连续演化或对照等原型和阅读方向。
2. 逐项声明参考用途。色彩、线宽和线型用具名 Token 记录。对主要差异设计灰度下也能辨认的形状或轮廓。明确字体、留白和材质处理。
3. AI 允许清单默认为空。禁止项优先，scientific_content 包括数据、实测图像、机理几何和标签。本阶段只记录范围。

禁止引入参考图的科学对象或用纹理遮蔽交互处。视觉中心缺少对应关系时退回建模。与已知几何冲突时修改构图意图。
