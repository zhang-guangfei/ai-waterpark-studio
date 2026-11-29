# 第03课 · Blender + MCP 实际建模

状态：03.4 首个1m测试立方体已获截图验收；Windows工具版本已回报。Blender版本、MCP调用原始日志及校准场景文件待补。不要将截图等同于完整的MCP联通日志。

## 03.1 理解工作原理

Blender 是真实三维制作软件，负责网格、材质、动画及渲染。Codex 是 AI 建模执行者，可以编写 Blender Python（bpy）并操作工具。MCP（Model Context Protocol，模型上下文协议）是 AI 调用外部工具的标准接口。社区 MCP for Blender 由独立本地 MCP 服务程序和 Blender 插件组成，不是 Blender 基金会官方插件。数据流：用户→本地 Codex→MCP 服务→Blender 插件→当前 Blender 场景；结果沿相反方向返回。没有 MCP 也可用脚本/CLI 建模；MCP 便于交互读取和修改。当前聊天不能直接操作用户 Windows Blender。云端优先、建模本地执行，BLEND/GLB、截图和报告通过 GitHub 交接给 Work/Godot。

## 第一步：检查（实际操作）

1. 打开 Blender，Help（帮助）→ About Blender（关于 Blender），记录版本。先保存手头工程；后续测试用全新 General 场景。
2. Windows 开始菜单打开 PowerShell，逐条运行（不需要管理员权限）：
   - `uv --version`
   - `uvx --version`
   - `codex --version`
   - `git --version`
3. 打开本地 ChatGPT/Codex 桌面端，确认能进入本地项目（非远程云任务）。若 CLI 命令找不到但桌面应用可用，记录即可，不必为此重复安装 CLI。回报各项版本或报错原文，不上传令牌或密码。
4. 如果已安装旧 Blender MCP，先查看桌面端 Settings → MCP servers，或 `codex mcp list`，不要重复注册，不覆盖已有 config.toml。

## 03.2–03.3 安装与联通预习（待执行）

2026-11-29 查阅项目维护者的安装资料：当前名称 mcp-for-blender，旧教程可能使用 blender-mcp。采用手动分步安装，便于定位故障，不直接执行一键远程安装脚本。
- 若 uv/uvx 未安装：`winget install --id=astral-sh.uv -e`，重新打开 PowerShell 验证版本。
- 保存现有 Blender 文件并退出。运行 `uvx mcp-for-blender install-addon`，记录返回安装路径；重新打开 Blender，在 Edit → Preferences → Add-ons 搜索 MCP for Blender 并启用。若找不到，根据安装返回路径和维护者文档检查，不盲装第二份。
- 本地 Codex 桌面设置 MCP servers → Add server，名称 blender，STDIO，启动命令 uvx、参数 mcp-for-blender；如果只有完整命令栏，填 uvx mcp-for-blender。保存并重启；有 CLI 可用时等效命令 `codex mcp add blender -- uvx mcp-for-blender`。二选一，已有同名配置先检查。若 uvx 不在应用 PATH，用 `(Get-Command uvx).Source` 取得绝对路径。
- Blender 3D 视口按 N，打开 MCP for Blender 标签，确认服务启动；未启动时点击 Start MCP Server（名称随版本可能变化）。保持 Blender 运行；不要暴露本地端口到公网，不关闭系统安全保护，不启动多个相互冲突的客户端。
- Codex 新本地会话中输入 /mcp（支持时）查看工具；CLI 可用时 codex mcp list 只证明注册，不代表 Blender 连通。首先要求通过 MCP 读取当前场景、对象列表和实际返回，不修改场景；下一步在新的测试场景创建名为 MCP_Test_Cube 的 1m 立方体，不删除现有对象，并回读其尺寸与位置。实际界面截图、工具调用及回读共同验收；未成功不进入塔楼建模。
- MCP 具有修改场景和执行代码的能力。仅使用可信来源、限制在项目目录，保留正常审批，不给未知脚本全盘权限。使用完关闭不需要的服务。
- 资料：[维护者仓库](https://github.com/ahujasid/mcp-for-blender)；[Codex MCP 官方说明](https://developers.openai.com/codex/mcp)；[uv 文档](https://docs.astral.sh/uv/getting-started/installation/)。
- 本课没有在用户 Windows 电脑执行这些命令；实际软件兼容性与安装结果以用户反馈为准。

## 03.4–03.10 后续课程
通过联通验证后，学习 1m 校准块及人物代理、WP-002/003/004 塔楼粗模、多视角渲染自查、WP-005/006 曲线建模、WP-007/008 泳池组装、细化与材质、GLB 导出及引擎交接。任务与验收见[第02.7课交接任务书](第02.7课-Blender粗模建模交接.md)。不提前建模，不将概念图当作真实渲染。


## 03.4 实际结果及下一步
制作人回报 PowerShell：uv 0.11.19、uvx 0.11.19、codex-cli 0.172.0、git 2.54.0.windows.1，均正常返回。上传的真实 Blender 界面显示 MCP_Test_Cube，位置 (0,0,0)m，旋转 (0,0,0)°，缩放 (1,1,1)，尺寸 (1,1,1)m，MCP for Blender 标签可见。尺寸截图验收通过；尚无独立工具调用记录，不能凭截图认定全部MCP测试通过。Blender具体版本未提供；本次仅归档文字，不含截图和模型原件。

下一步：先在本地Codex通过MCP只读回查场景和测试块（记录实际工具名称、结果与Blender版本），再在单独测试文件内创建1m校准块（中心Z=0.5m，底部Z=0）和1.75m人体比例代理（底部Z=0，眼高标记Z=1.60m），用米制、保持比例、按需应用缩放；地面位于Z=0，物体互不重叠。这里Blender Z为高度。原测试立方体中心Z=0，底部Z=-0.5m，这不是尺寸错误，但不能直接作为站在地面上的校准件。另存至新项目可核实路径，不覆盖原文件；建议 assets/blender/wp-calibration-v01.blend，若已存在则新版本。回读实际尺寸、位置、单位、底部高度，提供真实视口截图与工具日志，保留可编辑文件。未通过不扩大任务。此操作尚未执行。完成后再进入03.5 M-001塔楼粗模。


## 03.5 M-001 正式任务
制作人已提交比例校准截图，眼高相机Z=1.60m可确认，其他数据及文件待核对。使用High思考深度，由本地Codex实际执行[完整任务书](第03.5课-M001滑道塔粗模任务书.md)。先校准后建模，真实渲染及自查迭代，保存可重现脚本及BLEND/GLB，独立分支提交，制作人验收后合并。当前仅归档任务，模型尚未执行。


## 03.6 总监审查
本地Codex已提交M-001 v02（候选分支 `feature/m001-tower-blockout`，`2a325ea`），制作人上传斜视图。总监初审与远端树、文本报告复核通过，实际二进制、其他图像、Godot通行未独立复测；制作人终验与合并待确认。见[03.6视觉审查](第03.6课-M001视觉审查与验收.md)。

## 03.7 M-002 正式任务
制作人确认M-001 V02验收并通过PR #1合并（8457ad5）。以冻结接口 assets/exports/wp-002-anchors.json 为基准，使用Extra High执行[完整M-002任务书](第03.7课-M002螺旋滑道程序化建模任务书.md)。先计算可行曲线，再生成截面扫掠网格及支撑；输出中心线与出口数据，真实组合渲染、视觉及几何复测后提交独立分支。实际滑道待建模，泳池与物理后置。


### 03.7 M-002 交付初审
制作人上传塔+滑道V03组合图；远端候选`cfed68f`实际存在。总监初审通过，待制作人验收合并。详见[审查](第03.7课-M002视觉审查与验收.md)。下一课M-003以已接受的出口锚点、落水区及回程预留为基准；正式水体与物理未开始。


## 03.8 M-003 正式任务
制作人已确认M-002 V03，PR #2合并main（f3916a8）。以已冻结slide_end、landing_target和回程预留为输入，执行[完整泳池任务书](第03.8课-M003泳池与入水设施建模任务书.md)。推荐High，复杂几何可Extra High；主池、独立落水区、低墙、两类台阶和金属梯，实际下凹池体、双路线几何验证、独立水面占位和地面开洞契约、真实渲染、独立分支提交。尚未实际建模，正式水体及玩法后置。
