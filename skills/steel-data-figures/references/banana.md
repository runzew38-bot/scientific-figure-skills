# 强度–延伸率图输入合同

`scripts/banana.py --input input.json --out new-directory`，需要 numpy/matplotlib，已有目录不覆盖。图为既有数据的展示，不执行拉伸提取、拟合或推断统计。

## 两种输入方式

1. `records`：id（唯一）、label、UTS_MPa、stress_definition=`engineering_UTS`、elongation_percent、elongation_definition、gauge_length_mm、gauge_source、source、source_anchor、value_origin、conditions。
   - elongation_definition 仅支持 `A`（断后）、`Ag`、`Agt`、`operational_pre_drop_extensometer`。必须明确指定，脚本不从数值大小猜测；不把断裂末点自动当 A。
   - gauge_length_mm 可为 null，但必须解释 gauge_source；未知标距各自独立面板，不冒充同条件可比。
   - value_origin 可为 measured_derived、measured_report、literature_report、digitized 或 synthetic。合成点要求整个图 `synthetic_only=true`，加醒目标签；不能拿合成点包装成真实文献对照。
   - source 可为本地数据文件、DOI/论文标识、数据集；source_anchor 指具体样品/表行/图板。本脚本只保存来源，不认证文献真实性，写入前核查。
2. `tensile_metrics`：每项提供 id、label、metrics_path、gauge_length_mm、gauge_source、conditions。读取已生成 tensile-hss `observed_UTS_MPa` 与 `elongation_for_comparison`，保存 metrics SHA、原文件指针、上游脚本/配置版本。只接受已定义的突降前延伸模式；保持 review，不替换为 A。

## 误差与分面
延伸率定义和标距不同自动分面；同面板点有条件/来源差异时在图注逐条给出，不能据同面板视觉相邻认定等价环境。无样本量的文献汇总不能构造实验重复。
可选 UTS_error/elongation_error 对象，value 分别以 MPa/%计，kind、source 必填。kind 可为 measurement_standard_uncertainty、SD、SEM、CI95_halfwidth；后三者需 n≥2，CI另需 method。脚本只画已提供误差，不由一个点估计 SD/SEM/CI。阴性/缺失不可代成0；真实延伸率0可显示。

## PSE 与图形
`pse_levels_GPa_percent` 给正的等值线层级。PSE=UTS_MPa×elongation_percent/1000；不是除以100后的 strain 乘积。曲线 y=1000×PSE/x。延伸率定义不同的PSE不直接比较。只有给实际分组文献数据才能比较材料类别，本版不绘制任何预设材料包络。
坐标含显式 MPa/%；图例标上游 review，图注列出状态、标距和来源。输出3格式、plot-data.csv、report.json及caption.md。SVG文字保留text；PDF嵌入字体，须按目标机器检查。脚本输出后实际打开PNG，核对数值、文字裁切、误差及图例。

## 验证
[解析示例](../examples/banana.json)：S1=1000 MPa×30%=30 GPa·%，S2=1500×20=30；Agt单独面板。无假文献数据。功能测试包含单位乘积、定义/标距隔离、无效值、误差定义和实际图形输出。
量的定义沿用上游 tensile-hss 的实验记录与核验标准；本工具不新增测试标准符合性结论。
