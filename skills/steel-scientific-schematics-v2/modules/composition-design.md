# 构图设计

```json
{"inputs":["MechanismSpec","VisualSpec"],"outputs":["SceneSpec","PanelStateSpec"]}
```

依据 [MechanismSpec](../schemas/mechanism.schema.json) 与 [VisualSpec](../schemas/visual-design.schema.json) 建立可逐幅重建的场景，交给科学渲染。

1. [SceneSpec](../schemas/scene.schema.json) 定义共享母场景。layers 从底到顶。画布为单幅尺寸，宽高比与视觉规范相符。锚点在局部坐标中，先绕 pivot 缩放，再绕同一中心顺时针旋转，最后平移。layout_mm 是版面单位。
2. [PanelStateSpec](../schemas/panel-state.schema.json) 的数组顺序即阅读顺序。首幅 parent 为 null，以母场景为起点。后续 parent 引用前面已定义的分图，可分叉。event 记录科学关系与变化原因。
3. 对父状态的每个图元，恰选 inherit、remove 或 modify 之一。modify 提供完整替换记录，保持 ID、科学绑定和 editable 清单，只改清单允许的字段。add 使用全序列未用过的 ID。remove 仅撤下图元，科学对象仍在模型中。
4. 每幅都与母场景核对 invariants 指定的字段。相应图元必须始终存在。单幅也使用相同结构。

## 图元

各类节点共用 id、layer、scientific_ids、anchors 与 editable。线与色引用视觉 Token。editable 是允许修改的字段清单，空数组表示锁定。身份、类型和连接器的关系 ID 始终固定。

| node_type | 内容与编辑含义 |
| --- | --- |
| path | geometry.svg_path 保存路径数据，允许编辑 geometry 时可改路径。 |
| component | geometry 记录名称、版本与 parameters。叶节点为有限数字、布尔值或文字。嵌套对象最多 64 键，数组最多 256 项，整份输入嵌套深度上限为 32。 |
| text | text 记录独立文本、字体、字号与对齐。文字可编辑时须保留真实字符。 |
| connector | connector 引用 relation_id。start、end 分别定位主体、客体的 node_id 和 anchor，line_semantics 对应关系类型。端点跟随目标变换，连接器自身变换保持恒等。open 和 filled 指向终点，both 仅用于相互作用或关联。合并关系用 none，避免把来源指成产物。 |
| image | image 记录相对路径、摘要、来源、用途和版面尺寸。允许编辑 image 表示可替换素材。装饰不绑定科学对象。科学素材须绑定对象并核实来源。 |

## 合并与拆分

evolution 叠加在四种基本操作之上。from 和 into 引用图元 ID。merge 是多入一出，split 是一入多出。持续存在的图元须 modify，退出者 remove，新 ID 须 add。参与者各绑定一个不同的科学对象。

relation_ids 必须覆盖对应事件。合并时以产物为关系主体，逐一关联其他输入。拆分时以原对象为主体，逐一关联其他产物。退出的科学身份保存在模型与历史中，同一分支后续不得换 ID 继续画成独立实体。invariants 可锁定身份、样式、图层和对应节点内容。

禁止凭空补足物理参数、隐式删除对象或用新 ID 冒充继承。父引用、绑定或不变量校验失败时停止交接，定位到分图与图元。
