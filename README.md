# 超写实PBR历史游戏场景制作

**QQ:1093831691**　|　**交流群:1142083717**

这套 Codex Skill 用 **Blender** 制作可编辑的精细模型，在 **Unreal Engine** 中检验分层 PBR 材质、光照和后处理。适合复原历史建筑、街区、舰船、车辆和工业设施，也能用来排查已有工程里的穿模、塑料感、阴影过重和移动闪烁。

从有代表性的局部开始，先把比例、连接、表面和目标光照做完整，再推广到全场。仓库提供制作指南、检查脚本、对照图和 UE 参数示例。完整模型、场景工程和第三方插件需自行准备。

![豹 2 A7A1 黄昏实机效果对照，左为 V4.1，右为 V4.2](references/examples/backlight.png)

*同一观察位置的两轮实机效果。左侧为 V4.1，右侧为 V4.2。可以对照车体暗面、动力舱反光和地面接触。*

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

使用 [ahujasid/mcp-for-blender 的 GitHub 仓库](https://github.com/ahujasid/mcp-for-blender)（原名 blender-mcp）。先安装 Blender 和 [uv](https://docs.astral.sh/uv/getting-started/installation/)，再按上游说明安装插件并注册 MCP 服务。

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

再从自己的参考资料和一个小样开始。

> 使用 `$photoreal-pbr-historical-scenes`，按照我提供的老车站照片复原站台。最近可走到门口 1 米处。先制作一段石阶、铁栏杆和一扇木门，在 UE 中检查比例、接缝、材质、接地和黄昏光照，等我验收后再扩展到整个站台。

## 按任务查阅

| 想解决的问题 | 从这里开始 |
|---|---|
| 选年代、核对尺度、规划样段 | [史料与范围](references/01-evidence.md) · [质量与验收](references/10-quality.md) |
| 机械分件、绞索、接头和批量生成 | [硬表面](references/11-mechanical.md) · [生成顺序](references/16-generation.md) |
| 漆面、磨损、金属反射与 AO | [分层材质](references/17-layers.md) · [遮蔽分工](references/18-occlusion.md) |
| 实机灯光、相机覆盖和画面闪动 | [光照复核](references/14-lookdev.md) · [场景后处理](references/19-postprocess.md) · [移动稳定性](references/06-stability.md) |
| 对照已完成的场景 | [衣阿华号](references/09-iowa.md) · [豹 2 A7A1](references/15-leopard.md) |
| 检查实际读回与交付范围 | [验收证据](references/20-proof.md) · [归档与清理](references/08-release.md) |

完整索引见 [SKILL.md](SKILL.md)。脚本按需运行。`scene.py`、`transfer_check.py` 与 `lookdev_check.py` 使用 Python 3.9+ 标准库。`mesh_audit.py` 在 Blender 后台运行。`texture_audit.py` 需要 Pillow，`surface_fields.py` 需要 NumPy 和 OpenCV。案例中的参数仅用于对照，请根据自己的观察距离、场景尺度和设备重新校准。

## 使用与分享声明

欢迎大家学习、使用、Fork，也欢迎在此基础上修改、小范围试做、公开分享自己的非商业创作。分享仓库资料或改编版本时，请保留来源和适用许可，注明你做过的改动。

**请勿把仓库里的资料原样售卖、改名后转卖，或打包进付费资料合集。** 如需商业使用，请先通过页首 QQ 联系作者，另行取得授权。

本项目采用非商业许可，源码公开。文档、示例图片和参数文件适用 [CC BY-NC 4.0](LICENSES/CC-BY-NC-4.0.txt)，脚本和着色器代码适用 [PolyForm Noncommercial 1.0.0](LICENSES/PolyForm-Noncommercial-1.0.0.txt)。具体范围、例外与署名方式见 [LICENSE](LICENSE)。独立创作的作品不会仅因参考本项目而自动套用本仓库许可。引用仓库内容和使用第三方资源时，请分别遵守相应授权。
