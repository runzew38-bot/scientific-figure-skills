# 析出相形貌与晶体取向

`build_precipitate` 接受两个已有 CrystalStructure v1 记录和独立的外形定义。外形来源保存在 `source`。析出相和基体晶体分别按 ID、修订和整个结构记录的 SHA-256 引用，结构文件原有的来源分类和原始文件 SHA-256 保留在各自的 CrystalStructure 中。构建返回含逐项 QA 和绑定摘要的 PrecipitateSpec。源码与契约见 [precipitate_model.py](../scripts/precipitate_model.py)、[phase_orientation.py](../scripts/phase_orientation.py) 和 [PrecipitateSpec v1](../contracts/precipitate-v1.schema.json)。

## 给定长度与边界

`length`、`width`、`thickness` 是局部 x、y、z 方向上的**全尺度**，要求有限、有序、正值。`dimensions.unit` 支持 angstrom、nm、um。代码换算成 Å，局部边界以包围盒中心为原点。`morphology_parameters.shape_rotation` 将局部形貌坐标的列向量主动旋转到基体笛卡尔坐标，未指定时三个坐标轴对齐。矩阵第一列给出局部 x 轴。球形及长度等于宽度时，长轴方向无唯一性。

| morphology | 三维边界 |
|---|---|
| spherical | 三个相等全径的球面 |
| ellipsoidal | 三个指定全径的椭球 |
| plate | 有限厚度椭圆柱，厚度小于宽度 |
| lath | 沿 x 延伸的矩形棱柱，长大于宽且宽大于厚 |
| prism | 默认六棱柱，也接受上下对应的显式凸棱柱 |
| faceted | 来源明确的凸多面体，显式给出面与顶点 |
| custom | 当前支持显式闭合凸多面体 |

多面体 `boundary` 使用 `kind="polyhedron"`、`source`、`vertices_angstrom` 和 `faces`。面使用从外部看逆时针的零基顶点索引。校验顶点范围、面平整性与凸性、边的两侧配对、闭合拓扑及与输入尺寸的一致性。凹面网格需另有边界实现，当前契约会阻断。球面和椭球使用 `kind="ellipsoid"`，板状使用 `kind="elliptic_cylinder"`。这些解析边界由全尺寸定义。

## 晶体坐标与几何用途

| geometry_mode | 位点、来源和可支持的读法 |
|---|---|
| morphology_envelope | 只显示外形。晶体可以省略，两项原子引用均为空。 |
| structure_projection | 投影已有 file_backed 或 ideal 结构的源位点，保留每个 atom_id、占位与坐标。只有实验报告来源的结构可以标注为实验报告位点。 |
| atomistic | 对已有 M3.3.1 界面候选，显式提供侧别、所选 derived_atom_id 列表及选择的 origin、locator、method。按原候选复算源位点、谱系、坐标与修订。记录这是一组用于局部展示的所选坐标，位点与析出相包络的关联仍待证实。 |

合成候选保留合成或理想模型身份。有限几何要求独立尺寸和边界依据。生成器中的整层、界面或相同元素的所有原子，单凭侧别及成分不能证实实验析出相。结构文件、理想晶体和概念来源沿用 CrystalStructure 的既有分类。科学审阅始终独立登记为 pending。

档案重新渲染时，`verify_precipitate_binding(spec)` 检查规格及已存 QA 的完整性。`validate_precipitate(spec, matrix=..., precipitate=..., candidate=..., resources=..., source_paths=...)` 可复算资源身份；原始文件选填 `source_paths={"matrix":..., "precipitate":...}`，若提供会重新读取并核对字节摘要。普通记录摘要无法证明实验身份。有限网格、原子映射和 OR 各自有独立的检查状态。

## 有索引的取向关系

两相分别给定晶面 `plane=[h,k,l]` 和面内晶向 `direction=[u,v,w]`，并指明角色、变体编号与来源。`orientation_matrix` 是析出相笛卡尔列坐标到基体笛卡尔列坐标的主动旋转。如果两侧已有从父坐标到实验室的旋转，则相对旋转为 `R_matrix.T @ R_precipitate`。这个旋转独立于形貌的 `shape_rotation`。

直接晶格的 a、b、c 作为矩阵 L 的行。晶向向量是 `L.T @ uvw`，晶面法向正比于 `solve(L,hkl)`。检查 `h*u+k*v+l*w=0` 后，以单位晶向 d、单位法向 n 和 n×d 建立右手坐标系。将析出相的三个有符号基向量逐一对齐到基体得到指定变体的理想旋转。输入两个独立取向时，报告晶面法向夹角、晶向夹角，以及实给相对旋转与理想有符号变体之间的 SO(3) 主转角。这里的误差用于指定变体，未做跨变体或晶体对称群的最小化。默认比较容差为 1°，可以通过 `evaluate_orientation_relationship(..., tolerance_deg=...)` 指定。该数值只用于程序比较。

| 选定示例 | 第一方的 (hkl)、[uvw] | 第二方的 (hkl)、[uvw] |
|---|---|---|
| K–S | fcc (111)，[−101] | bcc (011)，[−1 −1 1] |
| N–W | fcc (111)，[2 −1 −1] | bcc (011)，[0 −1 1] |
| Baker–Nutting | bcc (001)，[110] | B1 (001)，[100] |

K–S 和 N–W 示例采用 DAMASK 公开的 cF→cI 有符号变体定义。代码使用独立的基向量对齐计算。Baker–Nutting 取自出版商摘要明确列出的 α/B1 面和晶向对应。文献用于定义取向习惯，不能鉴定待绘试样。[DAMASK 变体表](https://damask-multiphysics.org/_modules/damask/_crystal.html) · [α/B1 的 Baker–Nutting 对应](https://www.sciencedirect.com/science/article/pii/S0921509301017294)

`exemplar_relationship(name, matrix_role=...)` 明确指定哪一方是基体。其它有索引的变体可直接传入，保留原始索引符号与相角色。命名关系在常规立方基上检查晶面族、晶向族、占位及中心化，B1 还要验证两个不同的 fcc 子点阵。当前命名检查适用于常规晶胞；原胞、超胞和畸变基必须先以有来源的变换转换并记录，或显式使用 custom 对应。`custom` 接受一般非正交晶胞。`unknown` 保留待确认状态，绘图外观不会决定取向关系。
