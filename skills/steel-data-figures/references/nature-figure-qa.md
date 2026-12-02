# 按需使用：字号、面板和 PDF 碰撞检查

三个工具来自社区项目 [Yuan1z0825/nature-skills](https://github.com/Yuan1z0825/nature-skills/tree/c6ae86c742705fd968b13c79db1a8518a84089d4)，锁定版本 `c6ae86c742705fd968b13c79db1a8518a84089d4`，**并非 Nature 出版社官方工具或验收认证**。依照 Apache-2.0 选择性移植；[原许可](../licenses/Nature-Skills-Apache-2.0.txt)完整保留，[逐文件来源与 SHA-256](nature-figure-sources.json)记录改动。本文参考该版本的 [上游 qa-contract.md](https://github.com/Yuan1z0825/nature-skills/blob/c6ae86c742705fd968b13c79db1a8518a84089d4/skills/nature-figure/references/qa-contract.md)，只保留与本技能科学数据图范围有关的检查原则。

这些是可选检查后端，不另建绘图入口，不接管统计、数据清洗、科学判断、实测图像处理或机理示意。按当前图的风险选择检查，不为单处文字修改强制重跑所有任务。没有现成 PDF 或面板布局时，不把“未运行”写成“通过”。改变字体、物理尺寸、面板或导出设置后，重新检查受影响输出。

## 环境与独立调用

先探测当前 Python；不要依赖开发机器的绝对路径。字号解析器、面板 JSON 审计核心仅用标准库；从 Matplotlib 取面板位置需要 Matplotlib。PDF 碰撞检查需要 `PyMuPDF>=1.24.0,<2.0.0`，约束见 [requirements.txt](../scripts/nature_qa/requirements.txt)。缺包时明确“未执行”，只在当前任务允许的环境安装这一必要依赖，不默认升级整套环境。Python 包与本移植代码各自许可不同；使用、再分发依赖时查其自身许可。

下文 `<skill>` 是实际本技能目录，`figure.pdf` 是最终导出文件。日志与覆盖诊断另存新路径，不覆盖原始图、测量数据或用户已有结果。脚本的 `--json-out` 可覆盖同名报告，调用前主动选择合适版本名。

```text
python <skill>/scripts/nature_qa/audit_pdf_text.py figure.pdf --min-pt 7 --json
python <skill>/scripts/nature_qa/audit_panel_alignment.py layout.json --json --json-out alignment.json --overlay-svg alignment-overlay.svg
python <skill>/scripts/nature_qa/audit_figure_collisions.py figure.pdf --json --json-out collisions.json --overlay-pdf collision-overlay.pdf
```

这里的 `7 pt` 仅是调用示例，不是期刊规定。以目标期刊当前规则及实际展示尺寸设置阈值，记录来源、参数和输出尺寸。上游字号默认值 `5 pt` 与面板容差 `1.5 pt` 是工具默认值，不能自动宣布适用于当前期刊。

## 实际文字字号

[audit_pdf_text.py](../scripts/nature_qa/audit_pdf_text.py)扫描 PDF 文字显示操作及字形矩阵，能在常见 Matplotlib PDF 中发现缩小的上下标或局部小字；不修改字号或图形。`--min-pt` 应传有限正数。退出码 `0` 表示已支持的文字流未见低于阈值，`1` 表示发现低于阈值，`2` 表示错误或没有可审计文字。

支持未过滤和 FlateDecode 内容流；有解析警告、复杂嵌套 Form XObject、特殊字体/变换、轮廓字或栅格文字时，不作完整覆盖保证。矩阵尺度采用面积等效缩放，不能代替非均匀变换后实际字高的测量。警告即使伴随退出码 `0`，仍须标记覆盖不完整；整页位图、文字转轮廓不能因为扫描未发现问题就判定合格。

## 面板对齐

[audit_panel_alignment.py](../scripts/nature_qa/audit_panel_alignment.py)读取布局 manifest，或通过 `matplotlib_layout_manifest(fig)` / `require_matplotlib_panel_alignment(fig, ...)` 在 `fig.canvas.draw()` 后量取面板。先完成所有布局操作，再测量并用同一画布尺寸导出。若之后紧裁剪、缩放、拼版或移动面板，需更新几何关系；该检查测量绘图布局，不会从最终 PDF 自动识别面板。

Matplotlib 示例（已有 `fig`，`skill_dir` 为实际本技能路径）：

```python
import importlib.util
import json
from pathlib import Path

path = Path(skill_dir) / "scripts/nature_qa/audit_panel_alignment.py"
spec = importlib.util.spec_from_file_location("steel_panel_qa", path)
qa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(qa)
manifest = qa.matplotlib_layout_manifest(fig)
Path("layout.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
```

`schema_version: 1`；`figure` 含正的 `width_pt`、`height_pt`，`panels` 含唯一 `id` 和 `bbox_pt=[left,bottom,right,top]`（物理 pt、原点左下）。布局关系来自 SubplotSpec 网格元数据或明确的 `row_groups` / `column_groups`，不可只凭几何邻近推断科学可比性。手工或复杂嵌套布局应记录比较组。无可比较关系、只有单面板等情况按工具 `verdict` 标为不适用/未充分审计，不能只看退出码宣称全图通过。

色标、嵌图、不同跨度或刻意非对称布局先按真实设计处理；可用 `axes` / `exclude_axes` 或有具体理由的 `exemptions`，不为通过检查而任意放宽容差。面板标签检查可用 `--require-panel-labels`。退出码 `0` 可包括不适用，`1` 表示失败（或 `--strict` 下的警告），`2` 表示无法审计；保留 JSON 中的覆盖说明和豁免理由。

本集成没有复制或验证 R/patchwork 适配器。不要求安装 R，也不声称已支持其原生布局提取；其他后端可自行产生符合上述 schema 的 manifest，仍需验证坐标和分组。

## 最终 PDF 碰撞

[audit_figure_collisions.py](../scripts/nature_qa/audit_figure_collisions.py)通过 PyMuPDF 提取最终 PDF 的文字框、笔画、填充和图像区域。文字相交、笔画穿字、超出页面边界为 `FAIL`；文字部分跨越填充/图像边缘为 `WARN`，需要按真实语义人工检查。完整位于填充/图像内的标签记为信息，不能因此推断其对比度或可读性合格。诊断覆盖图只用于检查，不能代替正式交付图。

退出码 `0` 可能仍有 `WARN`，必须读 `verdict` 与 `summary`；`--strict` 将警告计为不通过。`1` 表示失败/严格模式警告，`2` 表示错误或没有可提取文字。纯栅格图、轮廓字及复杂排版可能遗漏；边框、误差棒、数学字形等也可能出现误报，逐项对照最终渲染。只在根因确认后调整布局；不自动删除数据线、误差棒或真实特征，不通过清空文字/栅格化来消除告警。

本地已最小修复一处关联问题：当存在文字内容相同的 trace 时，优先取最接近当前文字行的一个，避免刻度标签吸收附近标题的几何框；没有精确文字匹配的分段字形仍沿用上游回退策略，复杂排版覆盖未获完整验证。检查使用文字框而非逐像素墨迹，边界很近的文字即使肉眼未接触也可能告警，应保留人工裁决。覆盖 PDF 仅在发现问题时生成；复用文件名时要防止把上次残留覆盖图当成新报告。

三个工具均不能确认数据正确、误差模型、像素标尺标定、图像保真、科学结论或期刊录用。交付前仍须打开最终尺寸渲染，检查字体、线条、注释与面板，并报告实际检测范围、人工裁决和未验证项。
