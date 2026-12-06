# HotpotOS（涮搭子）

> **DDC2026 地瓜机器人开发者大会 · 12号队伍 · 云汉龙队 出品**
>
> 基于 **地瓜机器人 RDK S100（PREEMPT_RT 实时内核）+ PiPER-X 六轴机械臂 + Orbbec Gemini 305** 打造的桌面级多任务具身智能火锅机器人系统。

![HotpotOS 系统架构](docs/system-architecture.svg)

---

## 为什么做 HotpotOS？

传统桌面机械臂演示往往停留在“单次固定坐标抓取”，而真实吃火锅是一个典型的**异步多任务场景**：
- 不同食材煮制时间完全不同（肥牛 20 秒、鱼丸 30 秒以上），**多道菜需要边下边煮、各自独立计时、不能互相阻塞**；
- 沸腾锅内水面翻滚、位置变化，下锅与出锅路径容易与锅沿、桌边发生碰撞或触及关节限位；
- 等锅间隙桌边操作必须**一眼看懂机械臂在干嘛、失败可安全恢复、且有桌边陪伴交互**。

**HotpotOS（涮搭子）** 在一块 **RDK S100** 主控上端到端跑通 **“AI 视觉识菜定名 → AprilTag 空间定位 → 串行取放 → 锅槽分配与并行倒计时 → 锅内重识别与沥汤出菜 → 3D 数字孪生可视化 → AI 桌边陪聊”** 完整闭环，无须外接工控机或 PC。

---

## 核心技术亮点

### 1. RDK S100 实时算力底座，单板全栈协同
- 运行于 **D-Robotics RDK S100（V1P1 · 6 核 ARM Cortex-A78AE · 9.3 GiB 内存 · Linux 6.1 PREEMPT_RT 实时内核）**，同一主控内并发承载 Gemini 305 RGB-D 采集、ROS 2 Humble AprilTag 实时检测、1 Mbps CAN 机械臂伺服控制、任务状态机与双端 Web 服务。
- 控制层直接面向 [PiPER SDK](hotpotos_backend/server.py) 与 [GlobalPlanner](hotpotos/global_planner.py)，退场和重启全程保持电机受控，不发送会触发伺服锁死的急停指令。

### 2. “动作串行、计时并行”的火锅双锅槽调度引擎
- **资源互斥 + 独立计时**：机械臂执行按队列严格串行防碰撞；每道食材一经确认进锅并安全回位，立刻脱离机械臂锁，启动各自独立的倒计时与超时秒表（[console.py](hotpotos/console.py)），支持**边煮边加下一轮菜**。
- **双锅位冲突保护**：[PotSlotScheduler](hotpotos/real_task_manager.py) 按 `right` / `left` 优先级与锅位占用文件（`config/pot_slots_state.json`）自动分配空槽并阻止同种食材重复占位；支持中途一键指定`取出`已下锅食材。

### 3. 面向真实烹饪场景的运动规划与视觉兜底
- **严格时序与零陈旧帧抓取**：每次检测强制校验相机帧时间戳（[global_planner.py](hotpotos/global_planner.py)），杜绝机械臂未停稳时的历史检测误触。
- **双视角防遮挡观测 + 自适应微倾避限**：捞取环节内置 `retrieve_view_1` / `retrieve_view_2` 双视角重识别适应沸水漂移；执行末端接近关节限位时，底层控制器自动尝试渐进微倾姿态角（`auto_tilt`）平滑绕过关节超限（[hotpotos_backend/server.py](hotpotos_backend/server.py)）。
- **真锅防洒控制**：抬离锅口后支持可配置的 **`drip_pause_sec` 锅口沥汤停顿**（默认 `2.0 s`）与 `serve_waypoints_joints_rad` 多路点绕障撤离，兼顾桌面安全与出菜效率。

### 4. 无第三方依赖自研 WebGL2 3D 数字孪生触屏驾驶舱
- 专为全屏触控展台打造的单屏双栏界面（`:8000`），通过 `/api/telemetry` 与板端 STL 网格直传，在浏览器原生 **WebGL2** 中亚像素级同步渲染 **PiPER-X 与两指夹爪 11 个真实 URDF 模型部件**、目标虚影、TCP 运动尾迹。
- 同屏实时叠加 **眼在手相机 FOV 扫描视锥**、**AprilTag 3D 识别点与毫米坐标**、**火锅双区全息环** 及 **六轴关节极限预警条**（[arm_twin.js](hotpotos/web/arm_twin.js)），支持触屏单指拖转、双指缩放与一键全屏放大。

### 5. GLM-4V 识菜 + DeepSeek 陪聊双 AI 协作 & 展台高可靠运维
- **GLM-4V 视觉大模型自动识菜闭环**：前端一键触发识菜后，系统自动驱动机械臂切至 `food_view` 观测位抓拍桌面菜篮画面并关联 AprilTag 检测结果，由多模态大模型（`glm-4v-flash`，[food_vision.py](hotpotos/food_vision.py)）识别不同食材颜色/外观、自动匹配对应 `Tag ID`、名称与推荐涮煮秒数，经预览弹窗确认后实时刷新菜单与调度器。
- **DeepSeek 双模式桌边陪聊**：支持「普通模式 / 话痨模式」及快捷提问（[chat.py](hotpotos/chat.py)），实时读取状态快照播报进度、食材涮法与异常排查指引；无密钥时自动降级本地规则引擎，断网不宕机。
- **现场防翻车工程护栏**：内置 SQLite 任务恢复锁（[task_manager.py](hotpotos/task_manager.py)）、前端`初始化清空`/`强制删除`/强刷按钮、USB2CAN 开机自检+热插拔检测守护服务（`hotpotos-can.service`），以及展台防休眠防息屏一键脚本（[disable_sleep.sh](tools/disable_sleep.sh)）。

---

## 端到端烹饪闭环流程

```mermaid
flowchart LR
  V["GLM-4V 拍照识菜<br/>(自动绑定 Tag 与秒数)"] -.-> A
  A["触屏选菜与编排"] --> B["观察锅标 & 食材 Tag<br/>(时间戳校核)"]
  B --> C["抓取食材并按优先级<br/>放入空闲锅槽"]
  C --> D["机械臂回位<br/>启动单菜独立倒计时"]
  D --> E["AI 搭子陪聊 &<br/>到点声光超时提醒"]
  E --> F["点击取出<br/>双视角重识别锅内篮"]
  F --> G["抬离锅口 &<br/>drip_pause 沥汤停顿"]
  G --> H["多路点绕障出菜<br/>释放锅位回到待机"]
```

---

## 硬件平台清单

| 角色 | 硬件 / 环境规格 | 职责 |
| --- | --- | --- |
| 主控平台 | **地瓜机器人 RDK S100 V1P1**（6× Cortex-A78AE, 9.3 GiB, Linux 6.1 PREEMPT_RT, Ubuntu 22.04 + ROS 2 Humble） | 全栈视觉检测、任务调度、1 Mbps CAN 伺服控制与 Web 驾驶舱服务 |
| 机械臂 | **PiPER-X 六轴机械臂** + 两指平行夹爪（`candleLight / gs_usb` USB2CAN） | 精准取放食材漏篮、锅内重捞与多路点出菜 |
| 视觉传感器 | **Orbbec Gemini 305** 双目 3D 相机（眼在手安装于 `flange_link`） | 实时采集彩色画面进行手眼标定与 AprilTag 6D 位姿检测 |

硬件资料与 SDK 说明见 [硬件资料](docs/hardware/)。

---

## 快速开始

### 1. RDK S100 实机一键全栈启动

本仓库已整合 ROS 2 检测包（[ros2_ws/src](ros2_ws/src/)）、手眼标定（[calib/config](calib/config/)）、底层控制/视觉后端（[hotpotos_backend](hotpotos_backend/)）及上层调度与前端控制台（[hotpotos](hotpotos/)）。在板卡仓库根目录执行：

```bash
# 一键拉起 USB-CAN + 相机 + AprilTag 检测 + 机械臂后端(:8770) + Task Manager + 点菜前端(:8000)
./start_all.sh

# 安全停止前端 / Task Manager / 机械臂后端（不发急停，保留相机和检测以便快速重启）
./stop_all.sh

# 停止全部进程（含相机与检测节点）
./stop_all.sh --all
```

启动后访问：
- **点菜操作与 3D 数字孪生驾驶舱**：`http://<板卡IP>:8000`
- **视觉视频流与底层调试后台**：`http://<板卡IP>:8770`

> 如需启用视觉识菜与 AI 陪聊，可在 `~/.env` 或项目 `.env` 配置 `GLM_API_KEY` 与 `DEEPSEEK_API_KEY`；未配置时陪聊自动无缝切换为本地规则模式。

### 2. 无硬件本机模拟模式

无需机械臂或 ROS 2，在开发机即可启动完整 UI、计划调度、动态 3D 孪生推演与 AI 对话：

```bash
python3 -m hotpotos.console --mode mock --host 127.0.0.1 --port 8000
```

打开 `http://127.0.0.1:8000` 即可演示点菜下单、3D 动作推演与到点提醒。

### 3. 展台小电脑常亮与 USB2CAN 守护部署（一次性）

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

## 仓库目录导航

| 路径 | 说明 |
| --- | --- |
| [start_all.sh](start_all.sh) / [stop_all.sh](stop_all.sh) | 实机全栈一键启停脚本 |
| [hotpotos/](hotpotos/) | 核心上层逻辑：Web 控制台（[console.py](hotpotos/console.py)）、状态机（[global_planner.py](hotpotos/global_planner.py)）、调度管理器（[task_manager.py](hotpotos/task_manager.py) / [real_task_manager.py](hotpotos/real_task_manager.py)）、URDF 遥测桥接（[telemetry.py](hotpotos/telemetry.py)）、GLM 识菜（[food_vision.py](hotpotos/food_vision.py)）、陪聊（[chat.py](hotpotos/chat.py)）与前端页面（[hotpotos/web/](hotpotos/web/)） |
| [hotpotos_backend/](hotpotos_backend/) | 直连 PiPER SDK 动作执行服务、相机推流与静态点位调试接口（`:8770`） |
| [ros2_ws/src/](ros2_ws/src/) | ROS 2 工作区（AprilTag 检测、PiPER-X URDF/MoveIt 配置与自定义消息） |
| [config/](config/) | 运行配置：`menu_real.json`（默认两菜配置）、`planner_real.yaml`（观测位/路点/沥汤停顿）、`pot_targets.json`（双锅位偏置）等 |
| [tools/](tools/) | USB2CAN 脚本与 systemd/udev 守护配置、防休眠脚本等 |
| [calibration/](calibration/) / [calib/](calib/) | 相机-机械臂手眼标定脚本与结果文件 |
| [tests/](tests/) | 自动化单元测试套件（33 项核心测试用例） |
| [docs/](docs/) | 架构文档、接手/调试手册与实验记录 |

---

## 验证状态与后续拓展

```bash
python3 -m unittest discover -s tests -v
```

- **已验证能力**：本地 33 项单元测试全部通过（覆盖状态机安全边界与沥汤停顿、GLM 识菜过滤与映射、锅槽占用保持/强删/初始化复位、两菜菜单配置同步、3D 遥测桥接与双模式对话）；RDK S100 实机已打通冷锅全流程取放/计时/多路点出菜、Web 3D 数字孪生实时联动、以及 USB2CAN 热插拔守护与防休眠配置。
- **赛前实机复核项**：正式沸水热锅场景下确认水汽防雾条件下的 Tag 检测曝光参数及 `drip_pause_sec` 沥汤时长。
- **后续演进方向**：端侧 NPU 离线多模态食材识别、蒸汽抗雾与汤温传感联动自动控火。

---

## 文档索引

- [文档总索引](docs/README.md) · [系统架构说明](docs/architecture/system.md)
- [现场接手手册](docs/接手手册.md) · [ROS 2 调试页面](docs/调试页面.md) · [锅沿验证记录](docs/锅沿验证.md)
- 开发与实验记录：[单篮调度与模拟控制台](docs/development/basket-demo.md) · [仿真环境配置](docs/development/arm-simulation.md) · [基础环境测试](docs/experiments/basic-env-check.md)
