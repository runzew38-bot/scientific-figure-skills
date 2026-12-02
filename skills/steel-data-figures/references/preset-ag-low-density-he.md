# A/G 低密度钢氢脆课题绘图预设

仅在 A/G 课题或用户明确启用本预设时使用。用 [课题样式与导出](../assets/ag_plot_preset.py) 的 `ag_style(mode)` 和 `export_ag_figure(...)`，复用 `style_presets.style_context('steel')`、共享字体检测、固定画布导出和 [render-qa](render-qa.md)。图形编排沿用 [材料绘图配方](material-recipes.md) 的数据约定。后台为 Matplotlib。

| `mode` | 字体与尺寸 |
|---|---|
| `journal_en` | 英文。Arial，`single` 为 85 mm，`double` 为 170 mm。用 `figure_size(width, height_mm)` 固定实际输出宽度。 |
| `thesis_zh` | 中文。Times New Roman 用于西文与数字，按共享工具实际检测选择可用中文字体。宽度按论文版面选择。 |

四面边框闭合。主图、子图和局部放大插图默认只显示左、下朝内的主次刻度，上、右两侧均关闭（等效于 `tick_params(which='both', top=False, right=False)`）。双纵轴、双横轴等确有需要的图型可在对应轴上单独开启。背景无网格，图例无外框。样式为类 Origin / Acta Materialia 的课题约定。缺指定字体或必要字形时先报告。真实图的 `font_text` 传入实际标签用于检测。

- 带点曲线和分组散点的首尾点与左右边框各留至少 5% 的轴宽。线性轴用 `pad_scatter_limits(ax, leftmost, rightmost)`，传入横向错位后的最外端点。默认预留 8% 给点中心，标记较大时按实际边缘加宽。
- 堆叠 XRD 主图和插图隐藏纵轴刻度与数字。主图只保留 `Intensity (a.u.)` 轴标题，偏移在图注交代。设好插图的谱线强度范围后调用 `style_stacked_xrd`，从最高谱线向上留 15% 的轴高。κ、γ 等标注用 `XRD_PEAK_LABEL_Y` 放在插图框内。
- 相对延性损失用 `Relative ductility loss, I_HE (%)`，定义为 `100 × (EL₀ − EL_H) / EL₀`。绝对损失用 `Ductility loss, ΔEL (pp)`，定义为 `EL₀ − EL_H`，其中原延性量以百分数表示。采用同一延性定义和可比的未充氢参照，图注注明参照和计算口径。绘图从 `DUCTILITY_LOSS_LABELS` 取与数据对应的标签。
- TDS 拟合面板用 `TDS_CORRECTED_STYLE` 绘制去基线信号，即单个空心圆点，不连线。总拟合用 `TDS_TOTAL_FIT_STYLE` 画实线并叠加在点上；分峰另标。

| 编码维度 | 规则 |
|---|---|
| 板号 | A 深蓝 `#173E6C`、圆形。G 砖红 `#B65242`、方形。用形状或直标辅助灰度阅读。 |
| 充氢状态 | 未充氢实线，充氢虚线。基线和拟合组分另标模型身份。 |
| 处理状态 | S0 空心，SA 实心。只在确有该状态字段的图上编码。 |
| 分组比较 | 保留每个独立实测点，叠加均值 ± 样本 SD，图注明确各组 n 和重复单位。单个独立值只画单点。 |

| `delivery` | 交付 |
|---|---|
| `draft` | 只交付固定画幅 600 dpi PNG 与绘图脚本。跳过全套 QA，不生成 manifest，不改 `RESEARCH_STATE`。 |
| `pub` | 固定画幅 600 dpi PNG、矢量 PDF、独立 `.gray.png`、图注与 `.render-qa.json`。结合实际成图打开彩色和灰度文件，检查编码、刻度、裁切与覆盖；核对矢量和物理宽度。 |

绘图脚本使用本技能的 `scripts/` 和 `assets/` 导入路径，在 `with ag_style(mode, font_text=实际标签)` 内构图和导出。对真实文件保留原始数据、来源和独立试样身份，模型、基线、峰位、延性损失及其定义使用经确认的分析输入。合成 CSV、图面和图注均标明 `synthetic`，与真实数据分开保存。
