# 晶体结构和晶格组件 v1

## 结构记录

[CrystalStructure v1](../contracts/crystal-structure-v1.schema.json) 独立于五项场景契约。SceneSpec 将结构作为组件的 `geometry.parameters.structure` 传递。结构库校验单位、分数与笛卡尔坐标的一致性、右手基矢、位点身份和占位总和。校验和渲染均使用库内版本化的契约。

| structure_type | evidence_status | 来源和用途 |
|---|---|---|
| `file_backed` | `parsed_input` | 记录文件 SHA-256、文件名、格式、解析器及实测版本。origin 区分 experimental_reported、computed、synthetic_fixture、unverified。实验归属须由提供者给出，解析仅确认读取了该文件。 |
| `ideal` | `defined_model` | 记录理想模型定义、原型出处及参数来源。BCC/FCC 明确给出 a，HCP 明确给出 a、c；元素须明确指定。 |
| `conceptual` | `schematic` | 记录概念设计来源。可保存示意位点，三个定量晶格组件要求周期结构证据。 |

每个版本包含 `crystal_id`、`revision`、`crystal_system`、`space_group`、`pbc`、`lattice_parameters`、`lattice_vectors`、`coordinate_system` 及 `atomic_sites`。每个位点记录 `atom_id`、两种坐标、`atomic_radius` 和一组 `species[{element,occupancy}]`。同一位点可以有多个元素，占位之和小于一保留空位份额。未知的空间群、晶胞、分数坐标及物理半径用 `unknown`。必要晶体参数缺失时停止定量绘制。

基矢以 a、b、c 为矩阵的三行，使用右手笛卡尔坐标。分数坐标 f 无量纲，行向量乘法 **r = f A** 的结果为 Å。α、β、γ 分别为 b–c、a–c、a–b 的夹角，单位为度。原型匹配允许整体原点平移，渲染沿用输入原点和位点。单胞边界上重复显示的球保留同一 atom_id，另记整数 image_shift。后续位错、界面、陷阱和裂尖等组件可保存 `(crystal_id, revision, atom_id, image_shift)`，通过 `crystal_structure.resolve_atom` 在指定版本解析坐标。改版后应复核引用。

## 输入文件

从本机数据集选择已登记的文件或压缩包成员时，使用 [LocalStructureProvider 接口](local-structure-library.md) 核对来源、许可、输入哈希及解析修订。

选定包含材料库的 Python，可在当前进程设置 `SFD_STRUCTURE_PYTHON`；省略时使用当前解释器。调用 `backend_adapters.capability("ase")` 或 `capability("pymatgen")` 实测可用性。独立进程读取一个文件快照，保留原始字节及其 SHA-256，返回版本和结构记录。

```python
from backend_adapters import invoke

entry = invoke("ase", "read_structure", path="POSCAR", fmt="poscar",
               crystal_id="sample", revision="input-1", origin="unverified")
structure = entry["output"]
```

- ASE 接受 CIF、显式元素的 POSCAR、XYZ、EXTXYZ。无晶胞 XYZ 保存笛卡尔坐标和非周期状态。多帧输入、歧义占位列、不能验证的部分占位及不完整晶胞会报错。
- pymatgen 接受 CIF、显式元素的 POSCAR。使用输入声明的晶胞设置，可展开 CIF 明示的对称操作。显式提供 `symprec`（Å）与 `angle_tolerance`（度）才计算候选空间群，报告存入 `source.symmetry_candidate`。输入坐标和声明空间群独立保存。
- 混合占位 CIF 要求可核对的元素列及分数坐标。导入时逐行比较输入占位与解析后的元素份额。保留可关联的不对称单元标签和位点来源；对称等价位置没有唯一标签时使用结构内 ID。两种解析器的笛卡尔轴取向可能不同，跨解析器应核对度量、位点和母文件。
- ASE 软件采用 LGPL-2.1-or-later，pymatgen 与 pymatgen-core 采用 MIT。具体结构文件的引用和再发表权限由其来源决定，文件 SHA-256 用于追溯。仓库中的四个输入文件均为本项目的合成测试夹具。

## 组件和投影

### 空间群与晶系核对

原型要求分别为 BCC（cubic，Im-3m，229）、FCC（cubic，Fm-3m，225）和 HCP（hexagonal，P6₃/mmc，194）。每次组件校验分别核对以下证据，并继续检查度量、分数坐标基底、元素和占位。

- CIF 的 `source.declared_symmetry` 逐项保存解析到的晶系、国际编号、Hermann–Mauguin 或 Hall 标签及其值。多个并存标签都参与核验。常见空格、下标和负号记法可用于比较。旧结构记录仍可使用顶层声明；需要追查旧导入可能遗漏的并存标签时，应从原文件重读。晶系名称和旧字段的对应见 [IUCr Core CIF 字典](https://www.iucr.org/__data/iucr/cifdic_html/1/cif_core.dic/Ispace_group_crystal_system.html)。
- POSCAR 标题保存在 `source.poscar_comment`，晶系和空间群保留为 `unknown`。显式分析只写入 `source.symmetry_candidate`，其中记录候选晶系、H–M 符号、空间群号、`symprec_angstrom`、`angle_tolerance_deg`、pymatgen 和 spglib 版本。M3.1 旧候选的 pymatgen 版本可从其 pymatgen 适配器记录读取。
- `check_prototype(name, structure)` 返回下表所列状态。文件声明、候选编号或符号中有明确冲突时，组件报出原型要求与冲突字段。输入文件和结构记录可保留用于追查。未经识别的记法需核实。

| 校验状态 | 含义及处理 |
|---|---|
| `matched` | 声明的晶系与空间群都匹配。理想模型需要完整元数据。 |
| `declared_group_consistent` | 文件声明的空间群已匹配，独立晶系字段仍为未知。 |
| `candidate_consistent` | 文件未声明空间群，带版本与容差的显式分析结果与原型一致，可进入既有科学审查。 |
| `requires_confirmation` | 文件缺少空间群依据。诊断 SVG 标记此状态；科学审查通过与正式渲染均要求补足依据。 |

以上状态描述元数据一致性。空间群号的识别独立于晶胞度量检查，科学审查和人工签核继续按 QAReport 执行。

`crystal_components.descriptor(id)` 返回完整库条目，`scene_registration(id)` 提取冻结 SceneSpec 允许的注册字段。库使用 `geometric_constraints` 表示几何约束，`editable_fields` 与 `source_requirements` 供编辑器读取。全部组件版本为 `1.0`。

| 组件 ID | 实现范围 |
|---|---|
| bcc、fcc、hcp | 给定标准设置、完全占位的单元素基底和相符的晶胞度量时，生成可编辑的原子、边界、基矢及可选晶面、晶向。 |
| unit_cell、atomic_plane、atomic_direction、atomic_cluster | 已登记参数、坐标、锚点、来源和编辑接口。独立渲染尚未实现；目前可在三个晶格组件中叠加晶面和晶向。 |

BCC 基底为角点和体心，FCC 为角点及三个独立面心。HCP 使用 γ = 120° 的六方基矢，分数坐标为 (0,0,0) 和 (⅔,⅓,½)，显示一个平行六面体原胞。该原点是标准 2c 表示的等价平移。原型定义见 [AFLOW BCC](https://aflow.org/p/A_cI2_229_a-001/)、[AFLOW FCC](https://aflow.org/p/A_cF4_225_a-001/) 和 [AFLOW HCP](https://aflow.org/p/A_hP2_194_c-001/)。

`camera` 是由晶胞中心指向观察者的笛卡尔向量，`up` 确定画面竖直方向。使用晶向指定观察方向时先用 `cartesian([u,v,w], lattice_vectors)` 转换。`projection` 可设为 orthographic 或 perspective，后者须显式给出位于整个晶胞前方的 `eye_distance`（Å）。三维坐标投影到以组件 origin 为中心的局部毫米坐标，经节点仿射、Panel Viewport 映射到 Figure。SVG 的 y 轴向下。

- `mm_per_angstrom` 决定放大倍率。`display_radius`（Å）只确定图形尺寸；`radius_mode="site"` 选择已有来源的位点半径。颜色、透明度和按深度排序可独立指定。球心投影和深度色阶用于示意，当前实现使用圆形字形表示原子。
- `plane={"hkl":[1,1,1],"offset":1}` 绘制 h·u+k·v+l·w=offset 与晶胞的有限面积截面。`direction={"uvw":[1,1,0],"tail":[0,0,0]}` 将从指定分数坐标起始的晶向画至晶胞边界。两种索引均采用当前基矢的三个整数分量。
- `basis_inset={"origin":[x,y],"scale":s}` 可将基矢移到独立图例位置。相同投影与相对比例仍适用。沿视线的箭头用圈点或圈叉区分朝向。
- SVG 组件组内嵌完整结构记录。原子为独立 circle，晶胞边界为保留完整端点的独立 path。每个部件有稳定 SVG ID，原子另有 atom_id 和 image_shift；晶面为 polygon，基矢和晶向标签为 text。正交轴向视图中不同深度的原子可能投影在同一点。

## 复现

从 Skill 根目录运行以下命令，输出目录宜使用新的临时目录。

```powershell
python -B examples/crystal-lattices/generate.py <输出目录>
python -B -m unittest discover -s tests -p test_crystal_library.py -v
```

[预览及双引擎记录](../examples/crystal-lattices/previews/verification.json) 包含尺寸、SHA-256、工具版本和像素比较。每种晶格提供沿 c 的平面视图及斜视正交投影。示例 a、c 为显式测试值，科学审查与人工签核保持待处理。组件不执行对称化、常规胞转换、晶格常数推断或论文结构指认。
