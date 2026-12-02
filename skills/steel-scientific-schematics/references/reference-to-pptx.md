# 从参考截图重建一张可编辑 PPTX 示意图

适用于用户提供参考图并要求复刻或修改**一张**机理示意、概念微结构、流程图或图文摘要。若请求覆盖整页幻灯片或完整演示文稿，使用 steel-research-slides。若只处理曲线、数据图或实测显微图排版，使用 steel-data-figures。

## 测量和编排

1. 实际查看目标截图，定位图幅、背景、面板、形状、关键连线、文字、证据图块和标尺。参考若截到整页，保留原件并另取目标单图，记录来源页和相对裁区。图内坐标以目标单图为基准。
2. 按参考逐项记录位置、大小、层次、颜色、线宽、方向和文字。先辨认箭头的真实指向和关系含义。读取难辨的文字、符号或单位时回查所给原始材料，仍存疑的项标待确认。保持来源位置、科学证据状态、限制条件和图内限定语。线型、箭头及图例沿用已核实含义。
3. 形状、线和文字使用独立命名的原生对象。对 SEM/TEM/EBSD、实测谱线截图及其他取样证据，优先使用已提供并核对同一面板身份的原图；来源仅有截图时按截图分辨率记录。实际保留所选像素裁块及原图中的标尺、单位、标尺数字和必要限定。需要继续分析、重绘数据或重测比例时，另按原始数据流程执行。
4. 按本图的编辑请求改对应对象。除可见的版式与文字差异，核对改动前后的对象身份、连接关系、裁区、标尺、图注和证据状态。PPTX 的手工修改保存在新版本；需要复现时同步修订原计划并重新验收。

## 制作入口

脚本接收人工核对的 UTF-8 JSON 布局计划。先用 Windows PowerShell 5.1 校验计划，生成文件时调用本机桌面 PowerPoint。以下命令的执行策略只用于当前命令进程，输出目录为现有父目录下的新目录。

~~~powershell
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File '<Skill目录>\scripts\reference_to_pptx.ps1' -PlanPath .\plan.json -ValidateOnly
powershell.exe -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File '<Skill目录>\scripts\reference_to_pptx.ps1' -PlanPath .\plan.json -OutDir .\figure-pptx
~~~

下面是合成计划示例。以实际任务图替换路径、坐标、标签、关系和来源。

~~~json
{
  "schema_version": 1,
  "reference": "figure-reference.png",
  "canvas": {"width_px": 800, "height_px": 450, "slide_width_pt": 720},
  "objects": [
    {
      "id": "detail",
      "type": "raster",
      "x": 400, "y": 150, "width": 200, "height": 100,
      "crop_px": {"x": 400, "y": 150, "width": 200, "height": 100},
      "scale_bar_px": {"x": 530, "y": 222, "width": 60, "height": 20},
      "source": "用户提供的参考图，局部面板",
      "status": "uncertain"
    },
    {
      "id": "candidate",
      "type": "rect",
      "x": 134, "y": 164, "width": 192, "height": 72,
      "text": "候选过程",
      "style": {"fill": "#EDF5F6", "stroke": "#285962", "font_family_east_asia": "Microsoft YaHei", "font_size_pt": 16},
      "source": "用户提供的参考图，左侧标签",
      "status": "hypothesis"
    }
  ],
  "connectors": [
    {
      "id": "candidate_to_detail",
      "from": {"id": "candidate", "side": "right"},
      "to": {"id": "detail", "side": "left"},
      "style": {"stroke": "#285962", "stroke_width_pt": 1.6, "line_style": "dash"},
      "meaning": "候选过程对应的局部位置",
      "source": "用户提供的参考图，局部指引",
      "status": "hypothesis"
    }
  ]
}
~~~

- 路径相对于计划文件解析，也可用绝对路径。图片输入为 PNG、JPEG 或 BMP。目标截图的解码宽高填入 `canvas`。原图、计划和裁区共同确定像素来源。
- `x/y/width/height` 是截图像素。左上为原点，横向向右，纵向向下。PowerPoint 画布按 `slide_width_pt` 等比例设置，默认 720 pt。`background_color` 默认为白色。
- `objects` 的顺序是从底层到顶层，`id` 在全图唯一，使用字母开头的字母、数字、下划线和连字符。原生基本形状为 `rect`、`rounded_rect`、`ellipse`，可含原生文字。独立文字用 `text` 类型及 `text` 字段。折线和多边形使用 `polyline` 或 `polygon`，以 `points: [[x, y], ...]` 声明顶点，文字另外放置。复杂轮廓可按视觉需要分解成多段原生对象，加工后实际审图。
- 样式支持 `fill`、`stroke`、`stroke_width_pt`、`line_style`（`solid` 或 `dash`）、`font_family`、`font_family_east_asia`、`font_size_pt`、`font_bold`、`text_color` 和 `align`（`left`、`center`、`right`）。东亚字体默认使用 `font_family`，中英使用不同字体时分别选定本机字体。颜色用 `#RRGGBB`，无填充或线条用 `none`。字号和线宽用点。文字框按给定尺寸排版，长文本分行及字形仍以渲染为准。
- `raster` 类型以 `crop_px` 指定来源图内的整数像素矩形。省略 `image` 时使用参考截图，否则使用指定原图。放置宽高保持裁块比例；原图允许与截图裁块分辨率不同。原图已有实体标尺时，`scale_bar_px` 需覆盖完整标尺及其文字并包含在裁区中。裁图不补造缺失标尺。技术像素核验以输入解码的像素为准，实际倍率、样品对应与科学解释由材料来源判断。
- `connectors` 使用直线原生连接器，起止节点需分别指定 `id` 和 `side`（`top`、`left`、`bottom`、`right`）。节点可为矩形、圆角矩形、椭圆或图片。需要指向面板内具体位置时，以独立原生矩形标示真实目标位置。`arrow` 可为 `end` 或 `none`，默认指向终点。拥挤路径、曲线形态和连线与对象相交均需人工核对。[PowerPoint 连接点规则](https://learn.microsoft.com/en-us/office/vba/api/powerpoint.connectorformat)
- 给科学对象填写 `source` 和 `status`。连接器和裁块应填写两者，连线另需 `meaning`。状态可用 `concept`、`observed`、`inferred`、`hypothesis`、`disputed`、`uncertain`。例如概念过程的箭头可以标为 `hypothesis` 并在相邻标签写明候选关系。来源记录与状态也写入对象的替代文字及清单，便于定位。科学限定仍需出现在图或图注的相应位置。

## 验收和交付

- 新目录提供 `figure.pptx`、从保存文件重新打开后的 `preview.png`、裁块 `assets/` 和 `manifest.json`。清单保存来源文件哈希、坐标、证据状态与成品哈希。脚本核验保存后连接线的附着信息和嵌入图片的像素；失败的尝试留在所报告的临时目录。
- 实际并排看原参考与预览，核对版式、比例、颜色、标签、特殊符号、连线方向和端点、图块内容、标尺及图例。再在 PowerPoint 中抽查逐项编辑文字、移动形状、连接线随对象移动及图片保持比例。记录本次实查范围及未解决差异。
- 交付可编辑 PPTX 及所需预览。为后续按计划重建，按许可保留计划、原始图和引用资产。有科学意义的裁块内容仍按位图报告。视觉匹配容差和文本可读性以实际参考和使用尺寸核验。作者署名与许可按原图来源处理。
