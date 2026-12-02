# 来源和版本

本技能为针对用户材料科研需求编写的原创集成指令；不是任一上游仓库的整体安装或替换。没有复制或运行上游实现代码。下列源代码及文档已下载到维护 staging 并选读，用于比较流程思想、依赖与风险；完整下载清单和逐文件差异见本次维护报告。

本地版本：2026-10-21.1；来源记录修订：2026-10-21.2（仅补下载与来源核查）。范围：选择性路由、科学视觉合同、位图参考交付和实际审校。

| 原始仓库 | 固定 commit | 许可核查与取舍 |
|---|---|---|
| [K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills) | 593377bb048752abb0152deab9fbb1083a6087df | 根 LICENSE.md 已于 2026-10-21 重试取得并核对固定 commit 的 Git blob 哈希；MIT，Copyright (c) 2025 K-Dense Inc.；首次失败记录保留。借鉴先规范后迭代及日志，未导入网关脚本或模型评分门禁 |
| [lgwrightlab/schematic-figure](https://github.com/lgwrightlab/schematic-figure) | 09d8b6e98d04b91de6e8b6632b3356b9fc237417 | 本地 MIT。借鉴事实、对象和箭头审校；不引入完整 Node/Chrome 引擎 |
| [kilickursat/Scientific-figures-skillset](https://github.com/kilickursat/Scientific-figures-skillset) | 8fd9f97489ec282850b8bdee490b3072dd725533 | 本地 Apache-2.0；固定 commit 的未截断仓库树缺 canonical SKILL 与 QC 工具（不是下载失败），不安装，保留审计 |
| [Yuhang-Xiao/scientific-figure](https://github.com/Yuhang-Xiao/scientific-figure) | 9b42f4083a7af5ef0e33422dd02789393f7e5b72 | 本地 MIT；整体强制多阶段和缺失编辑依赖不适配，不安装 |
| [shreyas-makes/science-illustrations-skill](https://github.com/shreyas-makes/science-illustrations-skill) | 1cbc1c0846bd17c1a093bbb4f8cab3d622fa9db7 | 本地 MIT；内建工具、源语义和留白原则有用，补足钢铁与政策边界后自写入口 |
| [Grenzlinie/materials-science-figure-skill](https://github.com/Grenzlinie/materials-science-figure-skill) | 2be0b1007c1223cf2c62e76af65e8bb120493a8a | 未找到根 LICENSE；新 API/端点依赖与现有能力重叠，不安装或复制代码 |
| [liangdabiao/stem-illustration-skill](https://github.com/liangdabiao/stem-illustration-skill) | 80bc2bb1919db51f3afe67cd5921ccdfc850e733 | 未找到根 LICENSE；外部网关、过宽模板与固定尺寸规则不适配，不安装或复制代码 |

执行依赖只用已提供的 `imagegen`（按需）、本地文件/图像检查和项目现有可编辑绘图工具。无需新增 API 密钥、Python 包或网络服务。上游热度、自评和日期不构成功能验收；此版须以实际样稿检查记录判断。
