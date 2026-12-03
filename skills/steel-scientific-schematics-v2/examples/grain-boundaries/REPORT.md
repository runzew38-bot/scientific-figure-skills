# M3.3.3 晶界诊断记录

四个算例共用 M3.3.1 的合成 FCC Cu 母胞，晶格常数为 4.00 Å。pymatgen 生成未弛豫候选，ASE 独立复核母胞读入、坐标与占位，spglib 按母胞组成记录对称性候选。运行版本为 pymatgen 2026.5.4、pymatgen-core 2026.7.31、ASE 3.29.0、spglib 2.7.0。原子、平移和周期映像的完整记录可从[候选索引](output/records/index.json)追踪到源文件。历史 Σ3、Σ5 的完整候选与 M3.3.1 归档相同。

| 生成结构 | 轴与角度 | 位点数 | 最短跨界距离（Å） | M3.3.1 结构 QA | M3.3.3 晶界 QA |
| --- | --- | ---: | ---: | --- | --- |
| Σ3 FCC 孪晶 (111) | [111]，60° | 48 | 2.828426 | pass | requires_confirmation |
| Σ5 对称倾斜 (310) | [001]，36.869898° | 80 | 1.264911 | blocked，4 对短接触 | blocked |
| Σ13 对称倾斜 (510) | [001]，22.619865° | 104 | 0.784464 | blocked，8 对短接触 | blocked |
| Σ5 扭转 {001} | [001]，36.869898° | 80 | 2.190890 | warning | requires_confirmation |

距离均考虑周期边界，参考母相 Cu–Cu 最近邻为 2.828427 Å。历史 Σ5 最短原子对之一为 B 侧 `atom-3d02b5cf436b7148e9c49495` 和 A 侧 `atom-d98d50bb3a53e9589139982b`，其父晶周期映像分别为 [1, −5, 0] 和 [0, −1, 0]。图中高亮实际位于当前观察窗内的一对。所有候选保留原子。四个化学终止均未知，四份科学审查均为 `pending`。对结构能量、松弛或实验实现尚无独立证据。

Σ3 的 [111] 轴与 (111) 法向平行。检验 FCC 原胞的 CSL 指数、两侧 {111} 面和晶格镜面关系后，可识别该孪晶。使用等价立方晶轴重标，记录还给出了面内 [−1 0 1]、70.528779° 的对称倾斜表示。四个候选的二维面内周期匹配均通过 M3.3.2 复算。残余 Green–Lagrange 张量的最大绝对分量约为 6.45×10⁻⁸。Σ5 倾斜和 Σ13 倾斜仍因局部短接触被拦截。独立的额外探针 Σ5 (210)、53.130102° 在本机设置下产生左手晶胞，已排除在交付的四个候选之外。

## 绘图与编辑实测

| 图 | SVG | Chrome PNG | sharp PNG | Illustrator 重开后的可编辑原子图元 |
| --- | --- | --- | --- | ---: |
| Σ3 孪晶 | [SVG](output/diagnostics/fcc-sigma3-twin.svg) | [PNG](output/diagnostics/fcc-sigma3-twin-chrome.png) | [PNG](output/diagnostics/fcc-sigma3-twin-sharp.png) | 98 |
| Σ5 倾斜 | [SVG](output/diagnostics/fcc-sigma5-tilt.svg) | [PNG](output/diagnostics/fcc-sigma5-tilt-chrome.png) | [PNG](output/diagnostics/fcc-sigma5-tilt-sharp.png) | 168 |
| Σ13 倾斜 | [SVG](output/diagnostics/fcc-additional-tilt.svg) | [PNG](output/diagnostics/fcc-additional-tilt-chrome.png) | [PNG](output/diagnostics/fcc-additional-tilt-sharp.png) | 160 |
| Σ5 扭转 | [SVG](output/diagnostics/fcc-twist.svg) | [PNG](output/diagnostics/fcc-twist-chrome.png) | [PNG](output/diagnostics/fcc-twist-sharp.png) | 189 |
| Σ5 局部放大 | [SVG](output/diagnostics/boundary-local-zoom.svg) | [PNG](output/diagnostics/boundary-local-zoom-chrome.png) | [PNG](output/diagnostics/boundary-local-zoom-sharp.png) | 183 |
| Σ3 与理想螺型位错 | [SVG](output/diagnostics/boundary-dislocation.svg) | [PNG](output/diagnostics/boundary-dislocation-chrome.png) | [PNG](output/diagnostics/boundary-dislocation-sharp.png) | 210 |

图元数包含观察窗内的周期映像和局部放大副本。图中每个原子可沿 SVG 元数据追溯至候选原子、父晶位点和周期映像。位错图使用另行定义的 M3.2 理想螺型位错，Burgers 矢量为 ½[1 −1 0]，原始位错身份保留。该叠加只显示几何相容的位错线、核心和矢量。没有据此识别新的界面缺陷。[位错定义与坐标](output/records/overlay.json)

Chrome 158.0.8127.37 和 sharp 0.35.5 / librsvg 2.63.2 均生成 1128 × 648 px、152.4 DPI 的 PNG。六组墨迹交并比为 0.872–0.928，墨迹区域归一化平均绝对误差为 0.041–0.074。阈值沿用 M3.3.1。独立重建的六张 SVG、十二张 PNG 及候选科学记录逐字节一致。Chrome 打印的 PDF 带运行元数据，重复导出的页面、矢量、文本和字体检查结果一致。[双引擎检查与哈希](output/diagnostics/render-qa.json)

Illustrator 30.1.0 实际导入六张 SVG，分别保存为原生 AI，关闭并重新打开。检查覆盖逐原子路径平移和还原、文字可编辑性、源图中的方向箭头，以及放大图的无方向引线和边框。六份重开记录均未发现光栅图元。SVG 的来源属性保存在工程源文件中。AI 检查按导入后的具名原生路径追踪图元。[Illustrator 往返记录](output/diagnostics/illustrator-qa.json)

局部放大诊断使用 2.6 倍，其母图与细节图共用投影。原 V1 示例为 3.75 倍。局部放大 PDF 实测页面约 188.045 × 107.950 mm，含 384 次矢量绘制、261 个文本段、两款嵌入字体，位图数为零。PDF 对象级编辑身份尚未逐项验证。[局部放大 PDF](output/diagnostics/boundary-local-zoom.pdf) · [V1 迁移与坐标核验](../../references/grain-boundary-zoom-migration.md)

## 回归与复现

以提交 `4ec6df10a6c6dbd1af18f26999d029548785601b` 的 314 项 V2、121 项 V1 作基线。本轮 V2 共 355 项，其中新增 41 项。主机 Python 3.13.15 运行 291 项，材料 Python 3.12.14 运行 64 项，用例按 ID 去重。V1 的实测数据绘图 98 项、机理绘图 23 项全部通过。合计 476 项，失败、错误和跳过均为零。六张 SVG 的标签按 SVG 空白折叠规则核对，在 Illustrator 导入及 AI 重开后均能逐项匹配。
