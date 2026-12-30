# 局部 AO 的同条件测量

适用于孔底发黑、盖板像浮起、用户怀疑 AO 太弱、切换设置后全图几乎无变化。先查[遮蔽分工](18-occlusion.md)。这个工具只负责静态机位的材质 AO 置白实验。单独切换短程遮蔽、凹缝权重、阴影、反射和后处理，需要各自的参照组。

## 拍摄

1. 预先圈定包含接缝和邻近开放面的原尺寸矩形。另留一块未改面、一个反面视角。避开半透明层、会动的植被、画面边缘和其他遮挡物。只改一个变量，保持几何、时间和渲染设置一致。
2. 在同一运行路径分别采集正常状态与只将最终材质 AO 置为 1 的状态。使用相同方式建立动态材质实例。保留原生受光图和 Material AO 缓冲，建议同时拍 Base Color 和正常复测。在反射测试中不要顺便改变曝光。
3. 同一机位的相机参数相同仍可能出现像素错位。记录进入机位前的顺序、相机切换和历史重置、预热帧、实际触发帧、固定步长及抗锯齿设置。由运行读回和日志构造这些字段。用不同帧序生成的通道总览只作目检。校验方式见[证据检查](20-proof.md)。

## 输入

一个机位一张 UTF-8 CSV，每行是一张独立采集的图。表头如下。

```csv
role,image,camera,pose,exposure,light,quality,aa,order,warmup,frame,instances
normal,Reviews/on.png,V03,pose03,meter1,rig1,high,taa1,routeA,40,105,midA
white,Reviews/off.png,V03,pose03,meter1,rig1,high,taa1,routeA,40,105,midA
ao,Reviews/ao.png,V03,pose03,meter1,rig1,high,taa1,routeA,40,105,midA
ao_white,Reviews/ao-white.png,V03,pose03,meter1,rig1,high,taa1,routeA,40,105,midA
```

`normal` 与 `white` 是受光图，`ao` 与 `ao_white` 是同两种状态对应的 Material AO 缓冲。可加 `repeat` 复拍正常画面，加 `base` 和 `base_white` 成对检查基色。输入为项目内同尺寸 8 位 PNG，支持灰度、RGB、RGBA，忽略 Alpha。高位深或 HDR 需先确认编码与物理含义，不能默默降成 8 位。

除角色和路径外各列须完全一致。`warmup`、`frame` 为非负整数。其余列可以填实测值组合或关联归档记录的稳定摘要。`pose` 包含位置、旋转、视场与焦距，`exposure` 包含物理曝光、白平衡和局部曝光，`order` 包含路径、切换与步长，`instances` 标识相同受影响的组件、槽和实例创建方式。示例的短标签仅用于展示格式。工具无法校验手填字段是否真实，保留每张截图的实际读回。

```sh
python "$SKILL/scripts/ao_compare.py" "$ROOT" Reviews/samples.csv --rect 350 110 1350 900
```

坐标以左上角为原点，左上包含、右下排除。外部 Python 需 NumPy、Pillow。成功在标准输出打印 JSON，输入不匹配或空选区会退出并报告原因。不要缩放或平移截图来制造匹配。

## 解释差异

工具按 0.2126、0.7152、0.0722 加权 RGB 显示码值。先筛 `ao_white` 中接近白色的像素，再用其与 `ao` 的差分选出凹缝和开放区。示例默认 `--white-min 249 --cavity-min 32 --open-max 3`，表示置白后至少 249，变亮至少 32 的算凹缝，绝对差不超过 3 的算开放区。先看实际缓冲分布再定阈值，同一次试验不要为追求结论改变选区。

- `mean_delta` 为受光图置白后减去正常值，正数表示关闭材质 AO 后变亮。分区同时报告像素数、平均绝对差及第 95 百分位。检查开放面是否被一起压暗。
- `repeat_mae` 估算自然波动。`above_repeat` 仅表示平均变化的绝对值大于该次复测误差。缺少复测、差异低于噪声或变化主要在轮廓处时，保留不确定性。
- `base_rgb` 单独比较 RGB 三通道。若关闭 AO 后基色明显变化，先排除时序、实例路径和透明层差异，再查是否把遮蔽写入了颜色。不要直接认定是贴图错误。
- 这些区域由 AO 缓冲选出，适合验证路径是否起作用。还应检查参考照片中应该有遮蔽、却完全没有被选中的接头。变更模型后不要将两套不同几何的像素差全部归因于 AO。
