# 界面科学验证与二维错配张量

本模块核对基体 A 与薄膜 B 的一组已配对面内重复基矢。每次比较都需要指定侧别、基底、单位、取向配准和构造状态。同一材料可以有多个超胞候选，记录按候选身份连接。[完整诊断数据](../examples/interface-validation/diagnostic.json) · [案例解读](../examples/interface-validation/REPORT.md)

## 从结构文件到二维张量

ASE 和 pymatgen 的两条三维面内矢量按行存储，长度为 Å。选定右手正交框架 `(ex, ey, normal)` 后，令 `P` 的两行为 `ex, ey`。将输入行矩阵 `V` 显式转换为二维列矩阵 `P @ V.T`。原点记录在框架中，基矢作为位移矢量不受平移影响。两侧输入必须已经建立对应关系。后端桥接记录两侧从母相方向到共同界面法向的正旋转，保留面内方位；法向反平行时，绕已登记的 `ex` 轴转 180°。所有给物理变形使用的二维基底和梯度均要求正行列式。

| 量 | 映射与参考配置 | 输出解释 |
|---|---|---|
| 自然错配 | `F0 = B0 @ inv(A0)`，A0 → B0 | `C0 = F0.T @ F0`，`E0 = (C0-I)/2`；均在 A 的未变形参考配置中表示 |
| 施加变形 | `FA = A1 @ inv(A0)`，`FB = B1 @ inv(B0)` | 每侧用各自的未变形重复胞作参考。计划值与实测构造值分别保存 |
| 残余错配 | `Fres = B1 @ inv(A1)`，A1 → B1 | 同时检查两侧最终基矢的绝对差、`Fres-I` 和实际输出晶胞 |

主伸长取 `F` 的奇异值 λ，主 Green–Lagrange 应变为 `(λ²−1)/2`。工程伸长是 `λ−1`。面积比为 `det(F)`，面内剪切和两条基矢的夹角变化单独登记。公共旋转保持面积比和主应变，张量分量按坐标旋转变换。自然映射和反向匹配映射具有不同的参考配置；两者应分别复算。

`calculate_natural_mismatch`、`calculate_applied_strain`、`calculate_residual_mismatch` 和 `allocate_strain` 接收二维列矩阵。裸数组计算的状态只表明已根据所给基底计算。候选验证另查构造前后的坐标和来源。数值过程检查条件数、面积可表示性、张量的有限性与正定性。接口及实现见[二维应变](../scripts/interface_strain.py)。

## 应变分配

| 计划 | 共同重复胞 | 适用条件 |
|---|---|---|
| 基体固定 | A0 | A 的应变为零，B 从 B0 变形到 A0 |
| 薄膜固定 | B0 | B 的应变为零，A 从 A0 变形到 B0 |
| 几何共同承担 | 对 `F0 = R U` 取半转角及半对数主伸长，以 `R_half U_half A0` 为目标 | 无弹性常数时的几何计划。相对转角恰为 180° 时按正法向取 +90° |
| 弹性加权共同承担 | 对两个平坦的各向同性等双轴膜，最小化 `Σ Aᵢ tᵢ Mᵢ εᵢ²` | 两侧都须提供平面应力双轴模量 M、未变形厚度 t、来源及应变适用上限。Aᵢ 是各自未变形重复胞的面积 |

弹性模型只接受同向等双轴伸缩。其能量以 GPa·Å³ 表示，采用工程应变的二次近似。候选的报告单列几何计划、合成弹性控制和已由原子坐标证实的实际变形。向报告添加真实材料的优化结论还需要适用于该材料、取向、厚度与温度的弹性输入。

## 超胞、第三方与实物核对

1. 在 pymatgen 的**行约定**下核对 `V_super = M @ V_primitive`。等价列写法为 `L_super = L_primitive @ M.T`。分别保存枚举的整数 HNF、约化后重标基的整数矩阵、两侧重复面积、长度和夹角。整数重标基可能反转有序基的法向；通过有符号矩阵及实际约化结果核对。三维 slab 扩胞、界面输出晶胞和二维变形分别记录。
2. 裸 ZSL 搜索只产生几何匹配。SubstrateMatch 给出的匹配应变以薄膜为参考。按所用版本恢复其 IEEE 变换，投到登记的薄膜框架，再和独立复算的 B0 → A0 张量比较。SubstrateAnalyzer 对照枚举与 builder 使用的面内原胞可以不同；只有两个母相都满足同一整数等价变换的候选才共享该对照。[pymatgen 界面 API](https://pymatgen.org/pymatgen.analysis.interfaces.html)
3. 对实际输出结构，依赖 ASE 的晶胞坐标运算和 M3.3.1 的父位点与周期映像，分别从 A、B 的原子位置差拟合面内变形。拟合得到的两个面内重复胞分别与输出晶胞比较。原样例缺少第二个独立面内方向时，记录原问题的秩，额外使用堆叠前扩大的带标记 slab 复核。拟合对象、残差和容差均进入报告。[后端交叉验证](../scripts/interface_match_provider.py)
4. 每个构造候选按 ID、派生结构摘要、逐原子来源摘要及两份输入摘要重新关联冻结记录。独立检查分别给出匹配、自然错配、施加应变、残余错配、超胞、跨界几何、参考距离、来源及复算状态。任何阻断保留计算证据。科学签核为 `pending`。[匹配 QA](../scripts/interface_match_qa.py)

## 跨界距离与旧资产

跨界距离按元素、占位、两侧母相局部近邻和周期性检查。保留父相结构、温度（可为 unknown）、距离来源和适用范围。缺少异种元素对依据时，参考距离返回 `requires_confirmation`。可供比对的外部参考须带源结构、可复验哈希、对应位点和适用性说明。合成夹具的阻断与提示比例沿用 M3.3.1，分别为母相参考距离的 0.75 和 0.90。几何预检未计算界面自由能。[参考距离策略](../scripts/interface_distance_reference.py)

本轮沿用 V1 的 [figure-craft.md](../../steel-scientific-schematics/references/figure-craft.md) 和 [materials-checks.md](../../steel-scientific-schematics/references/materials-checks.md)，保持诊断图的观察方向、尺度和模型标识。V1 的三个 Nature QA 脚本经 [M3.3.1 编辑与排版适配器](../examples/interface-adapter/verify_editing.py) 检查冻结诊断图的实际 PDF 和面板清单。单面板的跨面板对齐标为不适用。材料与排版的审核各自记录。

## 复现

从 V2 目录在 PowerShell 执行下列命令。生成器重新读取冻结 POSCAR 并调用本机已有的材料环境，输出文件须为新路径。

```powershell
$materials = 'D:/Miniforge3/envs/low-density-steel'
$env:PATH = "$materials/Library/bin;$env:PATH"
$out = Join-Path $env:TEMP ('sfd-interface-' + [guid]::NewGuid().ToString('N') + '.json')
& "$materials/python.exe" -B -X utf8 examples/interface-validation/generate.py $out
```
