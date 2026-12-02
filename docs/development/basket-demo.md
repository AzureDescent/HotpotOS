# 单篮调度与工作空间

## 调度入口

在仓库根目录用 Python 3.10 或更新版本运行，无需设备或第三方 Python 包。

### 浏览器控制台

```bash
python3 -m hotpotos.console
```

打开终端显示的 `http://127.0.0.1:8000`。选择食材并点击「开始涮煮」，页面会显示当前食材以及下锅、涮煮、捞出和完成状态。倒计时和进度条从模拟放篮成功后开始，任务运行期间控件锁定。可用 `--port 8001` 更换端口。Ctrl+C 停止服务。

控制台只监听本机，启动入口固定使用模拟执行器。两个食材的秒数用于演示。前端通过 `GET /api/ingredients` 获取菜单、`GET /api/status` 读取状态、`POST /api/start` 提交 `{"ingredient_id":"demo_a"}`。后续可用相机识别结果填入食材选择，由操作者点击开始。执行器接口仍由调度层定义。

### 命令行

```bash
python3 -m hotpotos.scheduler demo_a
python3 -m hotpotos.scheduler demo_a --yes --fail place
python3 -m hotpotos.scheduler demo_b --yes --fail retrieve
```

输入 `y` 确认。正常流程为放篮、计时、取篮、完成。放篮超时时不会计时，取篮超时时不会报完成。演示时长设为 3 和 5 秒。食材 ID 可直接作为扫码输出，手动输入可用于无相机演示。当前执行器只模拟动作结果。接入 MoveIt 或厂商 SDK 时复用 `place_basket()` 和 `retrieve_basket()`，在收到到位反馈后返回，失败或超时则抛出异常。锅内篮子需要支架或挂点才能在计时阶段释放夹爪。

## 桌面布局与复测

锅直径 320 mm。[漏网尺寸图](../漏网尺寸.jpg)标示口径 90 mm、底径 60 mm、深度 72 mm，柄部标注 65 mm。柄部尺寸用于估算，TCP 与篮口的相对偏移待测。

从机械臂基座俯视，假定前方为 +X，桌面为高度零。锅中心暂放在 (360, 120) mm，取篮中心放 (360, −240) mm，远侧锅内篮中心放 (360, 200) mm，对侧锅外出料位放 (360, 360) mm。下放位置的篮口到名义锅壁留约 35 mm 径向余量，未计锅沿形状、篮柄和支架。TCP 候选点假定在篮中心向基座方向偏 80 mm、比篮口高 30 mm。锅沿暂按 140 mm，横移 TCP 高度 270 mm，对应篮底高于锅沿约 28 mm。

以下在 Bash 中运行，需要 `uv` 和联网。模型从厂商仓库获取，SciPy 仅供工作空间脚本使用。

```bash
uv run --no-project --with scipy python sim/check_workspace.py \
  <(curl -fsSL https://raw.githubusercontent.com/agilexrobotics/agx_arm_urdf/680fa925cd00db7e2628563d2edc5540963045de/piper_x/urdf/piper_x_description.urdf) \
  --base-height 0.18 --yaw 0
```

当前脚本检查离散点的逆运动学，位置残差门槛为 1 mm，姿态为 1°。结果见[工作空间验证记录](../experiments/workspace-screening.md)。现有 RViz demo 使用普通 PiPER 模型，可练习规划操作。工作空间脚本使用厂商 PiPER-X URDF。

下一步在无硬件时，用这些假设做桌面、锅壁、锅沿和夹持漏篮的碰撞模型，检查连续轨迹、自碰撞和基座垫高后的支撑结构。用纸板或泡沫做 1:1 漏篮柄和工位样件，验证夹取面、锅内挂点和出料方向。拿到实机后先量锅沿、柄部和 TCP，再用冷锅空篮低速复测。

- [PiPER-X 厂商规格](https://global.agilex.ai/products/piper-x-6-dof-robotic-arm-spherical-wrist)
- [PiPER-X URDF 固定版本](https://github.com/agilexrobotics/agx_arm_urdf/blob/680fa925cd00db7e2628563d2edc5540963045de/piper_x/urdf/piper_x_description.urdf)
