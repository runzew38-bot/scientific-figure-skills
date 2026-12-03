# 科学渲染接口

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec"],"outputs":["Artifacts"]}
```

承接构图设计，向编辑审查交付实际文件清单。M1.2 只定义接口，返回空数组。

1. 根据 [PanelStateSpec](../schemas/panel-state.schema.json) 展开父子状态，核对 [SceneSpec](../schemas/scene.schema.json) 引用、锚点、可编辑属性及 [VisualSpec](../schemas/visual-design.schema.json) 中的 Token。
2. 对照 [MechanismSpec](../schemas/mechanism.schema.json) 检查关键几何。符号占位、未确认关系或未知组件无法直接作为正式输出。按 [校验接口](../scripts/validate_bundle.py) 传入 `path_validator(d)`。解析器须消费完整路径，核对命令参数个数、弧标志、有限坐标及非法尾部。合法返回 True，非法返回 False 或抛出异常。缺解析器时列出未检路径，阻止最终通过。M1.2 未内置解析器。组件版本、参数含义与输出边界须由实际使用的后端核对。
3. 有实际产物时，按 [QAReport.outputs](../schemas/qa-report.schema.json) 逐文件记录相对路径、SHA-256、修订、格式、物理宽高、渲染工具及版本。重开文件后记录实际可编辑的分图、图元及字段。位图的 editable_objects 为空。

## 组件注册接口

scene.component_registry 按 (component_id, component_version) 唯一登记。节点的 geometry.component 和 component_version 必须精确匹配，禁止自动选择其他版本。组件为空时用空数组。

- parameter_schema 为 Draft 2020-12 对象规范。允许本地 `#/$defs/…` 引用，禁止外部加载。校验母场景及每次 add、modify 的参数。可量化的范围写入参数规范，geometric_constraints 记录还需后端或人工核对的约束。
- coordinate_system 固定为 node_local_mm。default_anchors 定义具名局部锚点，实例 anchors 可覆盖同名点。两者合并后再应用图元变换。
- renderer_interface 固定为 `sfd.component.v1`。后端按注册键接收已校验的参数和有效锚点，返回图元局部几何及其可编辑字段。外层统一应用节点样式、变换和视口。版本无匹配、参数非法或几何约束无法保证时返回图元 ID 与原因。注册记录不加载代码。symbol 为测试占位组件，含占位组件的图稿不能验收通过。

禁止执行外部 SVG 脚本、调用生图服务补绘科学内容、虚报文件或静默栅格化可编辑图元。缺组件、字体或依据时报告具体对象和受阻步骤，退回相应上游。
