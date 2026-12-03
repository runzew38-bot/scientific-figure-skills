# 科学渲染接口

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec"],"outputs":["Artifacts"]}
```

承接构图设计，向编辑审查交付实际文件清单。M2.0 实现了路径和几何运算，此阶段的实际产物清单为空。

1. 根据 [PanelStateSpec](../schemas/panel-state.schema.json) 展开父子状态，核对 [SceneSpec](../schemas/scene.schema.json) 引用、锚点、可编辑属性及 [VisualSpec](../schemas/visual-design.schema.json) 中的 Token。
2. 对照 [MechanismSpec](../schemas/mechanism.schema.json) 检查关键几何。符号占位、未确认关系或未知组件无法直接作为正式输出。[校验入口](../scripts/validate_bundle.py) 对每项路径声明强制运行内置解析器。可选 path_validator 回调只增加限制。路径错误包含母场景或分图、操作、图元 ID、字段及从零计数的字符偏移。组件版本、参数含义与输出边界须由实际使用的后端核对。
3. 有实际产物时，按 [QAReport.outputs](../schemas/qa-report.schema.json) 逐文件记录相对路径、SHA-256、修订、格式、物理宽高、渲染工具及版本。重开文件后记录实际可编辑的分图、图元及字段。位图的 editable_objects 为空。

## M2.0 几何接口

[路径解析器](../scripts/svg_path.py) 的 `parse_path(d)` 返回不可变的路径段序列，各段含 command、args、start 和 end。绝对坐标输出使用 M/L/C/Q/A/Z，平滑曲线已展开反射控制点，弧保留 SVG 端点参数。解析覆盖大小写、重复参数组和紧排弧标志。非法数据抛出 PathDataError。`validate_path(d)` 检查路径语法和数值有限性，允许 SVG 空路径。`path_validator(d)` 另要求场景路径至少含一个移动命令。[W3C 路径语法](https://www.w3.org/TR/SVG2/paths.html#PathDataBNF)

`A/a` 的 `rx` 和 `ry` 转为有限 binary64 数值后分别取绝对值，写入 `Segment.args`。负零以及下溢舍入为零的半径均写为正零，可表示的非零半径保留其大小。两个弧标志各自只接受单个字符 `0` 或 `1`。[W3C SVG 2 §9.5.1](https://www.w3.org/TR/SVG2/paths.html#OutOfRangeParameters)

[几何核心](../scripts/geometry_engine.py) 接受 M1.2 变换记录。`compose_transform(transform)` 生成仿射矩阵，`transform_point(point, transform)` 映射一个点。先绕 pivot 缩放，再旋转，最后平移。向下的 y 轴使正角在图上顺时针。`a.then(b)` 按先 a 后 b 的顺序合成，`inverse()` 返回反向映射。

`transform_anchor(anchors, name, transform, default_anchors=...)` 优先使用实例同名锚点。`anchor_position(node, anchor, registry)` 按组件 ID 与版本查找默认锚点。`panel_to_figure(scene, viewport, point)` 与 `figure_to_panel(...)` 在同一等比例视口内互为反向映射。坐标采用有限双精度数，奇异变换、不可表示的逆矩阵或越界到无穷的结果会报错。浮点往返存在舍入误差。

## 组件注册接口

scene.component_registry 按 (component_id, component_version) 唯一登记。节点的 geometry.component 和 component_version 必须精确匹配，禁止自动选择其他版本。组件为空时用空数组。

- parameter_schema 为 Draft 2020-12 对象规范。允许本地 `#/$defs/…` 引用，禁止外部加载。校验母场景及每次 add、modify 的参数。可量化的范围写入参数规范，geometric_constraints 记录还需后端或人工核对的约束。
- coordinate_system 固定为 node_local_mm。default_anchors 定义具名局部锚点，实例 anchors 可覆盖同名点。两者合并后再应用图元变换。
- renderer_interface 固定为 `sfd.component.v1`。后端按注册键接收已校验的参数和有效锚点，返回图元局部几何及其可编辑字段。外层统一应用节点样式、变换和视口。版本无匹配、参数非法或几何约束无法保证时返回图元 ID 与原因。注册记录不加载代码。symbol 为测试占位组件，含占位组件的图稿不能验收通过。

禁止执行外部 SVG 脚本、调用生图服务补绘科学内容、虚报文件或静默栅格化可编辑图元。缺组件、字体或依据时报告具体对象和受阻步骤，退回相应上游。
