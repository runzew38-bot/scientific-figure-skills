# 构图设计

```json
{"inputs":["MechanismSpec","VisualSpec"],"outputs":["SceneSpec","PanelStateSpec"]}
```

依据 [MechanismSpec](../schemas/mechanism.schema.json) 与 [VisualSpec](../schemas/visual-design.schema.json) 建立可逐幅重建的场景，交给科学渲染。

1. [SceneSpec](../schemas/scene.schema.json) 定义共享母场景。layers 从底到顶。每个图元绑定一个或多个科学对象，填入路径数据或组件参数，线与色引用视觉 Token。锚点在局部坐标中，变换按原点缩放、顺时针旋转、平移的顺序作用于几何和锚点。layout_mm 是版面单位。
2. [PanelStateSpec](../schemas/panel-state.schema.json) 的数组顺序即阅读顺序。首幅 parent 为 null，以母场景为起点。后续 parent 引用前面已定义的分图，可分叉。event 记录科学关系与变化原因。
3. 对父状态的每个图元，恰选 inherit、remove 或 modify 之一。modify 提供完整替换记录，保持 ID、科学绑定和 editable 清单，只改清单允许的字段。add 使用全序列未用过的 ID。remove 仅撤下图元，科学对象仍在模型中。
4. 每幅都与母场景核对 invariants 指定的字段。相应图元必须始终存在。单幅也使用相同结构。

禁止凭空补足物理参数、隐式删除对象或用新 ID 冒充继承。父引用、绑定或不变量校验失败时停止交接，定位到分图与图元。
