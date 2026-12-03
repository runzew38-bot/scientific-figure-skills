# 位错与滑移组件 v1

从带版本的 M3.1 参考晶格开始。传入晶体、模型、取样窗口和视图，通过同一份五记录场景校验后渲染。四个完整输入和其 SVG 的 SHA-256 可在[预览目录](../examples/dislocations/previews/)核对。示例中的晶格常数、泊松比和观察窗口仅用于测试。

## 输入与证据

独立 [DislocationSpec](../contracts/dislocation-v1.schema.json) 记录位错 ID、晶格 ID 及修订、模型修订、Burgers 矢量、线方向、滑移面、滑移方向、核心分数坐标、坐标约定、容差、位移模型、来源及证据状态。独立滑移系用同一核心位置字段记录面上绘图原点，无位错线。

| 模型及证据 | 输入与检查 |
| --- | --- |
| `ideal / defined_model` | 显式晶体学定义、来源定位。独立滑移系使用完整参考结构。位错使用有符号的各向同性 Volterra 场。父晶格可由文件提供。 |
| `structure_backed / provided_characterization` | 导入实际坐标文件，提供 Burgers 回路、OVITO DXA 或其他独立表征记录与位点映射。调用 `characterized_source(observed, characterization_file, method)` 绑定两份文件的 SHA-256。输入声明负责给出表征结论，正式使用需核对其内容与坐标系。 |
| `schematic / conceptual` | 记录示意来源，标注几何约定。参考原子保持原位，限制为诊断模式。滑移序列须提供实际位移。 |

ASE 与 pymatgen 继续通过 M3.1 只读 Adapter 导入结构，spglib 候选与文件声明分别保留。解析文件本身不能识别位错。提供已对齐、已展开周期映像的笛卡尔坐标，标明 `mapping_frame=aligned_cartesian_angstrom`。以 `(crystal_id, crystal_revision, atom_id, image_shift)` 绑定文件坐标中的 `observed_id`，检查映射唯一、取样覆盖、元素及占位一致。输入位置与输出身份均可追溯。可引用有限视窗外含更多原子的文件。软件不会自动配准、重排身份、松弛原子或运行 DXA。

## 晶体学与位移场

晶格矩阵的三行依次为右手系基矢 **a₁、a₂、a₃**，单位 Å。分数坐标或带比例系数的 Burgers 分量左乘该矩阵得到笛卡尔坐标，即 **b** = u **a₁** + v **a₂** + w **a₃**。方向使用直接基矢，面使用满足 **g**·**aⱼ** = hⱼ 的倒易基矢组合，不含 2π。指定滑移面的方程为 **g**·**r** = offset。HCP 的四指数方向 [U V T W] 转成 [U−T, V−T, W]，晶面 (h k i l) 转成 (h k l)。两者分别要求 U+V+T=0 和 h+k+i=0。比例系数仍由独立 Burgers 字段给出。[University of Strathclyde 晶向转换说明](https://semphys.phys.strath.ac.uk/resources/crystallography/crystallographic-direction-calculator/)

在笛卡尔系归一化后计算刃型的 |**t̂**·**b̂**|、螺型的 ‖**t̂**×**b̂**‖，均与 sin(输入角容差) 比较。两者均超限记为 mixed，拒绝用纯位错组件绘制。面内判据使用 |**n̂**·**ŝ**| 与 |**n̂**·**t̂**|，并核对整数指数的晶带条件。检查 **b** 与滑移方向共线、核心到平面的距离和窗口。角容差在 (0, 0.1°]，长度容差同时受 10⁻⁴ Å 和最短基矢的 10⁻⁴ 倍限制。此版本支持完整晶格平移，其模晶胞作用必须保留全部占据位点。部分位错及层错需单独的科学模型。

取 **t** 为正线向、**m** = normalize(**n**×**t**)，补成右手标架 (**m**, **n**, **t**)。位移场以核心为原点，θ=atan2(y,x)，切口沿负 **m** 半轴。螺型位移沿 **t**，有符号大小为 (**b**·**t**) θ/(2π)。刃型采用无限各向同性介质的平面应变解，记录泊松比、对数参考长度与核心排除半径。以切口两岸位移差趋于 **b** 检查符号。该连续体解只用于核心以外的理想模型。晶格周期映像用于索引原子，位错场的取样边界为开放窗口。[NIST atomman 的 Volterra 位错解](https://www.ctcms.nist.gov/potentials/atomman/tutorial/4.4._Volterra_dislocation_solutions.html)

## 四个组件

| 组件 | 可编辑的几何与状态 |
| --- | --- |
| `edge_dislocation` | 按用户指定的低阶倒易面选出包含线向、被 Burgers 平移穿过的占据层。琥珀色标出压缩侧属于该层的实际材料位点及其投影包络。在非简单晶格中可选择一张代表性半面，`data-plane-phase-winding` 记录该面族的有符号 **g**·**b**；当其绝对值大于一时，一张高亮面只代表该面族中的一张。另绘核心、滑移面、位错线及 **b**。 |
| `screw_dislocation` | 逐点生成线向位移。理想模型绘制一条参考材料环线的变形轨迹，其两端高度差为一个带符号的 **b**。文件模型直接显示已映射原子的实际位移。 |
| `slip_system` | 在指定滑移面内分别绘制方向和 Burgers 矢量。使用 `plane_extent=unit_cell` 和 `show_atoms=false` 可叠加在同一晶胞、原点、相机和缩放的晶格组件上。 |
| `dislocation_glide` | 在 PanelState 的初始与最终分图之间继承同一组件节点。显式记录起止核心、正运动方向、距离和进度。运动必须在面内且横跨位错线。固定取样窗口和相机，重算同一批材料位点的位移。中间状态可高亮距核心最近的已占据上侧层，作为离散参考层标记。 |

四个绘图组件的注册版本为 `1.0`。通过 `descriptor(name)` 查参数 Schema、局部锚点、坐标系、约束、可编辑字段和来源要求。`mixed_dislocation`、`dislocation_pileup`、`dislocation_wall`、`dislocation_interaction` 已预留接口。混合位错可以识别，专用绘图实现留待后续。

## 渲染与复核

使用 `render_svg(bundle, arrow_mode="explicit")`。原子为独立圆，面为多边形或边视路径，线及箭头为独立路径。平行于视线的有向量使用点或叉。二维剖面按参考材料位点距截面的垂直距离截取，厚度单位 Å。三维视图使用与晶格一致的正交相机。辅助线、面和位移轨迹投影到同一图面。父子分图保留科学 ID，各分图 SVG ID 独立。设置 `visual.colors.figure_background` 可指定画布底色。

从 Skill 根目录运行以下命令，在独立目录生成四份完整场景、SVG、双引擎 PNG 和比较记录。

```powershell
python -B -X utf8 examples/dislocations/generate.py "$env:TEMP/sfd-dislocation-previews"
```

[双引擎记录](../examples/dislocations/previews/verification.json)列出尺寸、SHA-256、墨迹重叠率与差异。[Illustrator 实测](../examples/dislocations/previews/illustrator-audit.json)记录四个源 SVG 的摘要与导入路径锚点，并检查保存 AI 后重开。科学审查和用户对图稿的验收分别记录在 QAReport。
