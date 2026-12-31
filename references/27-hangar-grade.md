# 七号机库定稿 · 整体反差、暗部细节和饱和度

适用于亮窗与暗室同框、背光漆面靠近裸钢、同时要保留暖直射光的场景。先按[分区测量](26-look-match.md)判断差异在哪里。以下是阿帕奇 R3.2 的实测案例，移植到其他场景时保留原来的曝光与灯光基线，逐项试用。

## 先决定该动哪一层

| 看到什么 | 先动什么 | 用哪里检查 |
|---|---|---|
| 门外过亮，机库内大片发黑 | 核对直射与环境回光、手动曝光和白平衡，再分别收高光与阴影的大范围反差 | 门外地坪、黑漆、座舱能否同时读清。不要为了看清一个角落提亮整幅 |
| 暗部已有亮度，漆面依旧平 | 先查曲率、粗糙度与真实反射，再调整局部曝光细节和面内明暗分离 | 看原尺寸铆钉、窗框与织带，另看无遮挡的平面。出现白边、脏点或噪声就减弱 |
| 红漆夺目，向阳漆面和背光钢件需要保留色差 | 按亮度、色相与材质收色，复核反光与近中性色 | 同看红漆、黄线、紫色镀膜、亮灰和向阳漆面。全景色度与个别颜色可以反向变化 |

## UE 基础设置与实测范围

UE 5.9 桌面延迟渲染，3840 × 2160，原生屏幕比例，SDR。六批最终视图共 18,000 次取样，手动曝光补偿随视点在 1.190 至 1.445 EV 之间变化。下表列固定项。各批均使用一个 `M_FlightlineResponse`，同一套调色覆盖全部机位。

| 项目 | 实测 | 检查重点 |
|---|---|---|
| 手动物理曝光、白平衡 | 开启，5450 K | 先核对相机对体积的覆盖。比较各分支时固定同一视点的曝光 |
| 间接光强度 | 1.324 | 先让背光面接到合理的环境回光。单独复核[遮蔽分工](18-occlusion.md) |
| Color Contrast 总控 | 1.041 | 基础反差略高于中性值 1，全图明暗跨度仍可能收窄 |
| Local Exposure 高光对比、阴影对比、细节强度 | 0.743、0.795、1.124 | 前两项缓和大范围明暗差，第三项保留较小尺度的层次。各自旁路看效果 |
| Color Saturation 总控 | 1.010 | 最终视图读到 W。场景脚本的 RGB 与总控向量为 `(1, 1, 0.975, 1.010)`，前三项来自配置 |
| Color Gain Shadows 的 RGB | 0.982、0.998、1.012 | 分别观察近黑与中灰。与亮部冷反光分开校准 |
| `r.Tonemapper.Sharpen` | 0.18 | 来自各批运行日志。另查细杆、轮廓和移动闪烁 |

## 定稿着色器怎样工作

[Flightline.ush](../assets/ue/Flightline.ush) 保留了定稿使用的 Custom 节点代码。文件头标记 R3.1，R3.2 沿用了这次雷达罩修复后的代码。下列码值使用 0–255 的显示尺度，公式说明只描述相应分支。

1. **整体明暗**。`lumaShift` 轻抬低亮度、压低中高亮度，最亮端逐渐减弱下压。只看第 116–117 行的基础项，输入 32、160、224、255 时分别约为 +1.40、−6.70、−8.54、−7.71 码。随后按漆色、反光、视角与距离调整。该示例在色调映射后运行，已截断的高光信息无法恢复。
2. **暗部细节**。`liftGain` 对近处中性暗面作小幅补偿，极黑与较亮位置逐渐退出。权重充分且亮度分母未触底时，单项贡献约 `0.017 × 0.304 × 255 ≈ 1.32` 码。`Lift` 是公式系数。另在半径 1 和 3 个显示像素的十字邻域采亮度，逐点按深度、法线和亮度差降权。`pivot` 围绕 56 码拉开符合条件的暗面，基础分量限制到 −4 至 +5.85 码，再乘上材质、距离和颜色相关权重。轮廓与硬折处减弱细节，避免把窗框印到壳面。
3. **饱和度和冷暖**。先用 `Chroma` 调整近处偏暖亮面，再从 RGB 减去亮度得到有色分量。根据通道跨度、明度、色相、粗糙度、金属度和光照方向缩短此分量。`Restrain=1` 时该分支最多压缩 57%，对判断为暖直射的部分最多削弱 95% 的压缩量。两者均为局部上限。最后 `NeutralTrim` 与 `Cool` 分别调整近中性色和反光，扣除色偏中的亮度分量。看钢件的蓝红差时同时看明度、相邻漆膜与真实反光宽度。

## 接线和复验

按[场景后处理](19-postprocess.md)的共用接线建独立 Post Process 材质，选 Scene Color After Tonemapping，Custom 输出 Float3 接 Emissive Color。五个纹理输入 `SceneIn`、`DepthIn`、`NormalIn`、`RoughIn`、`MetalIn` 分别接 PostProcessInput0、SceneDepth、WorldNormal、Roughness、Metallic 的 Color，默认 UV。下列九个标量母材质默认值均设为 0。定稿使用实例，混合权重 1，优先级 10。不要叠加其他示例。

| Custom 输入 | 实例参数 | 定稿值 | 读回字段 |
|---|---|---:|---|
| Gain | Local contrast | 0.942 | response_gain |
| Chroma | Highlight balance | 1.225 | response_chroma |
| Lift | Shadow lift | 0.304 | response_lift |
| Strength | Native match | 1 | native_match |
| Curve | Tone curve | 1 | tone_curve |
| Restrain | Chroma rolloff | 1 | chroma_rolloff |
| Cool | Steel balance | 1 | steel_balance |
| LocalGain | Surface separation | 1 | surface_separation |
| NeutralTrim | Illuminant trim | 1 | illuminant_trim |

**先确认旁路的含义。** 此代码的 `Strength=0` 返回早期参考分支，仍受 `Gain`、`Chroma`、`Lift` 影响。要看无附加材质的基线，仅从混合列表中暂时移除此项，保留相机和其他设置。单项试验时令 `Strength=1`，其余标量从零逐项提高。`Gain` 管小尺度细节，`LocalGain` 管面内分离。`Chroma` 与 `Restrain` 也应单测。若只需从零搭建简化试验，可选 [Optical44.ush](../assets/ue/Optical44.ush)，两例输入和开关语义不同。

[Hangar07.json](../assets/ue/Hangar07.json) 是上述案例的读回目标。使用[已有比对脚本](20-proof.md)时，将独立采集的最终视图、材质实例与同一批次的运行值按相同字段整理成 JSON。`manual` 与 `physical` 用 0 或 1，`passes` 为附加混合项数，`materials` 为本例材质名。控制台变量名含点号，保留完整键名。其他场景先另存并按实际目标调整。缺少读回项时标明未测，禁止用目标文件补值。

```sh
python3 "$SKILL/scripts/lookdev_check.py" "$SKILL/assets/ue/Hangar07.json" --runtime "$ROOT/Review/final-view.json"
```

最后换一处背景和一个未用来调参的视点，重开后检查静止与[移动稳定性](06-stability.md)。读回一致只能确认采集点的参数值，单项贡献仍需同机位开关对照。
