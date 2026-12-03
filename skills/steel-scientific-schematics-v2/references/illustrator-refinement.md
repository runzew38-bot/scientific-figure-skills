# Illustrator 人工精修协议

## 选择编辑副本

原 bundle 和原 SVG 是科学源文件。默认 `marker` 表示保留 SVG marker、关系方向、锚点和确定性输出。Illustrator 30.1.0 编辑时，使用同一 bundle 另存 `explicit` 副本。线身和箭头在同一图层内分别可选；头部沿端点切向，开放箭头、实心箭头和双端箭头保留原有方向，无箭头关系只输出线身。面板外层组在整图空间裁剪，内层组映射局部坐标。

在 Skill 根目录运行以下示例。先建一个空的精修版本目录。示例使用诊断模式；正式模式沿用同一 bundle 的科学审查、素材授权与出版条件。

```powershell
$case = 'examples/synthetic-renderer-test'
python -B scripts/scene_renderer.py "$case/fixture.json" work/input.svg --arrow-mode explicit
python -B scripts/render_delivery.py audit "$case/fixture.json" work/input.svg work/before --arrow-mode explicit
```

## 编辑与签核

1. 在 Illustrator 打开 input.svg，另存 master.ai。记录实际版本。允许调整颜色、线宽、标签位置、字体、图例、面板间距和非关键装饰。移动面板时整体移动视口和内容；调整标签时保留指代的科学对象。颜色、线型或图例的改动若改变科学编码，也进入科学复审。
2. 保护科学对象身份、连接器线身及头部、起终点绑定与方向、关键晶格、裂纹路径和空间关系。在 edits.json 逐项记录原 SVG 对象 id、field 和 reason。常规字段有 color、line_width、label_position、font、legend、panel_spacing、decoration。有科学含义的变化标记 `changes_science: true`。涉及科学结构时取得用户明确授权、在 V2 更新科学记录和修订、重新进行科学审查。清单中的授权说明只记录决定。
3. 关闭并重开 master.ai，分别导出新的 final.svg 和 final.pdf。保留原文件和上一版主文件。若没有人工编辑，edits.json 写为 `[]`，导入器带来的变化仍需检查。以下命令只创建新清单。涉及图片时，传入原来的资源目录与授权清单。

```powershell
python -B scripts/refinement_manifest.py "$case/fixture.json" "$case/diagnostic.svg" work/input.svg work/master.ai work/final.svg work/final.pdf work/edits.json work/manifest.json --illustrator-version 30.1.0
```

4. 在原版面物理坐标中逐一核对线身、箭头两翼与尖端、端点、曲线控制点、关键轮廓、裁剪边界、文字和图层，检查最终 SVG 的 XML 引用、显式物理尺寸及 PDF 的页面和字体。分别用目标引擎看实际墨迹。结合操作日志审查所有受保护对象，尤其注意名称仍在但几何已退化的路径。新文件 SHA-256 可定位该版，科学、视觉、出版及人工签核均从 pending 开始。Illustrator 可能移除 data-*、metadata 和毫米尺寸。精修稿作为独立衍生交付；V2 的 canonical_source 仍会拒绝偏离原渲染的文件。

## 30.1.0 验证范围

[实测数据](../examples/illustrator-30.1-audit.json)覆盖三个案例、两种模式、实际桌面导入、AI 保存重开、SVG 导出、Chrome 与 librsvg 渲染。以单变量对照移除 marker 引用、改 orient、改 markerUnits、移除 panel transform 或 clip，以及仅起点和双端 marker，读取原名路径的锚点数和描边状态。Adobe 内部实现不可见，结论限定于受测输入和版本。

两种模式均用 SVG 字体、仅使用字形子集、五位坐标精度并关闭 SVG 私有可编辑数据。导出图与输入按其 viewBox 映射到相同的物理画布，每毫米五像素。测量线身起点、按弧长的中点、终点、显式头部三顶点和各裁剪矩形四边。连接器中点周围 7×7 像素窗口按 Chrome、sharp 顺序统计红色墨迹。按相同引擎对比两种输入的墨迹并集、交并比和平均绝对差。四面板案例没有连接器，用于检查面板、裁剪、分组和文字。案例的诊断状态不变。
