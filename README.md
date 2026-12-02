# 材料科研绘图 Skills

两项 Codex Skill 面向钢铁与材料科研，分别处理机理示意和实测数据。点击名称可阅读完整指令。

| Skill | 版本 | 用途 |
| --- | --- | --- |
| [steel-scientific-schematics](skills/steel-scientific-schematics/SKILL.md) | 0.3.3 | 机理示意图、概念微结构、流程图和可编辑矢量图 |
| [steel-data-figures](skills/steel-data-figures/SKILL.md) | 0.6.3 | 实测曲线、谱图、显微组图、导出与检查 |

## 使用

将两个 Skill 目录放入 `~/.agents/skills/`。数据图的字体检测脚本需要 `~/.agents/skills/hss-shared/font_support.py`，可从本仓库的 [hss-shared](skills/hss-shared/) 复制。已有此文件时先核对版本。

按任务查看[数据图工具依赖](skills/steel-data-figures/references/tools.md)或[可编辑机理图工具依赖](skills/steel-scientific-schematics/references/editable-scenes.md)。Origin、PowerPoint 和本地科研维护环境需按所用功能单独配置。文档中的 `~/Documents/Codex/hss-skills-src/` 指原维护环境中的可选资料路径。

各目录内的 `examples/` 用于演示。第三方组件的来源和许可见各 Skill 的来源说明及随附许可文件。
