# HotpotOS（涮搭子）

> **DDC2026 地瓜机器人开发者大会 · 12号队伍 · 云汉龙队 出品**

**HotpotOS（涮搭子）** 是为 2026 年 12 月 5–7 日地瓜机器人黑客松打造的智能火锅机器人系统。围绕桌面火锅“边下边煮、各计时不串味、到点稳出锅、桌边有人聊”的真实需求，项目将 **AprilTag 眼在手 3D 视觉定位**、**PiPER-X 六轴机械臂控制**、**多食材并行计时调度**、**WebGL2 URDF 3D 数字孪生控制台** 与 **DeepSeek 火锅搭子对话** 整合为一套开箱即用的桌面级智能烹饪系统。

![HotpotOS 系统架构](docs/system-architecture.svg)

---

## 硬件平台

| 设备 | 型号 / 规格 | 职责 |
| --- | --- | --- |
| 主控计算 | 地瓜机器人 **RDK X5（8 GB）** · Ubuntu 22.04 + ROS 2 Humble | 全栈调度、视觉检测、Web 控制台与 CAN 通信 |
| 执行机械臂 | **PiPER-X** 六轴机械臂 + 两指平行夹爪（USB2CAN `gs_usb`, `1 Mbps`） | 食材抓取、双锅位下锅、沥汤抬离与多路点出菜 |
| 3D 视觉 | **Orbbec Gemini 305** 双目 3D 相机（眼在手安装） | 彩色帧采集与锅具/食材 AprilTag 空间定位 |

硬件资料与 SDK 索引见 [硬件资料](docs/hardware/)。

---

## 核心功能与亮点

- **多食材并行计时与锅槽调度**：支持点选多道食材编排下锅顺序，机械臂串行取放并按锅位优先级（`right` / `left`）分配槽位；单道菜入锅回位后独立倒计时，支持到点提示音、超时秒表、一键取出，以及按菜单配置与 `Tag ID` 一一对应热更新（默认提供适合现场两Tag演示的两菜配置）。
- **真煮安全与容错控制**：[GlobalPlanner](hotpotos/global_planner.py) 严格执行观测时间戳校核、越障抬高与状态边界停止；捞取出锅时支持可配置的 **`drip_pause_sec` 锅口沥汤停顿**（默认 `2.0 s`）和多路点安全绕障撤离（`serve_waypoints_joints_rad`），防止汤汁滴洒与机械限位碰撞。
- **PiPER-X 3D 数字孪生触屏驾驶舱**：Web 控制台（`:8000`）针对全屏触摸屏优化为单屏双栏布局，集成基于 WebGL2 的 **PiPER-X + 夹爪真实 URDF `.stl` 3D 渲染**、眼在手相机视锥扫描、AprilTag 实时识别坐标信标、火锅双区全息环与六轴限位仪表盘；并提供强制刷新、初始化清空、`清空已结束` 与`强制删除`等现场兜底控件。
- **DeepSeek AI 火锅搭子**：支持「普通模式 / 话痨模式」文字陪聊，自动结合当前下锅队列、运行阶段、到点与异常快照进行播报、蘸料推荐与烹饪科普（[chat.py](hotpotos/chat.py)）。
- **展台级开机守护与防休眠**：内置 USB2CAN 开机初始化与热插拔检测守护进程（`hotpotos-can.service`），以及一键禁用系统休眠/息屏/锁屏脚本（[disable_sleep.sh](tools/disable_sleep.sh)）。

---

## 快速开始

### 1. RDK X5 实机一键全栈启动

本仓库已合并 ROS 2 视觉检测工作区（[ros2_ws/src](ros2_ws/src/)）、手眼标定参数（[calib/config](calib/config/)）、底层控制调试后端（[hotpotos_backend](hotpotos_backend/)）以及 HotpotOS 调度与控制台（[hotpotos](hotpotos/)）。在板卡仓库根目录执行：

```bash
# 1) 一键拉起 USB-CAN + 相机 + AprilTag 检测 + 机械臂后端(:8770) + Task Manager + 点菜前端(:8000)
./start_all.sh

# 2) 安全停止前端 / Task Manager / 机械臂后端（不发急停，保留相机和检测以便快速重启）
./stop_all.sh

# 3) 停止全部进程（含相机与检测节点）
./stop_all.sh --all
```

启动后在局域网任意设备或板端全屏浏览器访问：
- **点菜与 3D 数字孪生驾驶舱**：`http://<板卡IP>:8000`
- **视觉视频流与机械臂底层调试台**：`http://<板卡IP>:8770`

> 若使用 DeepSeek 对话模式，可在板端 `~/.env` 或项目 `.env` 中配置 `DEEPSEEK_API_KEY`。未配置密钥时系统会自动降级为本地规则演示陪聊，不影响主控和机械臂任务。

### 2. 无硬件本机模拟模式

在开发机上无需 ROS 2 与机械臂即可启动完整前端、计划队列、模拟 3D 机械臂推演及陪聊控制台：

```bash
python3 -m hotpotos.console --mode mock --host 127.0.0.1 --port 8000
```

浏览器打开 `http://127.0.0.1:8000` 即可体验点菜下单、动态 3D 孪生动画、到点提醒与 AI 对话。

### 3. 展台小电脑常亮与 USB2CAN 守护配置（一次性部署）

```bash
# 禁止 Ubuntu/GNOME/X11 自动休眠、息屏、锁屏与 WiFi 节能
sudo bash tools/disable_sleep.sh sunrise

# 安装 USB2CAN 开机自检 + USB 热插拔自动识别 UP 守护服务
sudo install -m 0755 tools/can_up.sh /usr/local/bin/can_up.sh
sudo install -m 0755 tools/can_watch.sh /usr/local/bin/can_watch.sh
sudo install -m 0644 tools/hotpotos-can.service /etc/systemd/system/hotpotos-can.service
sudo install -m 0644 tools/hotpotos-can@.service /etc/systemd/system/hotpotos-can@.service
sudo install -m 0644 tools/99-piper-can.rules /etc/udev/rules.d/99-piper-can.rules
sudo systemctl daemon-reload && sudo systemctl enable --now hotpotos-can.service
sudo udevadm control --reload-rules
```

---

## 目录结构

| 路径 | 说明 |
| --- | --- |
| [start_all.sh](start_all.sh) / [stop_all.sh](stop_all.sh) | 实机全栈一键启停脚本（自动加载 ROS 2 环境、拉起服务并安全退出） |
| [hotpotos/](hotpotos/) | 上层核心：点菜 Web 服务（[console.py](hotpotos/console.py)）、状态机规划器（[global_planner.py](hotpotos/global_planner.py)）、Task Manager（[task_manager.py](hotpotos/task_manager.py) / [real_task_manager.py](hotpotos/real_task_manager.py)）、遥测桥接（[telemetry.py](hotpotos/telemetry.py)）、陪聊（[chat.py](hotpotos/chat.py)）与前端页面（[hotpotos/web/](hotpotos/web/)） |
| [hotpotos_backend/](hotpotos_backend/) | 机械臂底层伺服、PiPER SDK 直控动作服务、视觉视频流与静态点位调试接口（`:8770`） |
| [ros2_ws/src/](ros2_ws/src/) | ROS 2 功能包（AprilTag 检测、相机与机械臂描述/MoveIt 配置、自定义消息） |
| [config/](config/) | 运行配置：`menu_real.json`（默认两菜菜单）、`planner_real.yaml`（观测点/出菜路点/沥汤停顿）、`pot_targets.json`（左右锅位偏置）与姿态库 |
| [tools/](tools/) | 硬件与系统工具：`can_up.sh`、`can_watch.sh`、systemd 服务与 udev 规则、`disable_sleep.sh` 等 |
| [calibration/](calibration/) / [calib/](calib/) | 相机-机械臂手眼标定与标定参数文件 |
| [tests/](tests/) | 单元测试套件（状态机、任务排程、菜单同步、锅位保持与复位、3D 遥测、陪聊模式） |
| [docs/](docs/) | 架构设计、接入/调试手册、硬件资料与实测记录 |

---

## 测试与当前状态

运行单元测试：

```bash
python3 -m unittest discover -s tests -v
```

- **当前验证状态**：仓库单元测试（28 项）已验证状态机规划、沥汤停顿、队列保存/强制释放/复位、两菜菜单配置同步、3D 遥测桥接与双模式陪聊；RDK X5 现场已跑通冷锅下的取篮下锅、定时与多路点取出全流程，以及 USB2CAN 守护与防休眠配置。
- **赛前实机复核项**：正式沸水热锅演示前需现场复测水汽条件下的 Tag 检测稳定性、锅口 `drip_pause_sec` 沥汤时长以及赛场灯光下的手动曝光/增益参数。

---

## 相关文档

- [文档总索引](docs/README.md)
- [系统架构说明](docs/architecture/system.md)
- [现场接手手册](docs/接手手册.md) · [ROS 2 调试页面说明](docs/调试页面.md) · [锅沿可达性验证](docs/锅沿验证.md)
- 开发与实验记录：[单篮调度与模拟控制台](docs/development/basket-demo.md) · [仿真环境配置](docs/development/arm-simulation.md) · [基础环境测试](docs/experiments/basic-env-check.md)
