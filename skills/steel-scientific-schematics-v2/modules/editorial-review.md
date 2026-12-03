# 编辑审查

```json
{"inputs":["MechanismSpec","VisualSpec","SceneSpec","PanelStateSpec","Artifacts"],"outputs":["QAReport"]}
```

对照上游四份记录审阅实际交付物，填写 [QAReport](../schemas/qa-report.schema.json)。用户负责图稿最终验收。

1. 对照 [MechanismSpec](../schemas/mechanism.schema.json) 逐条查证据、对象、几何和禁止项，核对 [PanelStateSpec](../schemas/panel-state.schema.json) 的演化。发现因果越界、关键连接错误或伪造证据，记入 hard_failures。
2. 打开本修订的实际文件，核对路径和字节摘要。对照 [VisualSpec](../schemas/visual-design.schema.json) 在最终尺寸、灰度和隐藏图注条件下检查读者能否辨认核心关系。按 [SceneSpec](../schemas/scene.schema.json) 核对可编辑性，并检查目标刊尺寸、字体、图像来源及输出要求。
3. 每项记录结论、依据、审查者类型和带时区的审查时间。人工签核单独记录 human_signoff。未审查或未签核时相应记录填 null。未检查填 not_checked，证据不足填 requires_confirmation。checked_revision 记录实际受检修订，未检查可为 null。三项审查通过、产物齐全且修订一致、无未决问题或硬性失败、用户明确批准，才可 pass。

视觉标准 `sfd-visual-1` 核查四项可见结果。读者能否在隐藏图注时找到核心关系，能否沿分图顺序辨认变化，灰度下能否区分主次，最终尺寸下文字和关键几何是否清楚。按项记录 findings。评分可选，记录所用标准版本。版本有变须重审。

对照设计 revision、checked_revision 和每项产物的 revision，逐一核对工具版本、整图物理尺寸和可编辑清单。检查各视口及其阅读顺序、真实标尺的标定依据和引用素材的许可凭证。元数据完整仍需实际打开文件，核实内容及用户签核。

任何审查失败、硬性失败或用户拒绝均判 fail。其他条件不齐判 pending。禁止以视觉分数抵消科学问题、沿用旧输出的签核或代替用户批准。按问题退回责任模块，修订后重审。
