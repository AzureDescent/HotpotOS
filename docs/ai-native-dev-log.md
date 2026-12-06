# HotpotOS（涮搭子）AI Native 开发记录

> **队伍**：DDC2026 · 12 号队伍 · 云汉龙队（`AzureDescent`、`fatumfaith`、`Nebulachenkejia`）  
> **仓库地址**：`https://github.com/AzureDescent/HotpotOS`  
> **提交跨度**：共 **58 个 Git Commit**（赛前空仓初始化与仿真雏形 `3` 个；黑客松 **48 小时赛程**现场冲刺完成 `55` 个：前 24H 连熬打通基础功能、25–36H 优化与 Bonus 功能、37–48H 休息调整、连续测试与展示筹备）

![AI Native 48H 终端开发轨迹](images/ai-native-terminal-summary.svg)

---

## 一、AI Native 工具链、分工与上下文工程

面对仅剩两天一夜的黑客松时间约束，团队在 **0 赛前业务代码复用、仅参考官方设备手册** 的前提下，采用 **Codex + ChatGPT** 与 **Antigravity + Gemini** 双平台并行驱动全栈开发：

| 维度 | 实际工程做法 | 解决了什么问题 |
| --- | --- | --- |
| **双人并行 + 结构协同** | `AzureDescent`、`fatumfaith` 通过 Codex + Antigravity 分头推进上层控制台/标定与底层机械臂/视觉，`Nebulachenkejia` 同步完成 CAD 结构件、相机支架 3D 打印与 MoveIt 联调 | 最大化压缩串行等待时间，后期通过标准接口与一键合入（`001b4a7`）打通全栈 |
| **持久化 Agent 规范** | 维护根目录 [`AGENTS.md`](../AGENTS.md)，约定模块边界、先模拟/冷锅验证原则、Git 协作纪律 | 避免每次开新会话都要重复解释硬件型号、坐标系与架构约定 |
| **交接文档驱动接力** | 中途交班时由 AI 整理 [`docs/handover.md`](handover.md)、[`docs/接手手册.md`](%E6%8E%A5%E6%89%8B%E6%89%8B%E5%86%8C.md) 与 [`docs/锅沿验证.md`](%E9%94%85%E6%B2%BF%E9%AA%8C%E8%AF%81.md) | 零帧切换接手：未参与前期机械臂调试的队员（及新接入的 Agent）能直接看懂硬件状态、已踩坑和坐标系公式 |
| **数据手册直接喂给 AI** | 将 PiPER-X 用户手册、Orbbec Gemini 305 资料、RDK 系统参数直接交给 AI 核对，让 AI 自动编写 Linux 零位标定与硬件诊断脚本 | 省去人工逐行翻阅底层 SDK 与 CAN 协议的试错成本 |
| **人机工作量比例与耗时** | 传统模式下仅基础环境与调试预计需约 **1 周**、全流程 **3 周起步**；AI Native 模式下 **前 24H 连熬完成基础闭环、25–36H 完成优化与 Bonus 功能、后 12H 休息调整与压测筹备**，约 **80% 代码由 AI 生成、20% 由人工关键修正与实机把关** | 让人类工程师把全部精力集中在“真实物理现象观察、几何与机械边界决策、安全兜底”上 |

---

## 二、48 小时三段式核心演进时间线（基于真实 Git Log 还原）

- **0–24H · 核心基础攻坚（连熬跑通）**：完成 RDK X5→S100 主控迁移、底层 CAN/视觉接入、屏幕手眼标定、`GlobalPlanner` 与双锅槽基础取放闭环；
- **25–36H · 体验优化与 Bonus 扩展**：完成 VLM 多模态识菜 6 连修、双模式 AI 陪聊、触屏一键下锅/自动取出、节拍提速与 ARM 触屏端轻量 3D 渲染优化；
- **37–48H · 调整、压测与交付准备**：团队轮休调整、开展 50–60 轮连续实机测试（后期成功率 90%+）、完成文档封装、3 分钟视频录制与路演准备。

| 阶段 | 关键 Commit 范围 | 主要产出与里程碑 |
| --- | --- | --- |
| **入场前准备（骨架与设备申请）** | `b65c574` → `bb4ae3f`（3 commits） | 申请借用 RDK X5 + Gemini 305 + 松灵 PiPER-X 6 轴机械臂；空仓初始化、`sim/check_workspace.py` 工作空间离线筛查、`scheduler.py` 单篮模拟计时、食客控制台雏形 |
| **阶段 1 · 状态机与任务总线** | `192b5b5` → `dfbca9e`（8 commits） | SQLite 持久化 `TaskManager`、v0.4 `GlobalPlanner` 状态机、ROS 2 Action/Service 适配器、多菜倒计时与陪聊初版 |
| **阶段 2 · 标定与真锅空间调度** | `e669788` → `92ecfb3`（18 commits） | 屏幕 3×2 AprilTag 手眼标定重构、DeepSeek 陪聊双模式、前端 1-to-1 Tag 配置器、`PotSlotScheduler` 双锅位调度、双视角捞菜、多路点出菜 |
| **阶段 3 · 全栈合入与车端守护** | `a05b071` → `9ac63b4`（5 commits） | WebGL2 3D URDF 数字孪生、防休眠脚本与 USB2CAN 热插拔守护、合入 `HotPotter` 底层栈并发布一键 `./start_all.sh` / `./stop_all.sh` |
| **阶段 4 · 多模态识菜与触屏实战** | `01db20a` → `3705b2c`（17 commits） | GLM-4V / DeepSeek 多模态自动识菜闭环、触屏大按钮看板与到点自动取出、取放节拍提速、ARM 触屏端轻量 3D 渲染极限优化 |
| **阶段 5 · 文档归档与最终安全收敛** | `30e037d` → `4c83a9f`（7 commits） | 重构 `README.md` 与 8 张过程实证截图归档；试验 Tag 0 墙面收纳位（`07e0370`，38 单测）后为现场稳定性收敛回退（`4ca12ff`），并追加非 CAN 模式即时安全中止、不抢示教控制权与大扭角 `J1>100°` 自动回 Home 解缠（`1fb3ac2`、`4c83a9f`） |

---

## 三、完整「需求 → AI 辅助开发 → 人工检查修改 → 实机验证」证据链

以下 6 条记录均直接对应仓库中的真实代码演进、文档沉淀与现场实物调试闭环：

### 案例 1：硬件瓶颈迁移（RDK X5 → RDK S100）与低摩擦 Web GUI 调试台重构

- **需求与现场痛点**：
  1. 早期文档（[`basic-env-check.md`](experiments/basic-env-check.md)）记录最初在 **RDK X5（8 GB 内存）** 上开展基础测试，但在三人并行开发与跑全栈节点时，明显感到 **8 GB 内存吃紧、算力难以流畅支撑核心控制与 Web 调试界面、且 X5 USB 口数量有限**。
  2. 同时，ROS 2 的 CLI 命令冗长繁琐，即使直接复制 Agent 生成的命令，队员仍需要耗费大量精力去理解参数与排查链路。
- **AI 辅助开发**：
  - 人工决定将主控切换至算力、内存（9.3 GiB）与 USB 资源更充裕的 **RDK S100 V1P1（PREEMPT_RT 实时内核）**，并明确以 Prompt 约束 Agent：**不要堆叠冗余 CLI，优先构建低摩擦的 Web GUI 调试界面与一体化后端**。
  - AI 快速生成了 [`hotpotos_backend/server.py`](../hotpotos_backend/server.py)（`:8770`）及可视化调试页、[`calibration/web_ui.html`](../calibration/web_ui.html)（`:8780`），以及面向桌面操作的一键启停脚本 [`start_all.sh`](../start_all.sh) / [`stop_all.sh`](../stop_all.sh)。
- **人工检查与修改**：
  - 现场联调中发现 MoveIt 2 链路复杂且偶尔发生起始 Bounds 越界（`code=99999`）、夹爪走 OMPL 超时（`code=-6`），于是通过 `hotpotos_backend` 直连 `piper_sdk`，并在退出脚本中严格禁止发送会触发伺服锁死的急停指令（见 [`server.py`](../hotpotos_backend/server.py#L4-L8)）。
- **实机验证结果**：
  - 主控成功迁移并稳定运行在 `RDK S100`；打开 `:8770` 即可一眼查看相机检测框、3D 坐标轴与六轴限位状态并完成示教/点位保存，开发与联调摩擦力大幅下降。

---

### 案例 2：漏网总是夹偏？—— MoveIt 轨迹可视化排查与屏幕手眼标定重构

- **现场现象与问题**：
  - 早期实机抓取贴有 `tag25h9` 的漏网时，机械臂末端**总是发生固定方向或跨视角的偏移，无法准确对准漏网柄**。
- **人工排查与定位**：
  - 团队没有盲目调参，而是通过 **MoveIt 给出的可视化逐段轨迹** 逐一排除变量：对比机械臂运动规划、关节限位与视觉识别输出，判断问题根源主要出在 **纸质小贴纸（23.4 mm）标定精度不足与单 Tag PnP 平面翻转歧义** 上。
  - 随后向 AI 清晰描述观测到的现象与猜想，要求彻底抛弃纸质小标定板方案。
- **AI 辅助实现与人工审查**：
  - 提交 `b519d8b`：AI 辅助从零构建 [`calibration/`](../calibration/) 工具链——用纯标准库在笔记本电脑玻璃屏幕上全屏绘制 **3×2 `tag36h11` 阵列**（单个黑框约 `71 mm`），后端运行基于 `CORNER_REFINE_APRILTAG` + 离群样本剔除 + `SE(3)` 非线性精修 + 2D 重投影 Bundle Adjustment 的求解器（[`calibration/solver.py`](../calibration/solver.py)）。
  - 人工核对实测刻度尺（`--measured-bar-mm`）并在车端完成 16 组多姿态（含俯仰/横滚/偏航与远近变化）样本采集（[`calib/config/handeye.yaml`](../calib/config/handeye.yaml)）。
- **实机验证结果**：
  - 标定结果收敛至 **LOOCV 平移误差 `3.19 mm`、旋转误差 `0.53°`**；在车端大幅度换视角 8 cm 实测同一点位，`base_link` 三轴偏差均 **`< 1 mm`**，漏网抓取偏移问题彻底收敛。

---

### 案例 3：真锅坐标变换方向踩坑 —— `tag_offset_m` 从世界系叠加改为目标 Tag 局部系右乘

- **需求与初版实现**：
  - 提交 `0c0be29`、`4120e92` 中，AI 辅助实现了双锅槽调度器 `PotSlotScheduler`，根据锅沿 Tag 位姿结合预设的 `position_m` / `tag_offset_m` 计算放篮目标位姿。
- **人工检查发现的 BUG**：
  - AI 初版实现（`b3e3496` 之前）直接把 `tag_offset_m` 简单按位置分量相加或与锅 Tag 倾角混在一起，当锅沿 Tag 并非水平放置、或目标漏网存在姿态旋转时，`+Z` 偏置并没有沿着漏网/锅口的真实竖直方向抬升，导致入锅/抬升空间方向偏斜。
- **人工修正（Commit `7b56dd4`）**：
  - 明确要求将 `tag_offset_m` 改为在目标 AprilTag 局部坐标系下**右乘**（`compose_poses(rel, Pose(tag_off, (0,0,0,1)))`），而额外的安全抬升 `z_offset_m` 则严格沿世界坐标系竖直 `+Z` 叠加，见 [`hotpotos/real_task_manager.py`](../hotpotos/real_task_manager.py#L67-L82)。
  - 同步补充提交 `106fbdb`（捞取检测后先回 Home 保证干净的 IK 分支）与 `053d51b`（双视角 `retrieve_view_1`/`2` 自动回退防遮挡）。
- **实机验证结果**：
  - 下锅与捞出阶段抬升方向笔直垂直于桌面/锅面，避免剐蹭锅沿。

---

### 案例 4：实机对 Tag 没反应 & 识菜错位 —— 贴纸防呆、前端配置与 VLM 闭环 6 连修

- **现场现象 1（Tag 贴反 + 前端硬编码冲突）**：
  - 实机调试时曾出现“机械臂对桌面上的某个食材 Tag 完全没反应”或“下菜对应关系全乱”的现象。人工核对实物后发现是**漏网上的 Tag 贴纸贴反了（ID 与菜品搞混），而早期代码把 `Tag <-> 菜品` 的 KV 映射硬编码在前端/配置里**，改一次映射就要改代码重启。
  - **人工干预与 AI 修复（`18925d8`、`ada7294`）**：要求 AI 在网页端增加「配置菜品（1-to-1 菜品与 Tag ID 配置器）」，保存后同步更新后端并由 `real_task_manager` 每次下单热重载 [`config/planner_real.yaml`](../config/planner_real.yaml)，现场贴错或换菜无需改代码即可秒级重映射。
- **现场现象 2（VLM 多模态识菜闭环的真实物理踩坑）**：
  - 提交 `b7c037e` 接入拍照自动识菜并弹出确认窗口后，现场连续遇到多个意料之外的物理与模型输出问题，通过人工盯屏对比逐一修正：
    1. **暗光抓拍误识 + Prompt 偏置**（`3b15cda`）：现场桌面黑布背景下抓拍偏暗且示例提示引导模型照抄菜名 → 加入暗光图像自动提亮预处理并清除 Prompt 示例偏置；
    2. **JSON 格式与数值异常**（`02af9f4`、`831177c`）：模型偶发返回嵌套列表 JSON、字符串 Tag ID、或将非涮煮物标为 `0s` 被强转 `1s` → 编写递归解包与严格清洗逻辑，并补充单测；
    3. **标签文字遮挡导致左右食材 Tag 互换**（`088d038`、`d06ab63`）：标注图上的 `TAG` 文字框刚好盖住相邻标签或顺序混乱 → 改为按像素 X 从左到右排序并把文字框画在 Tag 下方；同时在前端预览弹窗新增 **「一键交换」按钮**，即使极端光线偶发误配也能 1 秒人工纠正；
    4. **模型扩展**（`09bdf0b`）：进一步支持 `deepseek-flash` 多模态视觉模型并自动优先于 `glm-4v-flash`。

---

### 案例 5：局域网 HTTP 无法下单 & ARM 触屏端 4 轮极限性能优化

- **现象与排查 1（`28111ae`）**：
  - 现场通过局域网 `http://10.10.20.11:8000` 打开控制台点击下单毫无反应。排查浏览器报错发现：非 HTTPS 环境下现代浏览器禁用了 `crypto.randomUUID()`。人工定位后让 AI 手写 HTTP-safe 的 UUID v4 生成器 `makeId()`，立即恢复下单。
- **现象与排查 2（`8e70d79` → `0556e3d` → `3e6e35f` → `3705b2c`）**：
  - RDK S100 本机接 HDMI 触屏直接打开前端时，原版高帧率 **WebGL2 STL 3D 数字孪生** 在无独立桌面 GPU 的 ARM Linux 浏览器中退化为 CPU 软件光栅化渲染，导致触摸卡顿掉帧。
  - **4 轮 AI 联合调优过程**：
    1. `8e70d79`：将 WebGL 节流至 `10fps / dpr=1` 并放宽遥测轮询；
    2. `0556e3d`：检测到 `localhost` 自动降级为轻量 2D/3D 投影；
    3. `3e6e35f`：重写超轻量、带脏标记缓存（`liteKey` 未变化则跳过重绘）的 6 连杆胶囊机械臂 3D 投影渲染（[`arm_twin.js`](../hotpotos/web/arm_twin.js#L770-L866)），并新增一键「🍲 一键下锅」大按钮；
    4. `3705b2c`：通过 UA 检测 `aarch64 / arm`（`/aarch64|armv[678]|linux.*arm/i`），无论通过板端本机还是局域网访问，在 ARM Linux 浏览器上自动关闭软件 WebGL 并启用轻量 3D Canvas。
- **实机验证结果**：
  - RDK S100 触屏端界面流畅度与响应速度恢复正常水平，3D 姿态仍保持同步更新。

---

### 案例 6：底层硬件避坑、节拍加速与安全性加固

- **底层硬件踩坑实录（已沉淀在 [`docs/handover.md`](handover.md)）**：
  - **USB3 供电掉线**：Gemini 305 插在 `Bus 02` 且开启 `frame_sync` 时每 13 秒触发 `LIBUSB_ERROR_IO` 掉线 → 固定改插 **`Bus 04` USB3 口** 并关闭 `frame_sync / point_cloud / ir`；
  - **手动曝光掉帧**：手动曝光设 `120` 触发慢快门导致整条视频流掉至 `1.3 FPS` → 调整为 `exposure=60, gain=24`；
  - **示教模式切使能掉臂**：`TEACHING_MODE` 下直接发 `MotionCtrl_1(0x02)` 会令 6 轴失能掉臂 → 改为先切 `STANDBY(0x00)` 再 `EnablePiper()` 再切 `CAN_CTRL(0x01)`；
  - **USB2CAN 热插拔守护**：编写 [`tools/can_up.sh`](../tools/can_up.sh)、[`tools/can_watch.sh`](../tools/can_watch.sh) 与 systemd/udev 服务（`bb82b32`），开机/重插自动配置 `1 Mbps`。
- **人工质疑与物理安全加固（对应实证图 3 与最新提交 `1fb3ac2`）**：
  - 在 `7400e29` 修正夹爪倒扣姿态后实机仍报限位失败，团队成员直接向 AI 发出追问质疑（见图 3：`03-human-question-blindzone-debug.png`），经运动学共同排查最终定位是 **`tag 3` 离基座过近、落入了 PiPER-X 竖直向下的近身盲区**，随即调整桌面安全工位范围；
  - 后期安全加固提交 `1fb3ac2` 进一步杜绝了两类真机隐患：**运动循环中不再重复发送 `MotionCtrl_2` 避免抢夺切入示教的控制权（非 CAN 模式立即中止）**，且 **`retrieve_view` 若命中 `|J1| > 100°` 的大扭角视角则强制先回 Home 解缠再执行笛卡尔下探**。
- **节拍提速（`a80a24b`、`17df192`）**：
  - 人工观察实机动作偏慢后，让 AI 精简动作间停顿、加快夹爪稳定等待、快速切换检索视角并跳过取出后多余的 `go_home`，同时将抓后默认抬升高度 `lift_z_m` 调至 `0.09 m`。
  - 最终实测：**从点击下锅到入锅约 `20 s`，取出约 `10 s`**；累计连续运行 **50–60 次**，后期取放成功率达 **90% 以上**（偶发失败集中在入锅未放正导致二次不易夹取）。

---

## 四、人工 Review 与真机安全兜底机制

为防止 AI 生成代码直接上真机产生碰撞或失控风险，团队严格执行四级安全兜底：
1. **AI 单元测试 + Mock 仿真前置**：AI 为核心状态机、调度队列、多模态解析与遥测桥接编写了自动化单元测试（当前 `HEAD @4c83a9f` 为 **37 项**稳定基线；此前分支试验 Tag 0 墙面收纳位时曾扩展至 **38 项**全过，后于 `4ca12ff` 回退收敛，见 [`tests/`](../tests/)），所有新逻辑先过单测与 `python3 -m hotpotos.console --mode mock` 推演。
2. **人工示教关键点位**：由人工手动示教并记录 `startpoint`、`endpoint` 及多路点（`serve_waypoints_joints_rad`、`pot_view`、`food_view`、`retrieve_view_1/2`），大幅降低在线规划穿模或奇异解风险。
3. **规划前轨迹校验 + 低速运行**：每次规划执行前判断路径可行性与软限位（`speed_ratio: 0.22`、`clearance_m: 0.01`），仅在冷锅常温水下开展测试。
4. **物理与软件双急停**：保留软件 `/control/stop`、后端 `:8770` 急停按钮与物理电源插头急停；遇到早期掉漏网等异常情况可立即断电并恢复。

---

## 五、AI Native 开发过程实证截图（需求 · 对话 · Diff · 排障 · 实机）

以下原始过程截图均按 **“需求提出 → AI 工具接手与代码 Diff → 人工质疑与物理排障 → 调试台与单测/实机验证”** 顺序留存：

| 1. 需求与架构演进（双视角与接口边界 → AI 54s 升级 v0.4） | 2. Codex CLI 接手队友代码（3H DDL + `rdk-docs` + `global_planner.py` Diff） |
| :---: | :---: |
| ![需求与架构演进](images/01-architecture-dual-view-prompt.png) | ![Codex接手与代码Diff](images/02-codex-handover-coord-diff.png) |

| 3. 人工实测质疑 AI 并联合定位 PiPER-X 近身盲区（`7400e29`） | 4. IDE GitLens 提交链与触屏主控重构 Diff 审阅（`3b15cda ↔ 48334c0`） |
| :---: | :---: |
| ![人工质疑与盲区排查](images/03-human-question-blindzone-debug.png) | ![GitLens与代码Diff审阅](images/04-gitlens-review-console-diff.png) |

| 5. 低摩擦 Web 调试台 5 点重构需求与 S100 部署 | 6. `:8770` 调试后台实机运行（CAN 正常 + Tag 0/3 坐标 + `succeeded`） |
| :---: | :---: |
| ![调试台重构与部署](images/05-backend-refactor-prompt-deploy.png) | ![调试后台实机验证](images/06-backend-realtime-tag-pose.png) |

| 7. 过程分支 Tag 0 收纳位拓展与 `38/38` 单测快照（`@07e0370`，后收敛回退） | 8. `:8000` 主控制台 `ROS 2 实机模式` 成品（点菜计时 + 3D 孪生 + 陪聊） |
| :---: | :---: |
| ![收纳位拓展与38项单测](images/07-storage-extend-38-tests-pass.png) | ![主控制台与3D孪生实机界面](images/08-console-3d-twin-real-mode.png) |

---

## 六、现场开发与调试实拍留存

| 联合调试全栈实物一览（RDK S100 + 触控驾驶舱 + 双漏网 + 电热锅） | 现场联调俯视（RDK S100 + PiPER-X + CAD 结构支架开发） |
| :---: | :---: |
| ![联合调试全栈实物一览](images/joint-debugging-overview.jpg) | ![现场调试俯视图](images/field-debug-overview.jpg) |

| 侧面视角 1（手眼相机垂直支架 + 漏网 Tag 夹取） | 侧面视角 2（多角度对位与工位布局调试） |
| :---: | :---: |
| ![侧面调试图1](images/apriltag-pick-side-1.jpg) | ![侧面调试图2](images/apriltag-pick-side-2.jpg) |
