# M3.3.4 相界面与析出相诊断

本组六图以两份合成 FCC POSCAR 为母结构。A 使用 Cu 元素标签和 4.00 Å 晶格参数，B 使用 Ni 标签和 4.08 Å 参数。两者均为软件夹具。所有归档数据的科学审查保持 `pending`。[生成脚本](generate.py) · [内容寻址目录](output/records/catalog.json) · [组件与契约](../../components/phase-precipitates/README.md)

| 诊断内容 | 可编辑原图 | 两个渲染器 |
|---|---|---|
| 基体与球状析出相，直径 8 Å | [SVG](output/diagnostics/sphere.svg) | [Chrome](output/diagnostics/sphere-chrome.png) · [sharp](output/diagnostics/sphere-sharp.png) |
| 基体与片状析出相，14 × 9 × 2 Å | [SVG](output/diagnostics/plate.svg) | [Chrome](output/diagnostics/plate-chrome.png) · [sharp](output/diagnostics/plate-sharp.png) |
| 共格候选，端面位点配准 | [SVG](output/diagnostics/coherent.svg) | [Chrome](output/diagnostics/coherent-chrome.png) · [sharp](output/diagnostics/coherent-sharp.png) |
| 半共格候选，配准区与错移区 | [SVG](output/diagnostics/semicoherent.svg) | [Chrome](output/diagnostics/semicoherent-chrome.png) · [sharp](output/diagnostics/semicoherent-sharp.png) |
| 非共格候选，独立取向的理想面网 | [SVG](output/diagnostics/incoherent.svg) | [Chrome](output/diagnostics/incoherent-chrome.png) · [sharp](output/diagnostics/incoherent-sharp.png) |
| 位错叠加及同一对母相的片状包络插图 | [SVG](output/diagnostics/misfit-overlay.svg) | [Chrome](output/diagnostics/misfit-overlay-chrome.png) · [sharp](output/diagnostics/misfit-overlay-sharp.png) |

## 共格候选的数值复核

使用既有材料环境实际调用 pymatgen `ZSLGenerator`、`SubstrateAnalyzer`、`SubstrateMatch` 和 `CoherentInterfaceBuilder`。读取两侧原始结构，保留 ASE 与 pymatgen 的原子、晶格及坐标核对和 spglib 对称性分析记录。来源收据包含原始哈希、运行版本、搜索边界以及候选索引。[共格数据及 QA](output/records/coherent.json)

- 在 `max_area=32 Å²`、长度容差 0.03 的 builder 搜索中获得 14 个候选，独立 analyzer 对应到 `match_index=5`。两侧在各自原始面内基下的行超胞矩阵均为 `[[0,-1],[2,1]]`。自然面积分别为 16.0000 和 16.6464 Å²。
- 在共同的正交参考系、A→B 列向量约定下，两个主伸长均为 1.02。自然 Green–Lagrange 应变为 `diag(0.0202, 0.0202)`。从输出结构复算，A 的施加应变在舍入精度内为零，B 的两个对角分量均约为 −0.01941560938。残余 Green–Lagrange 张量的最大绝对分量约为 2.22 × 10⁻¹⁶。应变分配采用生成结构的实际结果。
- 16 个派生位点保留父原子和周期映像。两对相向占据位点的最大横向配准误差约为 1.73 × 10⁻¹⁶ Å。64 对跨界距离的周期检查完整，最短距离为 2.00 Å。Cu–Ni 异种近邻参考距离及其适用条件待补，因此几何分类为 `coherent_candidate`，总 QA 为 `requires_confirmation`。

## 半共格与非共格对照

半共格对照以 FCC (001) 的面内重复矢量构造理想条带。沿位错线的重复长度一致，横向保留自然晶格间距。基体 51 个重复与另一侧 50 个重复对应 144.249783 Å。给定半个重复的相位偏置后，检查两个局部配准中心及三个指定错移位置。显式 M3.2 位错沿 [110]，其 Burgers 矢量为基体的 ½[1 −1 0]。图中的线和箭头可分别编辑。该模型缺少原子分辨的位错核心。插图中的有限粒子使用独立尺度，仅绑定同一对晶体来源。[半共格数据及 QA](output/records/semicoherent.json)

非共格对照保持两侧自然晶格和零施加应变。构造给出有理节距比 51/50 与精确旋转参数 (2, 1)/√5，可检验不存在共同的非零面内平移。在 17 × 17 个采样位点中有 7 个落入 0.23080 Å 的配准范围，没有相邻连续配准行。分类仅适用于这一理想构造。该判断使用显式结构依据，与 ZSL 有界搜索是否找到解相互独立。[非共格数据及 QA](output/records/incoherent.json)

## 可编辑性、证据与适用范围

两张形貌图引用相同母晶体记录，改动尺寸或外形取向只作用于形貌包络。只有具有结构或原子选区依据的模式才绘制原子。共格图从归档的 16 个位点展开面内周期映像，每个可见原子可追溯到实际父晶体、父位点及相应映像。[球状粒子](output/records/sphere.json) · [片状粒子](output/records/plate.json)

每组预览使用 188 × 108 mm 画布，按 152.4 DPI 输出 1128 × 648 px。渲染报告保存每个 SVG 和两张 PNG 的 SHA-256、版本、前景交并比与误差。Illustrator 验证使用独立副本，对应源 SVG 的哈希，分别检查打开和另存 AI 再打开后的原生文字、可编辑几何、箭头和栅格数。[双引擎收据](output/diagnostics/render-qa.json) · [Illustrator 收据](output/diagnostics/illustrator-qa.json)

当前证据支持模型内部的几何与来源复核。真实析出物成员身份、界面能、热力学稳定性及真实界面的结构分类，均需相应的实验或计算证据。

## 本次交付实测

V2 在两个既有 Python 环境分工运行，原 355 项测试及新增 46 项全部通过。V1 数据图 98 项、机理图 23 项全部通过。共 522 项，失败、错误和跳过均为零。

Chrome 158.0.8127.37 与 sharp 0.35.5 / librsvg 2.63.2 均实际绘制了六张图。跨引擎前景交并比为 0.8914–0.9668，前景归一化平均绝对误差为 0.0165–0.0677。Illustrator 30.1.0 实际打开六份 Explicit SVG，另存 AI 并重新打开。六份图均通过原生路径和文字检查，球状及片状图的基体引线也保留可编辑性。共格图有 112 个独立原子视图，对应 16 个派生位点及其面内周期映像。

从原始输入独立重建，所有科学记录及六份 SVG 的 SHA-256 均与交付文件一致。12 张 PNG 中 11 张逐字节相同。球状图的 Chrome 输出有 2 个像素出现最大 1/255 的通道差异，两次前景包围框、前景像素数和跨引擎交并比相同。
