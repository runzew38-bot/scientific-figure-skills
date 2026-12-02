# 字体、画幅与渲染诊断

本库独立实现的按需工具；不复制上游模板或其固定问卷。现有PDF字号、面板和碰撞工具继续按[原接口](nature-figure-qa.md)使用。

## 字体只有一个维护实现

共享资源`hss-shared/font_support.py`检查本机字体的实际FreeType字符表，优先选择可覆盖中英、κ/γ、正负号和单位的字体。主绘图样式与共享绘图样式都调用这一实现；不安装字体，不修改全局字体设置。

`style_presets.style_context('steel')`默认探测混合字符；已知本图文本时可传`font_text='应力 / MPa κ γ'`。返回的`font_probe`记录实际字体名称/路径、缺字、单一实现版本和SHA256。缺字体为`no_font_found`，覆盖不足为`coverage_incomplete`；不是已验证通过。数学表达、混合字体和字体成形仍看最终渲染。

正常安装和源仓按明确布局找共享资源；隔离候选可传`shared_font_path`为共享文件或其目录。适配器不向祖先搜索正式库，不因位于audit内而偷偷使用已安装旧版。

`get_style()`仍有私有`_palette_colors`和新增`_font_probe`，不要把整个返回字典直接交给rcParams；使用`style_context`或现有apply接口。`apply_publication_style`仍是显式全局修改接口；普通绘图优先用可恢复的context。

## 画幅与灰度

共享和主样式默认保留画布，`bbox_inches='tight'`只在明确要求裁剪时使用。裁剪会改变成品物理尺寸；需要精确mm/英寸尺寸时用现有`figure_export.export_figure`的默认`bbox_inches=None`，其内部也会隔离外层tight设置。

`grayscale_preview=True`额外生成`<base>.gray.png`。有主PNG时从其已导出的字节生成灰度副本；无主PNG时用相同画幅/导出设置渲染预览。透明度保留，预览记录在`report['previews']`，不会混入正式`outputs`。预览不会重存主PNG，不改变其尺寸或颜色，也不覆盖同名旧文件；所有目标在导出前预检。灰度只是辅助检查颜色编码，不自动认证可及性。

```python
with style_context('steel', font_text='应变 应力 κ γ MPa') as used:
    fig, ax = plt.subplots(figsize=(3.5, 2.5))
    ax.plot(strain, stress, label='试样 A')
    qa = audit_rendered_figure(fig)
    exported = export_figure(
        fig, output_base, formats=('pdf', 'svg', 'png'), dpi=300,
        grayscale_preview=True, write_manifest=True,
        provenance={'font_probe': used['font_probe'], 'data_origin': 'actual input'},
    )
```

此例中的数组、数据身份及输出目录必须用当前任务的真实值；不是演示数据注入接口。

## 内存画布检查

从[scripts/render_qa.py](../scripts/render_qa.py)调用`audit_rendered_figure(fig, tolerance_px=0.5, tick_padding_px=0.0)`。它真正draw后检查：缺字/渲染警告、可见文字超出画布、同一轴相邻刻度标签重叠。参数是像素容差，不是期刊标准。

返回`no_machine_flags`仅表示覆盖到的项目未命中；`flags_require_review`提示逐项对照，`coverage_incomplete/cannot_assess/not_applicable`保留真实覆盖状态。它不更改数据、坐标范围或图例，不判断误差模型、图例遮数据、材料机制、最终PDF对象或录用条件。刻意重叠和特殊嵌图应人工判读，不能删除曲线/误差棒来清除告警。

改变字体、尺寸或布局后检查受影响的输出。只改一处图注无需启动整套检查；技术告警与未解决的数据问题按受影响范围处理，不能自动否决整张图或已复核结果。
