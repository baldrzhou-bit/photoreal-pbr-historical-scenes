# 超写实PBR历史游戏场景制作

**QQ:1093831691**　|　**交流群:1142083717**

**当前版本 V4.3** · Blender 精细建模与 Unreal Engine 原生实时渲染

这套 Codex Skill 适合复原历史建筑、街区、舰船、车辆、航空器和工业设施。先按史料和实际尺度完成一段可近看的样件，在本地 UE 里检查接缝、材质与光照，再把验证过的做法用到全场。

![豹 2A7A1 在黄昏训练场的 UE 原生实机全景](references/examples/dusk.png)

*豹 2A7A1 · 黄昏训练场 · UE 5.9 原生画面。低角度阳光照亮漆面，背光处仍能看清轮组，履带与土路之间有连续的接触阴影。*

[查看近景与本地 UE 调校步骤](references/15-leopard.md) · [装甲漆面](references/examples/plate.png) · [钢索绞股](references/examples/cable.png) · [主动轮与泥痕](references/examples/hub.png)

仓库包含制作指南、检查脚本、实机参考图和 UE 参数示例。请准备自己的参考资料、工程和插件。安装 Skill 后，先在目标关卡完成一个样段，按实际材质、光照和设备调整参数。

### V4.3 的关键变化

近观模型增加[按零件对验证装配](references/21-interfaces.md)。可直接从已保存的 Blender 母版生成带交叠标色的剖面，核对间隙和支承关系。检查表能识别变更过的母版和剖面。以[观察头与短舱的返修](references/25-case.md)为例，了解为什么仅核对分件清单会漏掉穿模。

保留原有命令。旧项目可先挑一组接头试用。新建接口记录请从 [scene.py 的台账说明](references/10-quality.md)开始。

## 接入说明

完整的交互制作流程需要 **Blender MCP** 和 **UE MCP**。Skill 提供制作与验收方法，两端的 MCP 负责连接实际软件。只查阅指南或运行离线检查脚本时，可以不启动编辑器。

### 1. 安装 Skill

在已安装 Git 和 Codex CLI 的环境中，将仓库克隆到 [Codex 用户技能目录](https://developers.openai.com/codex/skills/)。

**macOS / Linux**

```sh
git clone https://github.com/baldrzhou-bit/photoreal-pbr-historical-scenes.git "$HOME/.agents/skills/photoreal-pbr-historical-scenes"
```

**Windows PowerShell**

```powershell
git clone https://github.com/baldrzhou-bit/photoreal-pbr-historical-scenes.git "$HOME\.agents\skills\photoreal-pbr-historical-scenes"
```

也可以在 GitHub 的 **Code → Download ZIP** 下载并解压。把包含 `SKILL.md` 的文件夹改名为 `photoreal-pbr-historical-scenes`，放到用户主目录的 `.agents/skills/` 下。只想在某一个项目使用时，放到项目根目录的 `.agents/skills/` 下即可。两种位置选一处。

如果以前安装过同名 Skill，先检查原目录，避免重复安装。保留 `agents/`、`references/`、`assets/` 和 `scripts/` 的相对位置。

### 2. 连接 Blender MCP

使用 [ahujasid/mcp-for-blender 的 GitHub 仓库](https://github.com/ahujasid/mcp-for-blender)。先安装 Blender 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再按上游说明安装插件并注册 MCP 服务。

```sh
uvx mcp-for-blender install-addon
codex mcp add blender -- uvx mcp-for-blender
```

在 Blender 的 **编辑 → 偏好设置 → 插件** 中启用 **MCP for Blender**。在 3D 视图按 `N`，打开对应面板，确认服务已启动。若未启动，点击 **Start MCP Server**。

### 3. 连接 UE MCP

以下以 UE 5.9 的 [Unreal MCP 插件](https://dev.epicgames.com/documentation/en-us/unreal-engine/unreal-mcp-in-unreal-editor) 为例。打开目标工程，在 **编辑 → 插件** 中确认 Unreal MCP 已启用，并在编辑器内确认服务地址。使用其他 UE 版本或 MCP 实现时，以对应插件的接入说明为准。

若使用默认本地地址，运行以下命令。

```sh
codex mcp add unreal --url http://127.0.0.1:8000/mcp
codex mcp list
```

端口已变更时请替换为编辑器显示的地址。多工程并行时，确认每个端口对应的工程和地图。已有可用连接时无需重复注册。请只在可信环境中开启编辑器控制，并先保存工作副本。

### 4. 验证并开始制作

新开一个 Codex 会话，输入 `$photoreal-pbr-historical-scenes`。如果没有出现，检查目录层级并重启 Codex。先用一次只读检查确认两端连通。

> 使用 `$photoreal-pbr-historical-scenes`，只读检查 Blender 和 UE 的连接。列出当前 Blender 文件、单位、UE 工程和活动关卡。暂时不要修改或保存任何文件。

### 5. 在本地 UE 验收第一个样段

可以直接使用下面的提示，把题材和最近观察距离换成自己的需求。

> 使用 `$photoreal-pbr-historical-scenes`，按照我提供的老车站照片复原站台。最近可走到门口 1 米处。先制作一段石阶、铁栏杆和一扇木门，按 Skill 的原生近观标准在本地 UE 里完成材质和黄昏光照。给我看站台全景、栏杆与石阶接头的近景、门廊背光面，并在走动时检查细杆闪烁。保存并重开关卡复核，等我验收后再扩展到整个站台。

验收时看三处。铁栏杆的反光应随视角移动，掉漆处能辨出裸钢。石阶接地处有阴影，缝里仍看得见石材颗粒。门廊背光面保留木纹，走近时门框边缘没有亮边和闪动。若效果不符合预期，按[材质](references/17-layers.md)、[光照](references/14-lookdev.md)、[场景后处理](references/19-postprocess.md)的顺序排查。

## 按任务查阅

| 想解决的问题 | 从这里开始 |
|---|---|
| 选年代、核对尺度、规划样段 | [史料与范围](references/01-evidence.md) · [质量与验收](references/10-quality.md) |
| 机械分件、绞索、接头和批量生成 | [硬表面](references/11-mechanical.md) · [生成顺序](references/16-generation.md) |
| 剖切、自交、装配间隙、曲面展开 | [接口检查](references/21-interfaces.md) · [复杂曲面](references/22-curves.md) |
| 判断材质表现、量化局部 AO | [外观验收](references/23-surface-review.md) · [局部对照](references/24-ao-measure.md) |
| 峰值试跑与修改后复测 | [资源和依赖](references/07-team.md) |
| 漆面、磨损、金属反射与 AO | [分层材质](references/17-layers.md) · [遮蔽分工](references/18-occlusion.md) |
| 实机灯光、相机覆盖和画面闪动 | [光照复核](references/14-lookdev.md) · [场景后处理](references/19-postprocess.md) · [移动稳定性](references/06-stability.md) |
| 查看实机场景案例 | [衣阿华号](references/09-iowa.md) · [豹 2 A7A1](references/15-leopard.md) |
| 检查实际读回与交付范围 | [验收证据](references/20-proof.md) · [归档与清理](references/08-release.md) |

完整索引见 [SKILL.md](SKILL.md)。脚本按需运行。`scene.py`、`transfer_check.py` 与 `lookdev_check.py` 使用 Python 3.9+ 标准库。`mesh_audit.py` 在 Blender 后台运行。`texture_audit.py` 需要 Pillow，`surface_fields.py` 需要 NumPy 和 OpenCV。局部 AO 比对需要 NumPy 和 Pillow。实体求交在独立 Python 环境中使用 NumPy 和 manifold3d，网格读取使用 Blender 自带的 Python。可用 `python3 scripts/test_v43.py` 运行离线回归，配置 `BLENDER_PATH` 和上述依赖后可覆盖临时母版、实体求交和验收。缺少可选依赖的用例会明确列为跳过。

案例中的参数仅用于对照，请根据自己的观察距离、场景尺度和设备重新校准。

## 使用与分享声明

欢迎大家学习、使用、Fork，也欢迎在此基础上修改、小范围试做、公开分享自己的非商业创作。分享仓库资料或改编版本时，请保留来源和适用许可，注明你做过的改动。

**请勿把仓库里的资料原样售卖、改名后转卖，或打包进付费资料合集。** 如需商业使用，请先通过页首 QQ 联系作者，另行取得授权。

本项目采用非商业许可，源码公开。文档、示例图片和参数文件适用 [CC BY-NC 4.0](LICENSES/CC-BY-NC-4.0.txt)，脚本和着色器代码适用 [PolyForm Noncommercial 1.0.0](LICENSES/PolyForm-Noncommercial-1.0.0.txt)。具体范围、例外与署名方式见 [LICENSE](LICENSE)。独立创作的作品不会仅因参考本项目而自动套用本仓库许可。引用仓库内容和使用第三方资源时，请分别遵守相应授权。
