# 单篮调度与工作空间

## 调度入口

### 浏览器控制台与 Task Manager

独立 Task Manager 的启动、去重和中断恢复方式见 [Task Manager](task-manager.md)。

在仓库根目录用 Python 3.10 或更新版本运行本地 mock，无需 ROS 2 或硬件。

```bash
python3 -m hotpotos.console --mode mock
python3 -m hotpotos.console --mode mock --mock-fail detect --port 8001
```

分别打开终端显示的地址。默认 mock 菜单包含鱼丸、土豆块和玉米段。点击菜卡添加，调整下锅顺序及秒数，然后确认计划。机械臂任务按列表顺序逐个提交，每道菜收到回位成功后开始各自的倒计时。多个倒计时可以重叠，计时到点后由现场人员检查和取用。

检测或放置失败会暂停余下食材，可以取消待下锅的部分。运行中的动作和已开始的计时继续显示。浏览器刷新会从同一个 Web 后端恢复计划和进度。计划保存在 Web 进程内，Ctrl+C 停止服务。 [多食材验证记录](../experiments/multi-food-console-smoke.md)

#### RDK X5 验证 ROS 2 接线

需要 ROS 2 Humble、`rclpy` 和 `std_msgs`。在两个终端分别运行下面两组命令。示例用 ROS 域 41 隔离 mock，用标签 ID 7 作为模拟数据。

```bash
source /opt/ros/humble/setup.bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.mock_task_manager
```

```bash
source /opt/ros/humble/setup.bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.console --mode ros-mock
```

页面应显示「ROS 2 模拟模式」，两端发现彼此后可以接单。给 mock 加 `--fail detect` 可演示检测失败。停掉 mock 后，页面应显示等待 Task Manager 连接。控制台绑定 `127.0.0.1`。从笔记本访问板端页面时，可以用 `ssh -L 8000:127.0.0.1:8000 <板端用户>@<板端地址>`，然后访问本机的 `http://127.0.0.1:8000`。

可在加载 Humble 环境的第三个终端观察回执和进度。

```bash
ROS_DOMAIN_ID=41 ros2 topic echo /hotpotos/task/feedback
```

联调真实 Task Manager 时，在与它相同的 ROS 域启动 Web 控制台，按现场实际值传入第一张菜品标签 ID 和菜名。以下命令会提示输入已识别的数字 ID。

```bash
source /opt/ros/humble/setup.bash
printf '第一张菜品的 AprilTag ID：'
read -r FOOD_TAG_ID
python3 -m hotpotos.console --mode ros --food-tag-id "$FOOD_TAG_ID" --food-name 肥牛卷
```

实机先用冷锅和空篮，按现场验证过的停机方式操作。同一 ROS 域只启动一个 Task Manager。任务成功以 v0.4 的 `RETURN` 完成为准。

#### 多食材菜单

`--menu` 读取 JSON 菜单，包含标签 ID、菜名和默认秒数。下面的 ID 与秒数用于模拟演示，实机请填写现场标签并确认计时参数。每个标签在一轮计划里出现一次。

```json
[
  {"food_tag_id":7,"name":"鱼丸","cook_seconds":240},
  {"food_tag_id":8,"name":"土豆块","cook_seconds":360},
  {"food_tag_id":9,"name":"玉米段","cook_seconds":480}
]
```

将示例保存到 `/tmp/hotpotos-menu.json` 后，可以用两个已加载 Humble 的终端联调多食材。Task Manager 的允许列表与 Web 菜单使用相同标签。

```bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.task_manager --simulate --food-tag-id 7 --food-tag-id 8 --food-tag-id 9
```

```bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.console --mode ros-mock --menu /tmp/hotpotos-menu.json
```

实机用同一菜单格式和 `--mode ros`，单菜品入口可用 `--cook-seconds` 设置默认时长。网页显示的计时用于提示，完成状态以现场检查为准。

#### 接口和文件层次

浏览器通过 `GET /api/ingredients` 获取菜单，`POST /api/plan` 确认多食材计划，`GET /api/status` 读取任务和每道菜的计时。受理状态待确认时，`POST /api/start` 仍可用原任务 ID 重试。Task Manager 接收的请求仍只有 `task_id` 与 `food_tag_id`。HTTP 的 `202` 表示 Web 后端已收到提交，Task Manager 的 `accepted` 反馈表示已受理。

| ROS 2 Topic | 发布方 → 订阅方 | JSON 内容 |
|---|---|---|
| `/hotpotos/task/submit` | Web 后端 → Task Manager | `task_id` 为小写带连字符的 UUID，`food_tag_id` 为非负整数 |
| `/hotpotos/task/feedback` | Task Manager → Web 后端 | 每条包含 `task_id`、`status`，进度附 `fsm`、`stage`、可选 `sub_stage`，失败或拒绝附 `error_code`、`message` |

两条话题都是 `std_msgs/msg/String`，JSON 放在 `data`。QoS 使用 Reliable、Volatile、Keep Last 10。状态依次为 `accepted`、`running`、`succeeded` 或 `failed`，接单拒绝发 `rejected`。阶段使用 v0.4 的名称，例如 `global_planner / DETECT / look_at_food`。mock Task Manager 调用 [global_planner 状态机](global-planner.md)，由模拟 Detector 和 Control 返回动作结果。

```jsonl
{"task_id":"3c742085-cecb-4218-8469-50fec8ba2a83","food_tag_id":7}
{"task_id":"3c742085-cecb-4218-8469-50fec8ba2a83","status":"accepted"}
{"task_id":"3c742085-cecb-4218-8469-50fec8ba2a83","status":"running","fsm":"global_planner","stage":"DETECT","sub_stage":"look_at_food"}
{"task_id":"3c742085-cecb-4218-8469-50fec8ba2a83","status":"failed","fsm":"global_planner","stage":"DETECT","sub_stage":"look_at_food","error_code":"TAG_NOT_FOUND","message":"检测阶段未找到食材标签"}
```

Task Manager 在启动 FSM 前登记任务。重复收到同一 ID 和标签时重发最新反馈，同一 ID 搭配其他标签则拒绝。Web 等待回执 3 秒后会显示「受理待确认」。重试沿用原 ID。

```text
hotpotos/
├── console.py             Web HTTP 入口，保存页面所需任务状态
├── web/                   选菜确认、任务进度和结果
├── task_protocol.py       话题名、任务请求校验和反馈状态
├── ros_tasks.py           ROS 2 的收发及 mock 节点接线
├── task_manager.py       接单、去重、Planner 调度和任务记录
├── mock_task_manager.py   模拟 Detector 和 Control
├── global_planner.py      v0.4 状态机和途径点生成
└── scheduler.py           原单篮计时的独立命令行入口
```

验证条件和结果见 [Web 与 Task Manager 联调记录](../experiments/task-manager-console-smoke.md)。

### 文字陪聊

控制台的「等锅聊两句」可以接着聊锅底和菜品，也可以实时回答当前任务做到哪一步。比如先选菜并确认，再点「现在到哪一步了？」或「下一轮吃什么？」。进度和结果来自 Task Manager 的当前状态。下单仍由选菜面板发起。

默认 mock 启动命令也会启用文字陪聊，通用问题显示「演示回复」。要接本机 Ollama，启动 Ollama 服务后，从仓库根目录运行：

```bash
ollama pull qwen2.5:1.5b
HOTPOTOS_CHAT_MODEL=qwen2.5:1.5b python3 -m hotpotos.console --mode mock
```

模型接口默认是 `http://127.0.0.1:11434/v1`。可以用 `HOTPOTOS_CHAT_BASE_URL` 改成已有的 OpenAI 兼容服务。需要认证时从服务端环境变量 `HOTPOTOS_CHAT_API_KEY` 读取密钥。模型调用失败时会显示「模型暂不可用 · 演示回复」，任务状态仍可通过原入口读取。聊天记录保存在当前页面。

本轮也用 llama.cpp 跑通了 Qwen2.5 1.5B。将下载的 GGUF 放在仓库之外，在开发机启动模型服务，再给控制台传入对应的接口和模型名。 [Qwen 官方模型](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF) · [llama.cpp 运行包](https://github.com/ggml-org/llama.cpp/releases/tag/b6900)

```bash
llama-server --host 127.0.0.1 --port 11435 --model /path/to/qwen2.5-1.5b-instruct-q4_k_m.gguf --alias hotpotos-qwen --ctx-size 4096 --parallel 1
HOTPOTOS_CHAT_BASE_URL=http://127.0.0.1:11435/v1 HOTPOTOS_CHAT_MODEL=hotpotos-qwen python3 -m hotpotos.console --mode mock --port 8001
```

控制台跑在板端、模型跑在开发机时，可在 SSH 转发 Web 端口的同时，用 `-R 127.0.0.1:11435:127.0.0.1:11435` 让板端访问开发机模型端口。验证记录见 [文字陪聊演示验证](../experiments/chat-demo-smoke.md)。

### 命令行

在仓库根目录用 Python 3.10 或更新版本运行单篮计时演示，无需设备或第三方 Python 包。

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
