# 科学渲染接口

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec"],"outputs":["Artifacts"]}
```

承接构图设计，向编辑审查交付实际文件清单。M2.1 输出可编辑 SVG。调用者根据实际文件登记产物，并保留独立审查状态。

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

## SVG 场景渲染

从 Skill 目录运行以下命令。输出目录须已存在。

```powershell
python -B scripts/scene_renderer.py examples/synthetic-renderer-test/fixture.json preview.svg --mode diagnostic
```

Python 入口 `render_svg(bundle, *, mode="diagnostic", asset_root=None, asset_grants=())` 返回 UTF-8 字节。`write_svg(bundle, destination, **options)` 在渲染成功后原子替换目标，返回路径。两种模式首先运行 `validate_bundle(..., return_states=True)`，使用已检查的同一套分图快照。程序保留输入记录和 QA 状态。输入规范错误沿用校验器异常，渲染错误使用 `RenderError`。

- 每个分图有独立裁剪框、局部到整图的等比例矩阵及按 SceneSpec 顺序排列的图层。继承或修改的图元保持原绘制顺序，新增图元排在本层已有图元之后。稳定的 `node.<panel>.<id>` 与 `data-science` 可追踪不同分图中的同一对象。
- Path 使用已验证的原始 d。Text 以本地 `anchors.origin` 为文字基线位置，依次应用节点变换和视口变换。缺少 origin 会报错。线宽和字号从 pt 换算成整图的物理 mm，并补偿视口缩放，节点显式缩放仍生效。线型由 VisualSpec 指定；节点使用自己的颜色与线条 Token。文字显式字体优先于面板默认字体，实际字形取决于打开文件的系统字体。
- Connector 的起点和终点取自目标图元局部锚点，经各自节点矩阵映射到 Panel 坐标。控制点和折点本身就是 Panel 坐标。四类路由共用这套约定，输出的 path 只继承面板视口矩阵。M1.2 要求 Connector 自身采用单位变换。双向箭头使用两个实心箭头，merge 只画无箭头的线。SVG 中保留关系 ID、两端锚点和路由类型。
- 位图只接受资源目录内的 PNG 或 JPEG，以原字节嵌入独立 image 元素。资源根与授权列表由操作者显式提供。命令行使用 `--asset-root <项目资源目录> --asset-grants <授权清单.json>`。授权 JSON 数组的每项包含 `path`、`sha256`、`origin`、`role`，涉及引用时还包含 `reference_id`。读取前核对授权与最终路径，读取后核对摘要和栅格文件标识。参考图片还须满足 VisualSpec 的 `asset_use` 与 `asset_use_permitted`。AI 素材只能用于获准的非科学角色。
- `diagnostic` 输出带可见水印的布局检查图。受信任的 Python 渲染表仅实现 `symbol / symbol-1`，以带叉方框表示占位对象。独立诊断层列出本面板的占位 ID 和状态。重合锚点、边缘裁剪按原场景显示。
- `publication` 对每个组件精确匹配真实后端。它要求本修订科学审查已通过、无失败决定或未解决问题，并检查论断、对象、关系、约束及条件的证据状态和可访问来源。合格输入可生成供视觉与出版审查的文件。实际交付仍须审查生成的那份文件并取得人工签核。
- 样式中的层级记录在 `data-hierarchy`，造型语言写入文档说明。边距和间隔由已验证的视口体现。组件渲染器按注册版本接收参数和合并后的本地锚点，返回可编辑的局部 XML 几何与字段。项目记录无法注册可执行代码。

[单面板占位预览](../examples/benchmark-db-assisted-mb/diagnostic.svg) · [四面板占位预览](../examples/benchmark-hydrogen-cracking/diagnostic.svg) · [合成 Path、Text 与 Connector 预览](../examples/synthetic-renderer-test/diagnostic.svg)

## 文字基线与视口预检

水平原生 SVG 文字的 `anchors.origin` 定位字母基线，`start/middle/end` 控制沿基线的对齐方式。字形通常向基线上方延伸。DB-assisted MB 的 MB 图元仍在 Panel 的 (20, 0) mm，标签以独立的 (2, 8) mm 偏移将基线放在 (22, 8) mm。编辑文字后可重新测量。

在同步 Playwright Page 打开实际生成的独立 SVG 后，调用 [`preflight_text_bounds(page)`](../scripts/text_bounds.py)。它等候浏览器字体加载，读取各个原生 text 的未裁剪排版包围盒，用完整矩阵把四角映射到 Panel 空间，再与对应裁剪矩形比较。返回的 `bounds` 和 `viewport` 均按左、上、右、下排列，单位为 Panel 局部 mm。结果包含科学标签与诊断层文字。

`inside` 表示当前引擎的排版包围盒落在视口内，`overflow` 表示包围盒越界。旋转后的包围盒可以包含字形周围的空白。无浏览器、缺少可用度量或有描边需检查墨迹时，返回 `requires_measurement`；无文字为 `not_applicable`。字体回退、字号、内容或变换改变后须在目标环境重新测量。该接口不修改 SVG 或 QA 记录。

## 导出与出版预检

从 Skill 根目录运行以下命令。SVG 和 bundle 须来自同一修订与渲染模式。命令会复用原渲染器核对完整 SVG；有位图时须再次提供资源根与授权清单。

```powershell
$case = 'examples/synthetic-renderer-test'
python -B scripts/render_delivery.py probe
python -B scripts/render_delivery.py png "$case/fixture.json" "$case/diagnostic.svg" chrome.png --backend chrome --dpi 300
python -B scripts/render_delivery.py png "$case/fixture.json" "$case/diagnostic.svg" sharp.png --backend sharp --pixels 549 402
python -B scripts/render_delivery.py pdf "$case/fixture.json" "$case/diagnostic.svg" figure.pdf
python -B scripts/render_delivery.py audit "$case/fixture.json" "$case/diagnostic.svg" audit-150 --dpi 150
```

- 后端接口为 `capability(name)` 和 `invoke(name, operation, **inputs)`。描述包含角色、操作、探测状态和版本。成功调用返回后端、操作、实际版本和输出。自主 SVG 核心读取五份记录。Chrome 接收 SVG 并输出测量值或 PNG，sharp/librsvg 接收 SVG 并输出 PNG，Inkscape 接收 SVG 并输出 PDF。Graphviz WASM 的 `layout_dot` 返回 DOT 的布局建议和坐标。科学结构提供者保留接口位置，当前无注册实现。三方工具只接收完成相应操作所需的派生输入。
- 可显式设置 `SFD_CHROME`、`SFD_NODE`、`SFD_NODE_MODULES`（含所需包的 node_modules 目录）和 `SFD_INKSCAPE`。未配置时探测 PATH、常见 Chrome/Inkscape 位置及 Node 可解析的包。缺少所选后端时返回原因。单个文件通过临时文件原子发布；整组审计在同文件系统的临时目录生成，完成后发布到新目录。
- 画布尺寸取自 Figure Canvas。物理模式按“毫米 × DPI ÷ 25.4”计算，两轴均就近舍入，恰好半像素向上。像素模式取两轴舍入区间的交集推导等比例 DPI，显式 DPI 有冲突时报错。两个后端使用同一整数像素视口，保留原 viewBox。PNG 写入整数像素/米的 pHYs，预检从文件回读 IHDR、pHYs、校验和及实际物理尺寸。默认单图 96 DPI，整组审计 150 DPI。源 SVG 保留全部可编辑图元。
- `audit` 对原生场景文字记录浏览器字体与排版，报告未裁剪几何边框、线宽范围、连接器目标锚点偏差、碰撞和遮挡候选。矩形相交需要结合绘制顺序和墨迹复核。连接线内部的直线交叉可以判定，曲线交叉、共线接触等歧义返回 `requires_measurement`。物理线宽与 VisualSpec token 的容差为 0.005 mm，端点容差为 0.01 mm。位图记录源像素和放置后的有效 DPI，期刊的最低分辨率须按投稿要求另核。
- 跨引擎比较使用白底上的可见墨迹。除整图外，逐面板和图元隔离文字、路径、连接线、箭头和获准图像。相同面板开关裁剪得到裁剪损失。墨迹以 RGB 最小通道低于 240 定义，在墨迹并集计算交并比（IoU）和归一化 RGB 平均绝对差（MAE）。本版本工程阈值为 IoU ≥ 0.55、MAE ≤ 0.22，边框误差 ≤ 0.35 mm 加一个输出像素，文字放宽至 0.60 mm 加一个像素。比较保留逐项结果、版本和两张整图 PNG 的 SHA-256；跨引擎裁剪一致仍可存在实际裁剪。白色、极淡或完全重合的图元可能需要另行测量。
- PDF 仅调用所选的 Inkscape CLI。在已有 pypdf 的环境中回读页面的 MediaBox、CropBox、旋转、字体资源与嵌入状态、文本与矢量绘制操作、独立位图的尺寸和放置 DPI。单页尺寸允许 0.05 mm 误差。PDF 中原生编辑能力需编辑器实测；页尺寸、字体资源和绘制操作的计数均不足以确认对象级编辑能力。
- `publication_preflight.preflight(bundle, source, directory, receipts, measurement=..., comparison=..., mode=...)` 重新读取文件。正式签核记录对应的 renderer.version 可用 `renderer_stamp(backend, versions)` 构造。预检核对原 SVG、修订、输出清单、摘要、尺寸、后端与独立证据，保留冻结 QAReport 的三项审查和人工签核。结果写入独立 audit.json。诊断模式、待核科学证据、待签核或未解决的技术问题会阻止出版预检通过。
