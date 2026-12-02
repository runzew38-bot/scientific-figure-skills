# 保留工具的按需使用与边界

这些工具保留原有实现及 [K-Dense MIT 许可](../licenses/K-Dense-MIT.txt)。

## Python 运行环境

使用本机维护源 manifest 登记的 `runtime.python` 或当前项目已核对的解释器。运行前按所需分支核对依赖，可先用 `--help` 核对参数，再按实际输入格式验证运行条件。

- `banana.py` 需要 NumPy，实际渲染还需要 Matplotlib。栅格预览及 `image_metadata.py` 的栅格输入依赖 Pillow，后者的 PDF 输入依赖 `pypdf`。
- 图形 QA 的 PDF 字号和面板 JSON 检查可用标准库，从 Matplotlib 提取面板位置需要 Matplotlib。PDF 文字碰撞检查需要 `PyMuPDF>=1.24.0,<2.0.0`，见 [QA 说明](nature-figure-qa.md)。
- `steel_analysis.py` 需要 NumPy、pandas 和 SciPy。旧 EDA 脚本的普通 CSV/TSV 路径使用标准库，NPY/NPZ 使用 NumPy，HDF5 使用 h5py。

## 绘图与图像元数据

需要样式或导出时，按需读取 [style_presets.py](../scripts/style_presets.py) 和 [figure_export.py](../scripts/figure_export.py) 的函数签名。可使用 `style_context("steel")` 与 `save_publication_figure`；二者依赖同目录 [_common.py](../scripts/_common.py)，样式还读取本技能的 assets。局部上下文不污染其他图。

导出工具拒绝覆盖已有文件，使用新版本名；出版社 profiles 是历史规划快照，实际尺寸、字体与格式仍按当前任务确认。Matplotlib 是绘图分支所需依赖。实际输出后仍需打开或渲染检查，代码成功不等于图稿合格。

[image_metadata.py](../scripts/image_metadata.py) 可检查文件元数据，[palette_audit.py](../scripts/palette_audit.py) 可辅助配色检查；实际支持格式/参数先看各自 `--help`，其读取成功不能证明像素标定或科学内容正确。

## 兼容旧项目与专项调用的分析脚本

以下脚本保留原路径和调用合同。新提取或审查拉伸指标用 `tensile-hss`，氢脆力学与氢脆指数用 `hydrogen-embrittlement`，原始 XRD 峰拟合用 `xrd-profile-analysis`，数据质检和 EDA 用 `steel-data-quality`。已有结果可在核对来源、定义和适用范围后直接用于绘图，沿用上游审查记录。

[steel_analysis.py](../scripts/steel_analysis.py) 提供 `tensile_metrics`、`hydrogen_comparison`、`specimen_summary`、`fit_xrd_peak`。其中 `tensile-hss` 的 Rp0.2 路径调用 `tensile_metrics` 作为共享后端，结果按其方法说明解释。直接使用旧调用时须明确列、单位和函数参数。

- 拉伸函数仅接受已校准的、严格递增的 engineering strain 与 MPa；不做机器柔度修正、不确认断裂点。0.2% 偏移需给定弹性拟合区间。其 maximum_engineering_stress 只是输入有效区段内最大应力，不能无条件改称完整试验 Rm；不连续屈服、峰值归属和曲线有效区间由本次指标规则判断。
- Rp0.2 输出合同（0.1.0-step1）：`proof_candidates` 列出拟合区间之后、最大工程应力之前的所有交叉/接触，附方向、索引和插值结果。与偏移线重合的零平台仅报告区间。唯一正→负交点保留原有标量数值；多交点、切触或平台时，`proof_stress_0p2_MPa` 和 `proof_strain_fraction` 为 `null`，`proof_selected_candidate` 为 `null`，`proof_review_required=true`，由 `proof_selection_basis` 说明未裁定的原因。读取旧标量字段的调用方必须同时检查 review 标志；不得把 null 填零或擅选首点。该检查不替代标准要求、采样充分性或仪器校准。
- 氢比较为描述性组均值比，不执行显著性/因果认证。条件记录相等也不证明设计可比。
- 试样汇总默认等权平均技术观测；面积/像素权重不等时先明确目标量，不把等权平均改称总体面积分数。单值技术 SD 为缺失，JSON序列化须用null。
- XRD只拟合指定区间内孤立pseudo-Voigt峰与线性背景，不处理重叠去卷积、Kα双线、相鉴定或定量相分数。保留边界警告和残差，收敛不代表参数唯一。

[tabular_profile.py](../scripts/eda/tabular_profile.py)、[missingness_leakage_audit.py](../scripts/eda/missingness_leakage_audit.py)、[distribution_sensitivity.py](../scripts/eda/distribution_sensitivity.py) 按需做限定范围EDA。先看 `--help`；标记不自动删点，通用结构检查不认识EBSD/XRD科学语义。

不同脚本组的 `_common.py` 不兼容；优先独立CLI/进程，不把多个scripts目录混进同一import命名空间。保留输入版本、实际调用参数、排除记录、环境版本和实际输出；只把本次真正运行且核查过的能力写为完成。
