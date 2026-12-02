# 科学渲染接口

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec"],"outputs":["Artifacts"]}
```

承接构图设计，向编辑审查交付实际文件清单。M1 只定义接口，返回空数组。

1. 根据 [PanelStateSpec](../schemas/panel-state.schema.json) 展开父子状态，核对 [SceneSpec](../schemas/scene.schema.json) 引用、锚点、可编辑属性及 [VisualSpec](../schemas/visual-design.schema.json) 中的 Token。
2. 对照 [MechanismSpec](../schemas/mechanism.schema.json) 检查关键几何。符号占位、未确认关系或未知组件无法直接作为正式输出。未来实现须验证路径语法、组件参数与输出边界。
3. 有实际产物时，按 [QAReport.outputs](../schemas/qa-report.schema.json) 记录相对路径与文件字节的 SHA-256，连同原修订交给审查。

禁止执行外部 SVG 脚本、调用生图服务补绘科学内容、虚报文件或静默栅格化可编辑图元。缺组件、字体或依据时报告具体对象和受阻步骤，退回相应上游。
