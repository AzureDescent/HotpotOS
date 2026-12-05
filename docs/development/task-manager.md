# Task Manager

Task Manager 接收 Web 提交的 `task_id + food_tag_id`，校验食材标签，串行调用 [global_planner](global-planner.md) 并发布进度和终态。上游继续使用原来的提交和反馈话题。 [ROS 2 消息约定](basket-demo.md#接口和文件层次)

| 场景 | 反馈和行为 |
|---|---|
| 新任务且设备空闲 | 先写入 `accepted`，再启动一次 Planner。 |
| 同一任务 ID 和同一标签再次提交 | 重发该任务最新反馈。 |
| 同一任务 ID 携带其他标签 | 返回 `TASK_ID_CONFLICT`，保留原任务。 |
| 新任务使用未配置标签，或已有任务在执行 | 返回 `INVALID_TAG` 或 `BUSY`。更正标签或等空闲后，新确认对应新的任务 ID。 |
| Planner 执行失败或超时 | 将失败阶段、子阶段和错误原因回传给 Web。 |
| 运行中断后重启 | 原任务记录为 `TASK_INTERRUPTED`。新任务收到 `RECOVERY_REQUIRED`，直到现场确认已恢复。 |

独立进程默认把最新反馈写在 `~/.local/state/hotpotos/tasks.sqlite3`。设定 `XDG_STATE_HOME` 时，使用其下的 `hotpotos/`。模拟模式的文件名为 `simulated-tasks.sqlite3`，也可用 `--state-db` 指定仓库之外的路径。每个工作站共用一份任务库，同一个库只能由一个 Task Manager 进程打开。现有 Web 内置 mock 继续使用进程内存储。

ROS 节点在反馈改变时立即发布，并每秒重发最近一次受理任务的快照。这样 Web 与 Task Manager 先后启动或中途恢复连接时，可以收到已知任务的最新结果。现场确认设备和工位状态后，用相同的库和启动参数追加 `--ack-recovery` 启动 Task Manager。中断任务仍保留失败结果，新的执行由操作者重新确认。

## 在 Humble 中运行

在仓库根目录打开两个终端。示例用域 41 隔离演示，食材标签 7 对应默认菜单。只需软件环境。

```bash
source /opt/ros/humble/setup.bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.task_manager --simulate --food-tag-id 7
```

```bash
source /opt/ros/humble/setup.bash
ROS_DOMAIN_ID=41 python3 -m hotpotos.console --mode ros-mock --food-tag-id 7
```

打开 `http://127.0.0.1:8000`，选菜并确认。页面显示受理、检测、取放和回位的状态，最后显示成功。可在第三个已加载 Humble 环境的终端运行 `ROS_DOMAIN_ID=41 ros2 topic echo /hotpotos/task/feedback`。

## 连接实际工作站

实机入口使用现有的 `hotpotter_msgs`、Detector 和 Control 适配器。加载 ROS 2 Humble 和包含这些接口的 HotPotter 工作区，核对并示教 `config/planner_real.yaml` 中的工位配置，再用实际识别到的食材标签启动。

```bash
source /opt/ros/humble/setup.bash
source ~/Workspace/HotPotter/ros2_ws/install/setup.bash
python3 -m hotpotos.real_task_manager --config config/planner_real.yaml --food-tag-id "$FOOD_TAG_ID"
```

`FOOD_TAG_ID` 填已确认的菜品标签 ID。多个菜品可重复使用 `--food-tag-id`，或统一写在 YAML 的 `food_tag_ids` 中。启动 Web 时使用 `--mode ros` 并传同一个标签 ID。第一轮使用已经核对过停机方式的冷锅空篮工位。

自定义工作站适配模块可以继续用 `python3 -m hotpotos.task_manager --adapter station_adapter:build_planner --food-tag-id "$FOOD_TAG_ID"` 启动。工厂用传入的 ROS 节点构建客户端并返回 `GlobalPlanner`。

见 [Task Manager 验证记录](../experiments/task-manager-smoke.md)。
