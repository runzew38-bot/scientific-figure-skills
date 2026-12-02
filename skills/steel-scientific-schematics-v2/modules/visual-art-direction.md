# 视觉指导

```json
{"inputs":["Brief","MechanismSpec"],"outputs":["VisualSpec"]}
```

将 [MechanismSpec](../schemas/mechanism.schema.json) 中最重要的关系转成 [VisualSpec](../schemas/visual-design.schema.json)，供构图和审查共同使用。

1. 用 focus.relation_ids 定位视觉中心，hierarchy 两级引用互不重叠的科学对象。按任务选择局部交互、连续演化或对照等原型和阅读方向。
2. 每条参考登记来源和具体图位，按用途提取 features，分别写明观察到的特征和拟采用的方式。不要复制科学内容。用 composition 指定单幅宽高比和分图网格，placement 按分图 ID 记录从 1 开始的行列。主次层级各引用一个线条 Token。色彩、线宽和线型用具名 Token 记录。对主要差异设计灰度下也能辨认的形状或轮廓。明确字体、留白和材质处理。
3. concept_exploration 取 disabled 或 layout_only。概念探索授权仅用于布局。成品素材另按 allowed 独立授权，默认空数组。禁止项优先，scientific_content 包括数据、实测图像、机理几何和标签。本阶段只记录范围。rubric_version 选定审查标准，与 QA 中的版本逐字核对。

禁止引入参考图的科学对象或用纹理遮蔽交互处。视觉中心缺少对应关系时退回建模。与已知几何冲突时修改构图意图。
