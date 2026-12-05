# HotpotOS 系统架构

RDK X5 上运行一个 HotPotOS 应用，内部设一个 Data Node，集中保存供各模块读取的最新状态。食客页面和调度复用现有接口。PiPER-X 执行器独占实机运动命令。队友的 HotPotter 进程继续独占 Gemini 305，视觉从现有彩色快照接口取图。

```mermaid
flowchart LR
    Camera["Gemini 305"] --> Capture["HotPotter 采集"]
    Capture -->|彩色快照| Vision["视觉"]
    subgraph Data["Data Node"]
        V["vision · 食材候选 / 采集时间"]
        A["arm · 关节 / 使能 / 故障"]
        T["task · 当前食材 / 阶段 / 倒计时"]
    end
    Vision -->|写入| V
    Arm["PiPER-X 执行器"] -->|写入| A
    App["应用与调度"] -->|写入| T
    V -->|读取候选| App
    A -->|读取设备状态| App
    T -->|读取任务进度| App
    Browser["食客页面"] <-->|确认开始与读取状态| App
    App -. 放篮 / 取篮 .-> Arm
    Arm -. 到位 / 失败 .-> App
    Arm <-->|can1| Piper["PiPER-X"]
```

## Data Node 协议

首版的 Data Node 是应用进程内的线程安全状态存储。每类数据由一个模块写入，读端拿到同一时刻的快照。这里的 Node 指统一的数据入口，进程和 ROS 2 节点是后续部署选择。

| 数据 | 唯一写入方 | 首版字段和约定 |
|---|---|---|
| `vision` | 视觉 | 候选 `ingredient_id` 和采集时间。无有效识别时值为空。只有食材表中的 ID 能进入候选，过期候选清空。 |
| `arm` | PiPER-X 执行器 | 六轴 `joint1` 到 `joint6` 的角度（rad）、六轴使能状态、故障码和最新 CAN 反馈时间。还没收到数据或反馈过期时标记不可用。 |
| `task` | 应用内的调度 | `ingredient_id`、`stage`、`message` 和涮煮截止时间。剩余秒数从同一个单调时钟截止时间计算，只在 `cooking` 有值。任务启动后食材和时长固定。 |

应用层的时间戳用于区分数据是否新鲜。相机侧按采集时间或采集序号判断新帧；机械臂侧用 SDK 收到实际反馈的时间，不用轮询调用时间替代。若时间源不同，只在对应模块内计算数据年龄，再对外给出是否可用。浏览器通过现有 HTTP 接口读快照，首版保留已用的 `GET /api/ingredients`、`POST /api/start` 和 `GET /api/status`。开始请求仍只传 `{"ingredient_id":"demo_a"}`，调度查食材表获得时长。并发的第二个启动请求返回 `409`。

**命令有独立入口。** 网页确认进入调度，调度调用 `place_basket() -> None` 或 `retrieve_basket() -> None`。返回代表对应动作已完成，到位超时抛 `TimeoutError`，其他动作失败抛 `RuntimeError`。Data Node 更新只改变可观察状态。执行器使用自己的新鲜反馈做动作验收，它是唯一发实机运动指令的模块。现场标定的关节目标、夹爪参数和速度放在实机配置中，默认控制台继续用模拟执行器。

## 第一条集成链

```mermaid
sequenceDiagram
    participant UI as 网页
    participant S as 应用与调度
    participant D as Data Node
    participant A as 执行器
    UI->>S: 确认 ingredient_id
    S->>D: 写入 placing，锁定当前食材
    S->>A: place_basket()
    A->>D: 更新机械臂反馈
    A-->>S: 放篮完成，篮子由锅位支撑
    S->>D: 写入 cooking 和截止时间
    UI->>S: GET /api/status
    S-->>UI: task 快照和 remaining_seconds
    Note over S,D: 同一个截止时间到点
    S->>D: 写入 retrieving
    S->>A: retrieve_basket()
    A-->>S: 篮子已到出料位
    S->>D: 写入 completed
```

先用 `demo_a`、冷锅空篮、固定锅位和手动选菜跑通这条链。首轮可以把执行器换成模拟，验证接口和状态转换。接入扫码时，视觉只填同一个食材 ID，确认后的时序与手动选菜一致。

## 三人交付与对接

| 负责 | 交付 | 独立验收 |
|---|---|---|
| 视觉 | 沿用 HotPotter 彩色快照与采集状态，识别后只更新 `vision`。和应用组共用食材表。 | 用保存的照片和真实相机各验证一次已知码。未知码、过期帧和重复识别不会启动任务。 |
| 应用与调度 | 实现 Data Node、复用网页和 `run_cycle()`，把模拟执行器接到同一接口。 | 只靠手动选菜及模拟执行跑完时序。倒计时只在放篮成功之后出现，刷新后保持同一个任务，拒绝并发启动。 |
| 机械臂 | 用一个 SDK 实例提供 `arm` 反馈和放篮、取篮实现，提交工位配置和到位条件。 | 在冷锅空篮下分别验证两个动作及失败回报。放篮成功包含松夹后篮子稳定，取篮成功包含篮子到达出料位。 |

## 任务失败与恢复

- 放篮失败时不计时，取篮失败时不报完成。动作超时、反馈失联或故障时，执行器按现场验证的停止方式处理，调度写入 `failed` 并等待人工确认。
- 进程重启后不自动续跑实机任务。现场操作者先确认机械臂和篮子的位置，再允许接单。
- 现有 `tools/arm_bridge.py` 和零点脚本用于独立诊断及维护。正式联调时以执行器写入 Data Node 的反馈为准。

## ROS 2 迁移首轮

板卡上用三个 Topic 接线。Data Node 继续做应用内的状态快照，ROS 2 订阅和发布与它对接。浏览器沿用 HTTP，机械臂的放篮和取篮继续走进程内调用。ROS 2 首轮只接状态及识别结果。

```mermaid
flowchart LR
    C["HotPotter 彩色快照"] --> V["视觉节点"]
    V --> T1["/hotpotos/vision"]
    T1 --> D["HotpotOS · Data Node 与调度"]
    D --> T3["/hotpotos/task"]
    D <-->|HTTP| B["食客页面"]
    D -. 放篮 / 取篮及结果 .-> A["PiPER-X 执行器"]
    A --> T2["/joint_states"]
    T2 --> R["RViz / ros2 topic echo"]
    A <-->|can1| P["PiPER-X"]
```

| 对应数据 | Topic 与类型 | 发布内容 |
|---|---|---|
| `vision` | `/hotpotos/vision`，`std_msgs/msg/String` | JSON 包含 `ingredient_id`（如 `"demo_a"`）和 `captured_at_ms`（Unix 毫秒）。无法识别时 ID 为 `null`。订阅方检查 ID 和新鲜度，只更新菜品候选。 |
| `arm` | `/joint_states`，`sensor_msgs/msg/JointState` | `joint1` 到 `joint6`、弧度角度和新鲜 CAN 反馈的接收时间。使能和故障继续由执行器写应用内的 `arm` 状态。 |
| `task` | `/hotpotos/task`，`std_msgs/msg/String` | 同一份 HTTP 状态 JSON，含 `stage`、`ingredient_id`、`message` 和 `remaining_seconds`。阶段变化时立即发布，计时期间每秒更新。 |

所有发布、订阅和 CLI 检查先在板卡同一个 ROS 域运行。初版 QoS 使用 Reliable、Volatile、Keep Last 1。关节数据过期时停止发布新样本。实机与仿真分别启动，确保每个 ROS 域内的 `/joint_states` 只来自本次启用的数据源。

- **前 30 分钟**，三人分头发布视觉测试 ID、只读六轴反馈、模拟任务状态。用 `ros2 topic list -t` 和 `ros2 topic echo` 检查各自输出。
- **30–75 分钟**，应用订阅 `/hotpotos/vision`，用模拟执行器跑扫码候选、确认、放篮、计时和取出。网页与 `/hotpotos/task` 对照同一任务。
- **75–120 分钟**，接真实图像和已独立验证的冷锅空篮动作。实机动作未达到验收条件时，保留模拟执行完成 ROS 2 数据链验证。

跨机 RViz 和 ROS 2 Action 等本机链跑通后再接。三类 Topic 的对接不依赖自定义消息包。

- [ROS 2 QoS 说明](https://github.com/ros2/ros2_documentation/blob/humble/source/Concepts/Intermediate/About-Quality-of-Service-Settings.rst)
- [JointState 定义](https://github.com/ros2/common_interfaces/blob/humble/sensor_msgs/msg/JointState.msg)

## 联调顺序

1. 先用手动选菜，接入经过冷锅空篮验证的两段动作，确认一轮放篮、计时、取出和状态回报。
2. 接上 HotPotter 快照识别，验证扫码能填充候选，重复扫码、识别失败和手动选菜都由同一条确认链路处理。
3. 演练一次放篮失败、一次反馈断开和一次浏览器刷新，确认动作失败后停住，浏览器能读回任务状态。

目前已具备模拟调度、实机关节反馈和相机采集。本文记录集成设计，实机单篮闭环和失败恢复待联调。

- [现有单篮调度与界面接口](../development/basket-demo.md)
- [设备环境验证记录](../experiments/basic-env-check.md)
