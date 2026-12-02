# Origin MCP 坐标轴默认样式

用 Origin MCP 绘制和导出的普通二维笛卡尔科研曲线采用闭合轴框。左、下主次刻度向内，上、右关闭刻度及数值。整谱与独立放大图分别设置，多图层图逐个设置目标普通图层。双横轴、双纵轴或用户明确指定的样式按相应图层处理。保留原数据、轴范围、单位、曲线绑定和图例。

## 设置和核验

1. 使用 `origin_connect` 确认专用实例。完成绘图、模板应用和范围调整后，使用 `origin_execute` 激活目标图页和图层，例如 `win -a Graph1; layer -s 1;`。多图层时以 `page.active` 核对层号，使用实际图页短名和层号。
2. 对目标图层设置轴线、刻度方向和刻度数值。

   ```labtalk
   layer.x.showAxes = 3;
   layer.y.showAxes = 3;
   layer.x.ticks = 5;
   layer.y.ticks = 5;
   layer.x2.ticks = 0;
   layer.y2.ticks = 0;
   layer.x.showLabels = 1;
   layer.y.showLabels = 1;
   ```

   `x`、`y` 对应下、左，`x2`、`y2` 对应上、右。`showAxes=3` 打开同一方向的两侧轴线。`ticks=5` 选择向内的主、次刻度，`ticks=0` 关闭该侧刻度。`showLabels=1` 在该方向只显示主侧数值。图型明确要求隐藏主轴数值时，按原约定设置该方向的 `showLabels=0`。

3. 在同一图层用 `origin_get_variable` 分别读回下表属性。沿用图层已有的主刻度步长和次刻度数量，本项设置仅改变方向与显示侧。

   | 属性 | 普通图预期 |
   |---|---|
   | `layer.x.showAxes`、`layer.y.showAxes` | `3`、`3` |
   | `layer.x.ticks`、`layer.y.ticks` | `5`、`5` |
   | `layer.x2.ticks`、`layer.y2.ticks` | `0`、`0` |
   | `layer.x.showLabels`、`layer.y.showLabels` | `1`、`1`，依图型例外 |
   | `layer.x2.showlabel`、`layer.y2.showlabel` | `0`、`0` |

4. 按交付需要保存 OPJU 和导出图件。打开导出文件确认闭合轴框、左下主次刻度朝内以及上右无刻度和数值。交付新 OPJU 时，可重新打开并读回各目标图层以核验保存持久性。发布用图核对实际版本、导出格式及水印。

轴线、刻度及数值属性见 [OriginLab LabTalk Layer.Axis](https://docs.originlab.com/labtalk/ref/layer-axis-obj/)。图层激活见 [OriginLab Layer 命令选项](https://docs.originlab.com/labtalk/ref/layer_options_for_layer/)。本机在 Origin 2021 `9.8002` 的单层整谱与单层放大图上验证了轴属性、导出和 OPJU 重开。
