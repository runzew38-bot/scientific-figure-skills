# 可编辑场景与 PPTX 衔接

`scripts/schematic_scene.py` 是独立实现的小型概念图工具，仅支持矩形、椭圆、文字与有锚点的直线连接。不是任意 SVG 转换器，也不做相鉴定、物理模拟或位图重建。

用户提供参考截图并要求单图 PPTX 时，入口见[单图截图重建](reference-to-pptx.md)。

## 场景与修改

以 `examples/editable-scene.json` 的合成流程为模板。对象稳定 ID、角色、来源及 concept/observed/inferred/hypothesis 状态分开保存；非 concept 对象/箭头需来源定位。组名在 SVG 中保留为原生 `<g>`。图的尺度须声明 schematic_not_to_scale；真实测量图使用数据图能力。

```powershell
python scripts/schematic_scene.py build --input scene.json --out new-scene
python scripts/schematic_scene.py build --input scene.json --edits edits.json --out revised-scene
```

编辑接口只允许移动、改标签和颜色，保留角色、证据身份与连线拓扑。连线端点由对象几何重新求解，**不提供避障布线**。移动组内对象要明确列出各对象；不承诺自动移动整个组。改字会标记 `labels_need_semantic_review`：标签可以改变图意，拓扑不变不证明科学含义不变。

输出 scene.json、scene.svg、scene-manifest.json；哈希、父版本和 edits 用于核对来源及版本。新目录导出，拒绝覆盖。示例一律为合成流程，不是材料机理证据。

## 原生可编辑 PPTX（实验分支，默认关闭）

本机演示运行时在保存终稿、全部结构校验及终稿反导入渲染完成后，进程退出码为 `3221226505 / 0xC0000409`。已生成的合成PPTX单独检查正常，但**不能把这次CLI记为成功**，也没有修复底层运行时。桥接脚本默认在载入该运行时前拒绝执行；当前正常使用SVG或已可用的演示工具，不自动调用本实验分支。仅在后续明确测试此运行时故障时追加 `--experimental-runtime`，保留非零退出码，不吞异常。不会修改插件包或为绕开故障强制安装替代依赖。

需要 PPTX 时先读取当前可用 Presentations 技能，使用其实际 runtime 与 `load_workspace_dependencies` 返回的路径。`scripts/scene_to_pptx.mjs` 接口：

```text
node scene_to_pptx.mjs --experimental-runtime --scene-dir new-scene --out new-pptx 
  --runtime-modules CURRENT_NODE_MODULES --presentation-skill CURRENT_PRESENTATIONS_SKILL_DIR
  --python CURRENT_BUNDLED_PYTHON
```

不要把上述 CURRENT 占位符当路径执行，不硬编码插件缓存版本。工具先验场景哈希，再创建单页原生文字、形状和有附着关系的连接线；通过当前演示工具的完整性、尺寸、字体与导入核验后，产出 `final/scene.pptx`、最终文件反导入渲染图、版本记录及私有验收回执。实际使用仍检查成图；新建文件失败时不把中间候选称为成果。

```text
python schematic_scene.py inspect-pptx --pptx new-pptx/final/scene.pptx --scene-dir new-scene
```

此检查比较画布、稳定名称、文字、几何、连接目标及嵌入图片数量。布局修改后应在 scene JSON 改动并重导出，保证 SVG/PPTX 同源；PPTX 手动改动不会自动回写 SVG。PPTX 保留独立命名对象，**不保证 SVG 分组转换为 PPTX 原生组，也没有 PPTX→SVG 往返编辑**。原生 PowerPoint 的字体/移动交互需目标应用实测，本工具的 OOXML 和便携渲染核验不能替代它。

## 来源

本工具为本库独立实现，未复制 Vivid Illustration 的受限代码、素材或转换器；只采用稳定对象、关系与可编辑输出的一般设计。由现有 Presentations 能力实际生成 PPTX，保持职责边界。
