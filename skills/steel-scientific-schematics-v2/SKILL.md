---
name: steel-scientific-schematics-v2
description: 为钢铁与材料机理图建立或审查 Scientific Figure Designer 2.0 的科学论断、构图、可编辑场景、分图演化及验收记录。支持可编辑 SVG、带水印的诊断预览、按尺寸导出 PNG、跨引擎测量与出版预检。
metadata:
  version: "2.0.0-m3.3.4"
---

# Scientific Figure Designer 2.0

从科研问题和获准使用的说明开始。先确定读者要从形状和变化中辨认的关系，再选择视觉编码。M2.1 支持将经校验的场景和分图状态输出为独立 SVG。渲染模式、素材授权与出版前置条件见[科学渲染接口](modules/scientific-rendering.md)。

位错和滑移使用[位错模型与组件接口](references/dislocations.md)。按带表征的原子文件、显式理想场或概念示意登记证据。在三维晶格中校验线、面、Burgers 矢量和运动，再投影。

界面候选、双侧父原子与周期映像追踪使用[界面生成适配器](references/interface-candidates.md)。先复核结构 QA 和来源，再决定可用于哪些科学说明。

验算界面面内匹配时，使用[界面错配张量与验证报告](references/interface-validation.md)。先选定两侧重复基矢的对应关系，再分别核对自然错配、构造后原子坐标和局部近邻依据。

绘制晶界与孪晶时，先核对两侧晶体、晶面、取向、周期映像和短接触，再选择剖面、空间投影或局部放大。部件接口与诊断样例见[晶界与孪晶组件](components/grain-boundaries/README.md)。

绘制析出相和相界面时，分别绑定晶体、形貌与界面记录。用实测或明确构造的配准、应变和位错依据选择界面类型。组件入口、示例与复核方法见[相界面与析出相组件](components/phase-precipitates/README.md)。

## 统一接口

晶胞与原子绘图使用[晶体结构和组件接口](references/crystal-lattices.md)。按结构文件、显式理想模型或概念示意登记来源和证据，再选组件、观察方向和投影。可运行[晶格预览生成器](examples/crystal-lattices/generate.py)复核 BCC、FCC、HCP 的位点及可编辑对象。

每个模块文首的 JSON 声明输入与输出。按下表取用同一份设计中的记录，未列入输出的记录只读。相邻模块可读取更早阶段的输出。外部 `Brief` 指用户说明、授权来源和用途。`Artifacts` 指实际产物清单，结构同 `QAReport.outputs`，按实际文件填写。

| 记录键 | 类型与规范 | 负责的模块 |
| --- | --- | --- |
| `mechanism` | [MechanismSpec](schemas/mechanism.schema.json) | [科学分析](modules/scientific-analysis.md)起草，[机理建模](modules/mechanism-modeling.md)完善 |
| `visual` | [VisualSpec](schemas/visual-design.schema.json) | [视觉指导](modules/visual-art-direction.md) |
| `scene` | [SceneSpec](schemas/scene.schema.json) | [构图设计](modules/composition-design.md) |
| `panels` | [PanelStateSpec](schemas/panel-state.schema.json) | 构图设计 |
| `qa` | [QAReport](schemas/qa-report.schema.json) | [科学渲染](modules/scientific-rendering.md)提供产物清单，[编辑审查](modules/editorial-review.md)填写报告 |

五份记录共用 `figure_id` 和 `revision`。后者标识一次完整设计快照。交付后修改任一输入或产物须创建新修订、使原验收失效，并重新检查受影响的下游记录。Schema 的 `$id` 是 M1.2 的离线标识符，按本目录注册，无需联网。

## 约束与交接

- 来源、科学对象、关系、图元和分图各有独立的 ID 空间。保持标识稳定，按字段指向的空间解析。引用不存在、版本混用或相互矛盾时，返回记录键、字段路径和待解决的问题，暂停依赖该字段的步骤。不要伪造完整记录。
- 对照来源逐条核验科学内容。保留未知和竞争解释。风格参考只能影响所列视觉属性，原论文图片不得进入这两个测试案例的生成输入。
- 先验证各记录，再检查跨记录绑定、分图继承和版本。结构校验无法证明科学论断、几何关系、文件内容或人工签核真实。
- 最终通过需要实际输出、同版本的三项审查通过及用户验收。科学失败或硬性失败直接否决。缺资料、无输出或未审一律不得标记通过。

## 案例与校验

使用 Illustrator 精修时，从同一 bundle 单独导出 `--arrow-mode explicit` 的编辑副本。科学连接器保留原路径，箭头成为独立路径，裁剪位于整图坐标系。编辑范围、授权与产物追踪见[人工精修协议](references/illustrator-refinement.md)。

从本 Skill 根目录运行 `python -B scripts/render_delivery.py probe` 查看当前环境的后端和版本。通过 `png`、`pdf` 或 `audit` 子命令从已验证的 SVG 导出，参见[导出与出版预检](modules/scientific-rendering.md#导出与出版预检)。三个案例的 `export-qa/` 目录各含两张 150 DPI 诊断 PNG 和可复核的 `audit.json`。

[DB 辅助 MB 形核](examples/benchmark-db-assisted-mb/fixture.json)使用单幅状态。[氢辅助沿晶开裂](examples/benchmark-hydrogen-cracking/fixture.json)使用四个相继状态。两例均来自任务说明。组件采用符号占位。案例 A 还含可编辑文字与关系连接器，案例 B 显式追踪裂纹合并。案例 A 的连接器绑定 DB 与 MB。MB 的标签采用独立的文字基线偏移，可用浏览器检查其分图边界。案例 B 的四幅视口共用同一局部坐标空间。平移量、画布、字号与线宽均为版面测试值。几何和原文细节待核，验收为 `pending`。

从本 Skill 的 `scripts/` 导入 [validate_bundle](scripts/validate_bundle.py)，调用 `validate_bundle(read_json(path))` 检查含五份记录的 JSON 文件。缺失验证库时该入口报错。校验器逐条解析母场景与分图新增、修改的路径。失败时给出图元 ID、字段位置和原因。成功仍返回空列表。校验器不读产物、不签核图稿。

M1.2 冻结五个 Schema、跨记录校验规则和组件接口。后续不兼容变更须另立规范版本，并保留旧记录的解释方式。M1.1 的单幅 canvas 迁至 panel_canvas，另行声明整图、视口、语义角色、路由、参考权限和组件注册项。权限未知填 unknown。迁移旧记录时创建新修订，逐项补齐对象、关系与节点类型、来源定位、条件、版式、组件版本和受检元数据。缺乏依据的条件记录为 unknown，未做的审查重新置为 not_checked。

从仓库根目录用已有 `jsonschema` 和 `referencing` 的 Python 运行 `python -B -m unittest discover -s skills/steel-scientific-schematics-v2/tests -v`。验证器缺失时，完整规范校验会明确跳过。仅有静态测试通过不足以确认规范有效。
