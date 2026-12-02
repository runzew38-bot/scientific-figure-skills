# 材料数据绘图配方

入口为 [material_recipes.py](../scripts/material_recipes.py)。这组配方消费已经分析的数据或原图，负责显示和可复现导出。UTS、I_HE、峰拟合、物相归属、尺寸测量和新统计推断仍由对应分析能力完成。Banana 图复用已有脚本。

## 五种配方

| recipe | 输入与输出 | 边界 |
|---|---|---|
| `curve-overlay` | 已有拉伸/SSRT x–y 序列叠图 | 保留采集顺序、缺口；不重算性能或改变横轴 |
| `group-comparison` | 已有 I_HE/性能重复点及可选汇总和误差 | 仅显示提供的 summary/error；不自动计算均值、误差或显著性 |
| `spectrum` | XRD/TDS 原始谱、已给模型、组分与残差 | 不拟合、扣背景或归属；可显式请求逐点观测值减给定模型 |
| `particle-distribution` | 已标定二维尺寸、试样/视场身份、明确 bins | 按试样分面；颗粒和视场数量不能冒充独立试样重复 |
| `micrograph-panels` | 原图、身份和可选明确标定 | 不生成显微组织、不默认调对比；新标尺需要可靠各向同性 pixel_size_um |

## 运行

```powershell
python scripts/material_recipes.py --input examples/material-recipes/curve-overlay.json --output output/new-curve --formats png pdf svg
python scripts/material_recipes.py --input examples/material-recipes/curve-data.csv --config examples/material-recipes/curve-csv.json --output output/new-csv --formats png
```

输出目录必须不存在。可选 `--qa` 执行图面机器检查；无机器告警不等于科学论证通过。`--grayscale-preview` 导出独立灰度 PNG 预览，不改主图。`--shared-font-path` 只用于指定共享字体后端的位置，例如隔离快照中的 `hss-shared/candidate/font_support.py`。主格式按 `--formats` 选择，不强制全部格式。

## 公共 JSON 约定

见 [纯合成示例目录](../examples/material-recipes/)。每个配置需要 `schema_version: 1`、`recipe`、`title`。演示统一声明 `synthetic_only: true`，图题带 SYNTHETIC。真实任务应明确来源，而不能沿用演示标签。

数值坐标的 `x`、`y` 对象均需 `label`、`unit`、`definition`；无量纲单位写 `1`，未知单位不能以占位值冒充。每条曲线、组或面板需 `id`、`label`、`source`、`value_origin`，并保留试样/测试状态信息。`status: review` 要有 `status_reason`，可加 `review_resolution`，不会被永久拦截或洗成 ready。`blocked` 数据只能在显式 `diagnostic: true` 中显示，并带诊断标记。

数字必须有限；JSON 缺失写 `null`，不能写非法 NaN。CSV 的空格、NaN、NA、N/A、null 解析为缺失。曲线缺口在图中断开，不跨接，不排序、不平滑、不补点、不归一。CSV 需 UTF-8/UTF-8 BOM，列名唯一，通过 `x_column`、`y_column`、`where` 显式选列与样本；`where` 精确匹配，不改变选中行的顺序。

缺口两侧若只剩一个有效观测，以小圆点显示该孤立观测，仍不跨接缺口；原始单谱和普通连续曲线沿用线形；带总模型的谱图使用下述观测点样式。可用 `size_inches: [宽, 高]` 指定正数画布尺寸，该设置随 `reproduce.json` 保留。dpi 和请求格式仍由命令行指定，物化再现时需沿用命令。

默认画布适合简短标题。较长标题，尤其单图面板中的 SYNTHETIC/DIAGNOSTIC 标题，可能超出默认宽度；保留原标题，使用 `--qa` 检查并显式增加 `size_inches`，或先人工分行，再检查实际导出。默认不会删字或声称任意标题均已排版合格。

## 特定输入

- 拉伸/SSRT 叠图在最终栏宽下检查每个状态的实测终点、重叠段和缺口。图例避开断裂端点，同一状态在配套图中沿用相同编码，灰度下核对相邻轨迹能否区分。
- 组比较：`values` 为已有重复值，可用 `point_ids` 或 `point_id_column` 保留独立身份。只有 `summary` 时不虚构散点；只有 `values` 时不虚构均值/误差。误差对象需 `value`、`kind`、`source`；SD/SEM 需真实 `n≥2`，CI 还需 `level` 和 `method`。提供全部重复点时，n 必须对应点数。支持的误差是对称 SD、SEM、CI、measurement_uncertainty、range，非对称区间应另用通用绘图工具。
- 谱线：`spectrum` 内 `x`、`y`、`model`、`components[].values` 必须同一网格、相同长度。可传 `residual`，并写 `residual_definition`、`residual_unit`；或 `compute_residual: true`，仅做逐行 `y-model`，保留缺口。模型和组分缺失时仍能画原始谱。
- 尺寸：`particles[]` 需 `id`、`specimen_id`、`view_id`、`size`、`source`、`value_origin`；size 必须是正数。显式 `bins` 严格递增且覆盖全部值；必须定义 size 的二维测量口径。最多 8 个试样分面。
- 面板：`panels[].image` 相对配置文件定位或用绝对路径。原始文件只读并按字节复制。整数灰度图使用整个数据类型范围；浮点灰度图需明确 `display_range`。不默认拉伸对比、裁剪或重采样。新标尺需要 `pixel_size_um`、`scale_bar_um` 和 `calibration_source`；不从图中文字猜标定。各向异性像素不适用标量标定，应上游处理。已有标尺可记录 `existing_scale_bar`；不加新标尺的定性面板可在无物理标定时显示。最多 12 面板。

## TDS/XRD 谱图的版式选择

在配置顶层用 `spectrum_layout` 选择读图重点。沿用 `spectrum` 中已有的分析结果和单位。

从技能目录可直接生成双峰 TDS 样图。若要检查单栏排版，在输入的工作副本中加入 `"size_inches": [3.34646, 2.99213]`，约合 85 × 76 mm。

```powershell
python scripts/material_recipes.py --input examples/material-recipes/tds-supplied-model.json --output output/tds-example --formats png pdf svg --qa --grayscale-preview
```

| 取值 | 适用情形与读法 |
|---|---|
| `auto`（默认） | 有可显示的总模型时，用空心点表示观测、深色线表示模型。组分退居其次。上下两栏共用横轴，通常只在下栏显示横轴刻度文字。原始单谱沿用连续谱线，可看清谱形和数据缺口。 |
| `residual-focus` | 重点检查失配时使用。需要已给残差，或显式启用逐点差值计算。增加残差栏高度，以零线为参照查看系统偏差。 |
| `classic` | 复刻旧配方的线型、图内图例与轴布局。复现新版发布前的物化配置时，可显式添加此值。 |

主图优先让读者看清观测是否跟随总模型、两个峰或峰肩是否能分辨。适合直接标注的组分按输入次序标为 C1、C2 等，编号对应的原始名称见图注。峰肩重叠时，从图外的编号和线型读取组分。若组分太多，配方另存完整的 `component-key.svg`，用线型样本、原名和单独的轮廓对应每条曲线。小图共用横轴范围，纵轴各自缩放，幅值比较以主图和数据为准。编号只标识输入组分，物相或陷阱归属按上游证据解释。核对原始单位、正负号、缺口和残差定义。

按最终栏宽打开 PNG 或 PDF，先读主峰和重叠峰，再看有无成片偏离零线的残差。检查引导线、图例与文字是否压到峰顶，空心点与模型在灰度预览中能否区分，面板边缘的单位和负号是否完整。标题较长或组分密集时应复查实际样张，必要时调整画布或面板安排，并保存最终尺寸与配置。

单栏图会按可用空间排布纵轴文字。遇到无法完整放在残差纵轴的长单位时，量名与单位可横排在残差面板上沿。交付带有 `component-key.svg` 的图时，把该图例与主图、图注一同保留。

## 交付文件与复现

每次输出包含原输入的 `inputs/` 字节副本与 SHA-256、物化配置 `reproduce.json`、有序 `plotted-values.csv`（数值配方）、基于事实的 `caption.txt`、请求格式的主图、实际导出清单 `figure.export.json` 和 `recipe-report.json`。输入快照保留原 CSV；物化配置把选中数组和缺口绑定到本次图面，数值和图像配方均可再次以 `--input reproduce.json --output 新目录` 运行。

图注只提供量定义、来源、重复单位与误差说明，不代写机制结论。`--qa` 是可选图面诊断，不是数据有效性、拟合质量、图像身份或论文合格认证。

## 合成验收

[test_material_recipes.py](../tests/test_material_recipes.py) 检查采集顺序、缺口、错误输入、误差身份、粒子伪重复边界、标尺像素长度和只读图像、实际导出与复现。示例谱形来自明确的解析函数；两张灰度图是梯度/棋盘格像素夹具，均不是实验图像或生成的显微组织。
