# Interface Adapter 与原子来源

M3.3.1 以两份可寻址的 CrystalStructure v1 为输入，生成待审的界面候选。新契约在 [interface-candidate-v1.schema.json](../contracts/interface-candidate-v1.schema.json)，公开入口在 [interface_adapter.py](../scripts/interface_adapter.py)。示例使用原审计的两份合成 POSCAR。源文件及生成记录带 SHA-256。文件解析、人工审核和结构生成是不同的证据。

## 输入与运行

材料进程中调用 `read_parent(path, crystal_id, revision, fmt="poscar", origin="unverified")`。ASE 与 pymatgen 各自读取同一份源文件，在同一周期晶胞中按组分和占位一一核对位点。晶格矢量以 Å 为单位，行向量顺序为 a、b、c。spglib 将不同元素/占位组合视为不同类型，在显式 symprec 与角度容差下独立分析；结果存在 source 中，原始坐标与声明保留。POSCAR 没有永久原子标签。这里使用晶体 ID、修订、组分和输入分数位置生成源位点键；跨修订继承需另有依据。原输入存在重合且无法唯一分辨时拒绝导入。

在 V2 目录用 PowerShell 重现全部材料记录和三组诊断文件。目标应是新目录，生成器先在同卷独立目录工作并在成功后移入目标。两个解释器和 V1 QA 分别使用现有环境。

```powershell
$env:SFD_STRUCTURE_PYTHON = 'D:/Miniforge3/envs/low-density-steel/python.exe'
$py = 'C:/Users/lenovo/AppData/Local/Programs/Python/Python313/python.exe'
$dest = Join-Path $env:TEMP ('sfd-m331-' + [guid]::NewGuid().ToString('N'))
& $py -B examples/interface-adapter/generate.py $dest
```

## 六个接口及坐标

| 接口 | 返回值与约束 |
|---|---|
| `generate_grain_boundary_candidate(parent, interface_id=…, interface_revision=…, axis=…, angle=…, plane=…)` | 调用 GrainBoundaryGenerator.gb_from_parameters。A 为 top、B 为 bottom。记录有向 Miller 平面、上游原符号、两侧扩胞矩阵、取向、平移及边缘对齐量。当前支持有序、全周期、常规立方父胞。支持显式面内平移；非零删并阈值、真空及未实现的构造方式在生成前报错。 |
| `generate_coherent_interface_candidates(substrate, film, interface_id=…, interface_revision=…, …)` | A 为 substrate、B 为 film。遍历 CoherentInterfaceBuilder 在公开参数限定下枚举的全部 termination 和 ZSL 候选，逐个 get_interfaces。按所选版本记录 termination 的切割偏移；这个偏移取自该版本的私有映射，升级前必须重跑定位测试。 |
| `generate_zsl_matches(film_vectors, substrate_vectors, max_area=…, max_length_tol=…, max_angle_tol=…, max_area_ratio_tol=…)` | ZSLGenerator 以 lowest=False 枚举。返回两侧原网格、约化网格、整数矩阵、面积、搜索边界和候选数。可传明确厚度的两侧表面胞原子数；只有网格时原子数返回 unknown。可用 area_budget 另限实际搜索面积；低于请求的 max_area 时，返回两套边界及截断理由，并保留实际覆盖范围内的全部匹配。单独网格匹配的“所需应变”“实际施加”“残余已测”分别记录。 |
| `build_atom_lineage(raw, crystal_a, crystal_b, candidate_id=…)` | 从后端提供的逆映射证据构造身份及位移记录。返回逐原子 lineage、结构 sites、displacement_log。一个源映像被多个输出争用时，所有相关自动继承都暂停。 |
| `normalize_interface_output(raw, parent_a, parent_b, qa_options=…)` | 统一包装两个生成路径，登记完整参数、父胞、派生坐标、属性、占位、操作、来源、选定版本和哈希，同时执行结构 QA。 |
| `validate_interface_candidate(candidate, source_paths={"A":…, "B":…}, …)` | 对显式提供的文件独立取哈希；检查结构与身份、方向、周期距离等 14 项。返回含原子 ID、周期移位和判据的报告。保存的候选记录只能处于人工待审状态。 |

两侧分别记录从父相笛卡尔列向量到输出坐标的主动仿射映射 `x_out = M x_parent_image + t`。这里 `x_parent_image = (f_parent + image_shift) @ lattice_rows`。未包裹的原坐标、最终坐标及相应的笛卡尔差值均可复算。位点原像通过逆变换并逐个核验元素、占位与整数晶格等价得到；单凭距离排序不授予身份。GB 的微小坐标重建残差来自上游分数坐标舍入，残差及容差逐候选登记。共格路径先在保留源标签的未约化 slab 中核定原点，再核实约化/扩胞、正交化、film 翻向及堆叠。保留完整矩阵、翻向与独立的正旋转部分；相对于原始常规胞，表面原胞允许出现非整数系数。

`atom_lineage_id` 由 side、晶体 ID、晶体修订、父位点及整数映像决定。`derived_atom_id` 再绑定界面候选；候选内输出数组重排不会改变它。单一标签的多个输出可能是不同的合法周期映像。歧义/缺失时保留所有匹配选项及观察位置，父身份置空。对于坐标、组分、侧别完全相同且在现有证据中不可区分的观察，抛出携带观察记录的 AmbiguousObservations，避免给两条不可区分的记录分配永久身份。`operations` 允许同一行同时记录周期派生、应变、变换和平移。经显式登记的删除形成独立 tombstone，包含原位点、映像、原因与变换。示例没有删除原子。

## 核验结果

| 合成候选 | 位点 / 映射 | 几何与接触 | 结构 QA |
|---|---|---|---|
| [Σ3](../examples/interface-adapter/records/sigma3.json) | 48/48 可追溯 | [111]、(111)、60°；最近距离 2.82842 Å | pass |
| [Σ5](../examples/interface-adapter/records/sigma5.json) | 80/80 可追溯 | [001]、(310)、36.86990°；4 对跨界短接触，最短 1.26491 Å，Cu–Cu 局部母相参考 2.82843 Å | blocked |
| [共格构造样例](../examples/interface-adapter/records/coherent-t0-m0.json) | 8/8 可追溯；四个上游标签各重复两次 | Cu/Ni 两侧独立登记；这两个纯元素父胞无法给出 Cu–Ni 交叉元素参考距离 | requires_confirmation |

三种样例的科学审查均为 pending。附带标记的图是正交投影；虚线位于两侧相邻原子层正中，箭头是界面法向。Σ5 圈出其中一对实际未跨图幅的最短接触，记录中的其他接触保留了相邻周期单元信息。共格示例圈出两个可追溯到同一父位点的映像。该图不证明热力学稳定性或实际材料的共格关系。[三组图的渲染证据](../examples/interface-adapter/diagnostics/verification.json) · [Illustrator 与终稿 PDF 实测](../examples/interface-adapter/diagnostics/editor-qa.json)

选择 8 位点候选是为了与先前审计的示例对照。在 32 Å² 搜索范围内，该终止面策略的 14 个实际候选均有独立完整记录。另用 4.08 和 4.00 Å 方网在 25 Å² 范围内运行搜索，3% 长度容差为 1 个匹配，0.5% 为 0 个；薄膜相对基体的自然差约 +2%，所需薄膜长度变化约 −1.96078%。几何搜索结果只适用于该预算及容差。另存 SubstrateAnalyzer 的 Green–Lagrange 对照，没有提供弹性张量。[候选索引](../examples/interface-adapter/records/index.json) · [ZSL 与独立应变对照](../examples/interface-adapter/records/zsl.json)

短接触按元素组合、端点对应的母相局部近邻、占位及周期性检测。默认候选阻断比例 0.75、提示比例 0.90 是合成控制的筛查策略，有可追溯依据时可显式传入。精确重合单独阻断。异种元素缺参考、映射有歧义、缺输入实物哈希等进入待确认。高度倾斜晶胞的最近映像计算有显式搜索预算，超预算的距离待确认。

## V1 来源与编辑终端

诊断图读取 V1 的造型与材料边界规则；同一 ROI 的几何回归直接使用 [V1 源图](../../steel-scientific-schematics/examples/grain-boundary-zoom.svg) 及 V2 Affine。终稿实物调用 V1 的三个 Nature QA 脚本，原脚本、来源 manifest 和 Apache-2.0 许可保留在 V1。运行时 PyMuPDF 另有自身许可。适配说明 nature-figure-qa.md 的登记哈希与本地内容不符，本阶段未迁移该文档。单面板实物的跨面板对齐结果为 NOT APPLICABLE。再次精修应将 AI/SVG/PDF 另存，并关联候选与文件哈希。
