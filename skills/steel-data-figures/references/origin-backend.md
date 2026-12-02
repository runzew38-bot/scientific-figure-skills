# 可选 Origin 后端：本机试点结果

截至 2026-11-02，EditaPlot 固定提交 `d93cd319c789d078da55acd75d120209b9288c83` 已在独立 `steel-origin-figures` 环境完成三类合成烟测：拉伸叠图、TDS 多谱线、已提供 Obs/Calc/Bkg/Diff 的 XRD。新 OPJU 在自有隐藏实例中重开，源列、数值、单位、曲线数均反读通过，轴与画幅由 runtime 的真实读回验证，PNG/PDF/TIF 均生成，原始 CSV 哈希不变。

**当前不能作为投稿导出后端。** 实际查看三类 PNG 都有 Origin 自带 `demo` 水印。技术连通成功不等于有效许可。配置默认 `enabled: false`；`scripts/origin_backend.py` 只做只读诊断，生产 `render` 会清楚拒绝。继续使用既有 Matplotlib 后端。没有去水印、修改许可或注册表，也没有购买或接受许可证对话。

## 检查方法

```powershell
python scripts/origin_backend.py probe --config ~/.agents/skills/hss-shared/origin-backend.json
```

配置查找顺序为 `--config`、环境变量 `HSS_ORIGIN_BACKEND_CONFIG`、全局 `.agents/skills/hss-shared/origin-backend.json`、`.codex/skills/hss-shared/origin-backend.json`。探测校验固定源码全部哈希和版权文件，再用配置中的专用 Python 读取包版本；不启动 Origin、不接管既有 Origin 会话。

诊断中的 `runtime_ready: true` 仅说明源码和独立依赖就绪；`production_ready` 仍为 `false`。不得通过手改 `enabled` 或复用合成验收脚本声称已获得生产可用性。许可恢复后，应重新做新文件导出与目视验收，再实现并验证可启用的生产分支。

## 适用边界

- 上游作用是结构化数据表 → 新 Origin 工作簿/曲线 → 新 OPJU，不是任意旧 OPJU 的通用编辑器；不自动接管真实 `TDS.opju`。
- 三类验收只用合成数据，不计算科学指标，不替代拉伸分析、TDS 分峰或 XRD 精修。XRD 的 Obs/Calc/Bkg/Diff 已由输入给出；缺项不补造。
- 实测连通本机默认 Origin 2021 9.8002；上游对此版本标为 `compatible_unverified`。本次有限烟测不代表所有模板/中文文字可用；Origin 2022 未切换/重注册。
- 专用环境未改全局 Python 或 `steel-research-v2`。未运行 EditaPlot 的 `setup`、未安装另一个宽泛 skill。Apache-2.0、NOTICE、第三方声明和冻结哈希均保留。
- EditaPlot 代码免费；Origin 为另有许可的软件。是否还需要付费取决于现有许可，本次没有确认有效生产许可，也没有代购或订阅。

详细证据：`~/Documents/Codex/hss-skills-src/audit/figure-upgrade-20261102/origin-report.md`。其中包含真实 API、版本、输入与输出哈希、OPJU 重开读回，以及 demo 水印限制。
