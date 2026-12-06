# HotpotOS（涮搭子）

> **DDC2026 地瓜机器人开发者大会 · 12 号队伍 · 云汉龙队 出品**  
> **GitHub 公开仓库**：`https://github.com/AzureDescent/HotpotOS`  
> **AI Native 开发全记录**：[docs/ai-native-dev-log.md](docs/ai-native-dev-log.md)
>
> 基于 **地瓜机器人 RDK S100（PREEMPT_RT 实时内核）+ PiPER-X 六轴机械臂 + Orbbec Gemini 305** 打造的桌面级多任务具身智能火锅机器人系统。

![HotpotOS 联合调试全栈实物一览](docs/images/joint-debugging-overview.jpg)

---

## 一、为谁解决什么问题？（场景定位与痛点）

**目标用户与落地场景**：面向**一人食 / 盲盒智能火锅店后厨或桌边餐台**，提供一套可实际落地的桌面级具身智能涮煮自动化系统，同时服务于黑客松现场的交互式触屏体验。

真实桌面涮煮远不止“单次固定坐标抓取”，主要存在三类工程痛点：
1. **多食材异步并行计时**：肥牛卷（20 s）、鱼丸（30 s+）等不同菜品涮煮时长差异大，必须支持**动作串行防撞、计时各自独立、到点自动捞出**，不能因某道菜占用机械臂而阻塞下一轮加菜；
2. **真锅空间碰撞与精度约束**：锅沿有高度差、漏网手柄窄小、手眼标定与坐标系变换稍有偏差就会夹偏或剐蹭锅沿，且取出过程需要防洒停顿与绕障撤离；
3. **操作与调试摩擦力高**：传统 ROS 2 命令行繁琐，食客与开发者都需要**低摩擦的触屏交互、一眼可见的 3D 状态孪生，以及离线/断网不宕机的安全兜底**。

**HotpotOS（涮搭子）** 在单块 **RDK S100** 主控上跑通 **「AI 视觉识菜定名 → AprilTag 6D 定位 → 串行取放与双锅槽分配 → 单菜独立倒计时与自动取出 → 沥汤多路点出菜 → 3D 数字孪生驾驶舱 → AI 桌边陪聊」** 完整闭环。

---

## 二、方案怎样工作？（系统架构与 RDK S100 核心职责）

### 2.1 总体架构与端到端闭环

![HotpotOS 节点与数据流架构](docs/system-architecture.svg)

```mermaid
flowchart LR
  V["VLM 拍照识菜<br/>(DeepSeek / GLM-4V)"] -.-> A
  A["触屏选菜 / 一键下锅"] --> B["观察锅标 & 食材 Tag<br/>(时间戳校核)"]
  B --> C["抓取漏篮并按优先级<br/>放入空闲锅槽"]
  C --> D["机械臂回位<br/>启动单菜独立倒计时"]
  D --> E["AI 搭子陪聊 &<br/>到点声光/自动触发"]
  E --> F["自动或手动取出<br/>双视角重识别锅内篮"]
  F --> G["抬离锅口 &<br/>drip_pause 沥汤停顿"]
  G --> H["多路点绕障出菜<br/>释放锅位回到待机"]
```

### 2.2 RDK S100 单板承担的核心功能

所有核心服务均在同一块 **RDK S100 V1P1**（6 核 Cortex-A78AE · 9.3 GiB 内存 · Linux 6.1 PREEMPT_RT · ROS 2 Humble）上运行，无需外接工控机或 PC：

- **视觉感知层**：驱动 **Orbbec Gemini 305**（`camera_container`，手动曝光 `60` / 增益 `24`），运行 `hotpotter_detector` 持续检测 `tag25h9`（`23.4 mm`）输出带时间戳的 6D 位姿；可选调用多模态视觉模型（[`food_vision.py`](hotpotos/food_vision.py)，优先 `deepseek-flash`，兼容 `glm-4v-flash`）完成菜品自动识别、暗光提亮与时长推荐。
- **决策与调度层**：
  - [`GlobalPlanner`](hotpotos/global_planner.py)：严格校核帧时间戳（杜绝运动未停稳的陈旧帧误抓），执行 `DETECT → MOVE_TO_FOOD → GRAB → MOVE_TO_POT → RELEASE → RETURN` 与取出流程，内置 `retrieve_view_1 / retrieve_view_2` 双视角兜底、可配置 `drip_pause_sec` 沥汤停顿（默认 `2.0 s`）及多路点绕障出菜。
  - [`PotSlotScheduler`](hotpotos/real_task_manager.py)：按 `right` / `left` 优先级与 `config/pot_slots_state.json` 分配空锅槽、阻止同种食材重复占位，并将 `tag_offset_m` 在目标 Tag 局部坐标系右乘以保证垂直抬升。
  - [`TaskManager`](hotpotos/task_manager.py)：基于 SQLite 与文件锁提供任务去重与中断恢复保护。
- **执行与调试后端（`:8770`）**：[`hotpotos_backend/server.py`](hotpotos_backend/server.py) 直连 `piper_sdk`（`1 Mbps` CAN）与相机推流，提供静态点位示教保存、渐进微倾避限（`auto_tilt`）及不触发伺服锁死的软停机制；新增**非 CAN 模式即时安全中止**（防止切入示教后被循环指令抢回控制权）与**大扭角检索视角（`|J1| > 100°`）自动先回 Home 解缠防翻腕**；同时保留 ROS 2 Action/Service 全套接口。
- **触屏驾驶舱与双端 3D 数字孪生（`:8000`）**：[`console.py`](hotpotos/console.py) 与前端 [`hotpotos/web/`](hotpotos/web/) 提供大按钮一体化点菜/计时看板（「🍲 一键下锅」、到点自动取出）、1-to-1 菜品-Tag 动态配置、HTTP-safe UUID 局域网兼容、以及双引擎 3D 孪生（[`arm_twin.js`](hotpotos/web/arm_twin.js) 在桌面浏览器渲染 11 部件 WebGL2 URDF 模型，在 ARM Linux 触屏端自动切换为带脏标记缓存的超轻量 3D 投影，保持操作流畅）。
- **离线保底 + AI 陪聊（Bonus）**：所有在线大模型（VLM 识菜、`DeepSeek` 普通/话痨双模式桌边陪聊 [`chat.py`](hotpotos/chat.py)）均为体验增强模块；**无外网或无 API Key 时，核心机械臂取放、倒计时、本地规则陪聊均可在 RDK S100 完全离线运行**。

---

## 三、现场完成了什么？（赛前基础 vs 现场新增 & 成员贡献）

### 3.1 赛前已有基础与现场 48H 新增

本项目**未复用任何赛前项目模板、开源业务代码或官方 Demo**，开发过程仅参考地瓜机器人、松灵 PiPER-X 与奥比中光官方设备数据手册/说明书。全仓库共 **58 个 Git Commit**，边界如下：

| 阶段 | 范围说明 | 具体内容 |
| --- | --- | --- |
| **赛前准备** | 想法构思、设备借用申请、空仓骨架与物理基础物料 | 1. 赛前硬件申请：向赛事方与硬件赞助方申请借用 **RDK X5 + Orbbec Gemini 305 + 松灵 PiPER-X 6 轴机械臂**；<br>2. 仓库初始化与 2 个离线原型提交（`b65c574`、`7a3b905`、`bb4ae3f`）：工作空间检查脚本 `sim/check_workspace.py`、单篮模拟调度 `scheduler.py` 与模拟界面雏形；<br>3. 物理物料：家用电热火锅、提前 3 天 3D 打印的 3 个漏网结构件、实验室带来的 HDMI 触控屏、网购 AprilTag 贴纸及螺丝刀/线材等工具。 |
| **黑客松现场 48H 新增** | **全部核心软件系统（55 commits）、结构支架与实机联调** | 1. **主控升级**：现场调试发现 RDK X5（8 GB 内存、USB 口与算力受限）无法流畅承载全栈与 Web 调试台，现场迁移至 **RDK S100 V1P1**；<br>2. **全栈软件从零搭建**：合入 `fatumfaith` 现场并行开发的 `HotPotter` 底层 ROS 2 栈（`001b4a7`），从零开发 `GlobalPlanner`、SQLite `TaskManager`、`hotpotos_backend` 直连执行后端、`PotSlotScheduler`、触屏控制台与 3D 数字孪生、GLM-4V / DeepSeek 多模态识菜与陪聊、`./start_all.sh` 一键启停、USB2CAN 守护服务与非 CAN 退出安全中止（`1fb3ac2`）；<br>3. **手眼标定与结构件**：现场设计并 3D 打印相机垂直固定支架等结构件，现场粘贴 `23.4 mm` AprilTag，从零构建 `calibration/` 屏幕 3×2 AprilTag 多视角手眼标定与 BA 求解工具链。 |
| **第三方开源组件** | 设备驱动与标准工具包（非业务模板） | `piper_sdk`（松灵机械臂 SDK）、`orbbec_camera`（奥比中光 ROS 2 驱动）、`MoveIt 2`、`easy_handeye2`、`agx_arm_description`（URDF/STL 模型）、`piper_x_gripper_moveit_config`、OpenCV AprilTag 检测。 |

### 3.2 团队成员与贡献分工

| 成员（GitHub ID） | 角色 | 核心分工与主要贡献 |
| --- | --- | --- |
| [`AzureDescent`](https://github.com/AzureDescent) | 队长 | 比赛节点统筹规划与进度管理、任务分发、主控制台前端 UI/UX 与 3D 数字孪生搭建、屏幕手眼标定流程重构、物料采购与联合调试 |
| [`fatumfaith`](https://github.com/fatumfaith) | 队员 | 底层 `HotPotter` 仓库、PiPER-X 机械臂控制与夹取/移动/放置闭环、AprilTag 识别定位、后端调试界面、多模态识菜与实机节拍/触屏性能优化 |
| `Nebulachenkejia` | 队员 | 相机固定支架等结构件 CAD 设计与 3D 打印机调试、MoveIt 运动规划调试、现场联合调试 |

> **AI Native 开发历程**：团队通过 **Codex + ChatGPT** 与 **Antigravity + Gemini** 双平台并行开发，借助 [`AGENTS.md`](AGENTS.md) 与 [`docs/handover.md`](docs/handover.md) 实现上下文共享与接班协同——在 **48 小时赛程内（前 24H 连熬跑通基础功能、25–36H 推进优化与 Bonus 功能、最后 12H 调整、压测与准备）**完成原本预计需要 3 周的全流程开发（约 80% 代码由 AI 生成，20% 由人工关键修正与实机排障）。完整证据链详见 [**AI Native 开发记录**](docs/ai-native-dev-log.md)。

---

## 四、实测效果、已知局限与演进方向

### 4.1 实机 Demo 与测试结果

| 侧面视角 1（手眼垂直支架 + 漏网 Tag 夹取） | 侧面视角 2（多角度对位与工位调试） |
| :---: | :---: |
| ![侧面调试图1](docs/images/apriltag-pick-side-1.jpg) | ![侧面调试图2](docs/images/apriltag-pick-side-2.jpg) |

| `:8000` 触屏控制台实机运行（点菜计时 + 3D 孪生 + 陪聊） | `:8770` 视觉与机械臂调试后台实机运行 |
| :---: | :---: |
| ![主控制台实机运行](docs/images/08-console-3d-twin-real-mode.png) | ![调试后台实机运行](docs/images/06-backend-realtime-tag-pose.png) |

- **实机验证场景**：冷锅常温水 + 占位食材（1 号漏网为火腿肠，2 号漏网为橘子），统一采用 `23.4 mm` `tag25h9` 标签，电热火锅深约 `8–9 cm`，工位距离机械臂基座约 `20–30 cm`。
- **实机运行性能**：
  - **单道菜节拍耗时**：点击下锅至入锅约 **`20 s`**，取出出菜约 **`10 s`**；
  - **连续运行稳定性**：累计连续测试约 **`50–60` 次**，后期全流程取放成功率达到 **`90%` 以上**（偶发失败主要发生在入锅姿态未放正导致二次不易夹取）；
  - **手眼标定精度**：基于 `calibration/` 16 组多姿态采样解算（[`calib/config/handeye.yaml`](calib/config/handeye.yaml)），LOOCV 交叉验证误差 **`3.19 mm / 0.53°`**，车端实机大幅度换视角 `8 cm` 实测三轴误差均 **`< 1 mm`**；
  - **ARM 触屏流畅度**：在 S100 HDMI 触屏端自动关闭软件 WebGL、启用脏标记轻量 3D 投影后，界面响应与帧率恢复流畅水平。
- **自动化单元测试（`37` 项）**：
  ```bash
  python3 -m unittest discover -s tests -v
  ```
  覆盖状态机时序与陈旧帧拦截、双视角回退与 `drip_pause` 沥汤停顿、锅槽保持/强制删除/重置、多模态识菜 JSON 清洗、双模式陪聊与 3D 遥测桥接（注：`tests/test_task_manager.py` 中 2 项使用 Linux `fcntl` 文件锁，在 RDK S100 / Linux 上全量适用，Windows 开发机上该 2 项会因缺少 `fcntl` 跳过/报错）。

### 4.2 已知局限与边界条件（诚实说明）

1. **锅体旋转相位受限**：锅上目前仅贴 1 枚 AprilTag 且锅具存在两个把手，需固定将贴有 Tag 的把手朝向靠近机械臂一侧；
2. **定位依赖 AprilTag**：当前尚未接入无 Tag 的实时泛化菜品位姿估计，抓取与锅槽定位必须依赖标准化漏网与贴纸；
3. **机械臂工作空间与构型约束**：受 PiPER-X 构型、逆解分支及 MoveIt 规划限制，桌面有效覆盖范围较理论工作空间更紧凑；
4. **夹爪与漏网构型限制**：当前漏网采用扁平柄+贴纸，只能垂直从上往下夹取，对 `J4` 关节限位较为敏感（缺少可多角度抓握的圆柱形抓手）；
5. **暂未上真沸水热锅**：出于防水与现场安全考虑，目前仅使用冷开水/常温水测试，尚未验证高温蒸汽长期抗雾与防水；
6. **锅内点位泛化能力待提升**：锅槽放置与捞取依赖标定出的 `offset` 参数适配特定锅具，通用性有待进一步抽象。

### 4.3 后续演进方向

- **端侧离线多模态定位**：利用 RDK S100 BPU 部署端侧轻量视觉/VLM 模型，摆脱对 AprilTag 贴纸的强依赖；
- **通用夹持结构升级**：设计圆柱形防滑漏网把手与兼容多向夹取的末端工装，释放 `J4` 关节约束；
- **热锅防水与蒸汽鲁棒性**：增加相机防雾罩、热锅边缘碰撞模型与智能温控联动，向真实餐饮后厨/一人食桌面场景落地。

---

## 五、完整复现说明

### 5.1 硬件清单与物理参数

| 角色 | 设备与型号规格 | 安装与尺寸要求 |
| --- | --- | --- |
| **主控平台** | **地瓜机器人 RDK S100 V1P1**（6× Cortex-A78AE，9.3 GiB，Linux 6.1 PREEMPT_RT） | 使用官方配套电源供电；预装 Ubuntu 22.04 + ROS 2 Humble |
| **机械臂** | **松灵 PiPER-X 六轴机械臂** + 两指平行夹爪 | 官方配套 24 V 电源线；随箱 USB-CAN（`1d50:606f`）以 `1 Mbps` 接入板卡 |
| **视觉传感器** | **Orbbec Gemini 305** 双目 3D 相机 | 通过垂直 3D 打印支架安装于法兰端（相机朝向与 J6 Z 轴一致），**必须插入 RDK S100 `Bus 04` USB3 口**（`Bus 02` 存在供电不足掉线问题） |
| **操作终端** | HDMI 触控屏（直连 S100）或同局域网浏览器 | 局域网/本机访问 `:8000`；桌面锅具与菜篮摆放距基座 **`20–30 cm`** |
| **炊具与标签** | 家用电热火锅（深 `8–9 cm`）+ 3D 打印底座漏网 + `tag25h9` 贴纸 | 锅沿与漏网 Tag 黑框边长均为 **`23.4 mm`** |

### 5.2 软件版本与依赖安装

- **系统与 ROS 2 环境**：Ubuntu 22.04、ROS 2 Humble、MoveIt 2、`ros-humble-orbbec-camera`（实机验证版本 `2.10.7`）、`piper_sdk`（`0.6.2`）、`python-can`（`4.6.1`）、OpenCV（`4.11`）。
- **克隆仓库与安装 Python 依赖**：
  ```bash
  git clone https://github.com/AzureDescent/HotpotOS.git
  cd HotpotOS
  pip3 install -r requirements.txt
  ```
- **编译 ROS 2 工作区**（若使用 `./start_all.sh`，首次运行也会自动执行编译）：
  ```bash
  source /opt/ros/humble/setup.bash
  cd ros2_ws && colcon build --symlink-install
  cd ..
  ```

### 5.3 硬件连接、标定与点位配置（从零上板必做）

1. **机械臂零位标定与 CAN 启动**：
   - 使用松灵官方工具或先确认 PiPER-X 零位准确；插上 USB-CAN 并确保 `can0` / `can1` 处于 `1 Mbps UP` 状态（可部署开机守护服务，见 5.5 节）。
2. **屏幕手眼标定（`calibration/`）**：
   - 本机运行屏幕靶标，板端启动采集端，采集 15–25 组多俯仰/横滚/远近样本并部署至 [`calib/config/handeye.yaml`](calib/config/handeye.yaml)：
   ```bash
   # 1) 在连接显示器的电脑全屏显示 3x2 tag36h11 标定板
   python3 calibration/display_target.py
   # 2) 在板端启动采集节点（默认端口 :8780，详见 calibration/README.md）
   bash calibration/start_board_calib.sh
   ```
3. **点位示教与参数更新**：
   - 启动服务后访问 `http://<板卡IP>:8770` 视觉与机械臂调试页，结合物理摆放示教并更新 [`config/planner_real.yaml`](config/planner_real.yaml)（`pot_view_joints_rad`、`food_view_joints_rad`、`retrieve_view_1/2_joints_rad`、`serve_waypoints_joints_rad`、`tag_to_release` 等）以及 [`config/pot_targets.json`](config/pot_targets.json) 中的左右锅位偏置。
4. **可选大模型环境变量配置（`.env`）**：
   ```bash
   cp .env.example .env
   # 按需填入 DEEPSEEK_API_KEY / GLM_API_KEY / HOTPOTOS_CHAT_*；不配置亦可完整离线运行核心任务
   ```

### 5.4 一键运行与无硬件 Mock 模式

**1. RDK S100 实机一键全栈启动**：
```bash
# 一键拉起 USB-CAN + Gemini 305 + AprilTag 检测 + 机械臂后端(:8770) + Task Manager + 点菜前端(:8000)
./start_all.sh

# 安全停止上层与控制（不发急停，保留相机与检测节点以便快速重启）
./stop_all.sh

# 停止全部进程（含相机与检测节点）
./stop_all.sh --all
```
启动后访问：
- **点菜触屏驾驶舱（控制台 + 3D 孪生）**：`http://<板卡IP>:8000`
- **视觉画面与点位调试后台**：`http://<板卡IP>:8770`

**2. 无硬件本机模拟模式（仅需 Python ≥ 3.10 标准库）**：
```bash
python3 -m hotpotos.console --mode mock --host 127.0.0.1 --port 8000
```
打开 `http://127.0.0.1:8000` 即可离线体验点菜下锅、3D 孪生推演、到点自动取出提醒与陪聊功能。

### 5.5 展台防休眠与 USB2CAN 守护部署（可选，一次性）

```bash
# 1) 禁止系统休眠、自动息屏、锁屏与 WiFi 节能
sudo bash tools/disable_sleep.sh sunrise

# 2) 安装开机 CAN UP + USB 热插拔自动识别 USB2CAN 守护进程
sudo install -m 0755 tools/can_up.sh /usr/local/bin/can_up.sh
sudo install -m 0755 tools/can_watch.sh /usr/local/bin/can_watch.sh
sudo install -m 0644 tools/hotpotos-can.service /etc/systemd/system/hotpotos-can.service
sudo install -m 0644 tools/hotpotos-can@.service /etc/systemd/system/hotpotos-can@.service
sudo install -m 0644 tools/99-piper-can.rules /etc/udev/rules.d/99-piper-can.rules
sudo systemctl daemon-reload && sudo systemctl enable --now hotpotos-can.service
sudo udevadm control --reload-rules
```

---

## 六、仓库结构与文档索引

| 路径 | 说明 |
| --- | --- |
| [start_all.sh](start_all.sh) / [stop_all.sh](stop_all.sh) | 实机全栈一键启停脚本 |
| [requirements.txt](requirements.txt) / [.env.example](.env.example) | Python 依赖清单与可选大模型环境变量模板 |
| [hotpotos/](hotpotos/) | 上层核心：Web 控制台（[console.py](hotpotos/console.py)）、状态机（[global_planner.py](hotpotos/global_planner.py)）、调度管理器（[task_manager.py](hotpotos/task_manager.py) / [real_task_manager.py](hotpotos/real_task_manager.py)）、URDF 遥测（[telemetry.py](hotpotos/telemetry.py)）、VLM 识菜（[food_vision.py](hotpotos/food_vision.py)）、陪聊（[chat.py](hotpotos/chat.py)）与前端（[hotpotos/web/](hotpotos/web/)） |
| [hotpotos_backend/](hotpotos_backend/) | 直连 `piper_sdk` 动作执行、相机推流与点位示教后端（`:8770`） |
| [ros2_ws/src/](ros2_ws/src/) | ROS 2 工作区（AprilTag 检测、PiPER-X URDF/MoveIt 配置、自定义消息） |
| [calibration/](calibration/) / [calib/](calib/) | 屏幕 AprilTag 多视图手眼标定工具链与标定结果（[`handeye.yaml`](calib/config/handeye.yaml)） |
| [config/](config/) | 运行配置：[`menu_real.json`](config/menu_real.json)、[`planner_real.yaml`](config/planner_real.yaml)、[`pot_targets.json`](config/pot_targets.json) 等 |
| [tools/](tools/) | USB2CAN 脚本、systemd/udev 守护配置、防休眠脚本等 |
| [tests/](tests/) | 自动化单元测试套件（37 项测试用例） |
| [docs/](docs/) | [AI Native 开发记录](docs/ai-native-dev-log.md) · [文档总索引](docs/README.md) · [系统架构](docs/architecture/system.md) · [现场交接](docs/handover.md) · [接手手册](docs/接手手册.md) · [锅沿验证](docs/锅沿验证.md) |
