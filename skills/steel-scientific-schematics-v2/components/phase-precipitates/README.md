# 相界面与析出相组件

使用两个独立契约描述结构、外形及界面。每个资源引用包含 ID、修订号及规范化内容 SHA-256。原文件的字节 SHA-256 单独保存在来源记录。诊断套件使用 M3.3.1 已归档的两份合成 POSCAR。将两套母晶格换成实际文件后，仍需提供该粒子或界面的独立来源。[析出相契约](../../contracts/precipitate-v1.schema.json) · [相界面契约](../../contracts/phase-interface-v1.schema.json)

| 组件 | 输入与可编辑内容 |
|---|---|
| `precipitate`、`precipitate_morphology` | 粒子修订、外形尺寸、形貌旋转和来源。按模式绘制包络、母晶体投影或有选择依据的原子集。 |
| `phase_interface` | 相、两侧晶体、取向、晶面、应变、原子谱系、证据及逐项 QA。允许记录尚待确认的界面。 |
| `coherent_interface` | 检查匹配超胞、实际施加变形、残余差异、端面占据位点配准和原子身份。 |
| `semi_coherent_interface` | 检查局部注册区、相位错移和明确给定的错配位错。理想索引面网使用独立线条绘制。 |
| `incoherent_interface` | 两侧晶格保持各自取向。当前正控验证未施加应变的非公度方网以及有限范围内的局部配准。 |
| `orientation_relationship` | 接受双方晶面、面内晶向、变体、坐标系与来源。保留未知取向。 |
| `interface_misfit_overlay` | 引用原 M3.2 位错、晶格修订、线方向、Burgers 矢量和逐个给定的核心位置。支持同一对母相的独立形貌插图。 |

`PrecipitateSpec` 的晶体取向与形貌取向独立。七种外形包括球、椭球、片、板条、棱柱、多面体及自定义闭合凸多面体。原子级模式须给定原子选择依据和位点集合。具体单位、凸边界、选定 K–S、N–W 和 Baker–Nutting 变体见[形貌与晶体取向](../../references/phase-orientation.md)。

`PhaseInterfaceSpec` 的 `matrix` 为 A，`precipitate` 为 B。两侧三维晶格保留各自基矢。旋转作用于笛卡尔列向量。界面计算使用共同的面内正交坐标系，基矢作为矩阵的列。自然映射为 `F0 = B0 @ inv(A0)`，Green–Lagrange 应变为 `(F0.T @ F0 − I)/2`。A、B 的实际变形和变形后残余分别保存。端面配准检查还要回到实际生成的位点坐标。距离及参考条件未确认时，结构 QA 保留 `requires_confirmation`。概念模型可保留 `interface_only`。详见[面内应变约定](../../references/interface-validation.md)。

## 构建、复核与渲染

1. 使用材料环境运行 `phase_interface_adapter.build_phase_controls(inputs_directory)`，或将已有候选、面网传给相应的 `spec_from_*` 入口。使用 `precipitate_model.build_precipitate(...)` 构建粒子。来源文件可用时将路径传给验证器核对原始字节。
2. 用 `assess_phase_interface(spec, resources, source_paths=...)` 或 `validate_precipitate(...)` 复核。审查报告记录证据项、来源和修订。几何匹配、短程接触和科学签核分别记录。
3. 通过 `phase_scene.phase_bundle(component_id, spec, resources, ...)` 生成五记录 bundle，调用 `scene_renderer.render_svg(bundle, mode="diagnostic", arrow_mode="explicit")`。独立面板坐标在 SceneSpec 内定义。位错线、箭头线身、箭头头部和包络保留独立编辑身份。
4. 从 Skill 根目录执行下列命令。输出目录使用新路径。宿主环境提供浏览器、sharp 与 Illustrator，材料解释器通过已有的 `SFD_STRUCTURE_PYTHON` 选择。两种 Python 可以不同。

```powershell
python -B examples/phase-precipitates/generate.py C:/Temp/phase-run
python -B examples/phase-precipitates/verify_editor.py C:/Temp/phase-run/diagnostics C:/Temp/phase-ai C:/Temp/phase-ai-report.json
```

生成器将与既有 M3.3.1、M3.3.2 归档一致的资源按内容寻址。同一内容只存一份。复现时保持 Skill 目录结构。宿主可从归档数据渲染 SVG，科学复算使用材料环境。AI 文件用于实测原生路径、文字及重新打开后的完整性。科学身份与修订以 V2 记录和原始 SVG 为准。[注册记录](registry.json) · [六组诊断图与测量](../../examples/phase-precipitates/REPORT.md)
