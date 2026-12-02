# 编辑审查

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec","Artifacts"],"outputs":["QAReport"]}
```

对照上游四份记录审阅实际交付物，填写 [QAReport](../schemas/qa-report.schema.json)。用户负责图稿最终验收。

1. 对照 [MechanismSpec](../schemas/mechanism.schema.json) 逐条查证据、对象、几何和禁止项，核对 [PanelStateSpec](../schemas/panel-state.schema.json) 的演化。发现因果越界、关键连接错误或伪造证据，记入 hard_failures。
2. 打开本修订的实际文件，核对路径和字节摘要。对照 [VisualSpec](../schemas/visual-design.schema.json) 在最终尺寸、灰度和隐藏图注条件下检查读者能否辨认核心关系。按 [SceneSpec](../schemas/scene.schema.json) 核对可编辑性，并检查目标刊尺寸、字体、图像来源及输出要求。
3. 每项记录结论及依据。未检查填 not_checked，证据不足填 requires_confirmation。checked_revision 记录实际受检修订，未检查可为 null。三项审查通过、产物齐全且修订一致、无未决问题或硬性失败、用户明确批准，才可 pass。

任何审查失败、硬性失败或用户拒绝均判 fail。其他条件不齐判 pending。禁止以视觉分数抵消科学问题、沿用旧输出的签核或代替用户批准。按问题退回责任模块，修订后重审。
