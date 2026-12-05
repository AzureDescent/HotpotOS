# v0.4 global_planner

Task Manager 串行调用 `GlobalPlanner.run(food_tag_id, on_progress)`，保留 `task_id` 供受理、进度及终态反馈使用。Planner 通过传入的 Detector 和 Control 执行状态机，途径点由 Planner 生成，运动由 Control 执行。

| 阶段 | 动作 |
|---|---|
| `DETECT` | 到锅位观测角检测锅 tag，再到食材观测角检测食材 tag，随后回位。每次观测的最早时间为观测位到位后的当前时刻。每张有效检测帧用自己的时间戳交给 Control 转换。 |
| `MOVE_TO_FOOD` | 用食材 tag 位姿和标定偏移计算夹取姿态，从上方移到夹取位。 |
| `GRAB` | 闭合夹爪。 |
| `MOVE_TO_POT` | 先沿基座 +Z 抬升，再移到锅位上方，最后下放到释放位。 |
| `RELEASE` | 打开夹爪。 |
| `RETURN` | 先沿基座 +Z 撤离锅位，再请求回零。Control 确认回零后返回 `succeeded`。 |

检测丢失、时间戳缺失或过期、服务失败和超时会终止该轮任务。反馈为 `failed`，`fsm_state` 为 `ERROR`，并保留失败前的 `stage`、`sub_stage` 和原因。现场恢复由操作者负责。

## 与 Detector、Control 对接

| v0.4 服务 | Python 调用边界 |
|---|---|
| `/detector/detect` | 根据 `min_stamp_sec` 和 `want_ids` 返回目标 tag 的相机系位姿与检测时间戳。未识别到时返回空值。 |
| `/control/transform` | 接收相机系位姿及该帧时间戳，查询对应时刻的关节反馈并返回基座系位姿。 |
| `/control/move_joints`、`/control/go_home` | 执行观测位或回零动作，收到到位反馈后返回。 |
| `/control/execute_waypoints` | 接收基座系途径点及速度比，确认执行到位后返回。 |
| `/control/gripper` | 接收夹爪开闭指令并确认指令执行。实际抓取结果需独立反馈。 |

Planner 将每次调用的超时值传给适配器。适配器需要在超时时抛出 `TimeoutError`，服务失败时抛出 `RuntimeError`。设备执行和停机由 Control 负责。Planner 的观测时钟与 Detector 的帧时间戳须使用同一时间源。

`PlannerConfig` 由联调入口传入，包含锅 tag ID、两个六轴观测位（rad）、tag 到夹取/释放位的标定变换、净空和超时。位姿使用米与 `xyzw` 单位四元数，抬升方向约定为基座 +Z。速度比默认 0.3，上限 0.5。mock 配置为示例数据。实机需填入现场标定值，并以冷锅空篮低速确认坐标、净空和停止方式。

## 运行演示

在仓库根目录用 Python 3.10 或更新版本运行。模拟模式可在开发机直接执行。

```bash
python3 -m unittest discover -s tests -v
python3 -m hotpotos.console --mode mock
python3 -m hotpotos.console --mode mock --mock-fail detect --port 8001
```

成功用例在回零后显示「任务成功」。故障用例在「观察食材」阶段显示未检测到食材标签。用 ROS 2 运行同一 mock 见 [Task Manager 接线](basket-demo.md#rdk-x5-验证-ros-2-接线)。

实机入口通过 HotPotter 的 ROS 2 Action 和 Service 调用 Planner。联调前加载 HotPotter 工作区并核对现场标定配置。 [实机启动说明](task-manager.md#连接实际工作站) · [状态机验证记录](../experiments/global-planner-smoke.md)
