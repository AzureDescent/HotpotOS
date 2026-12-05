# global_planner 状态机验证

2026-12-05 在开发机验证 v0.4 单菜品状态机。ROS 2 流程在 `hotpotos-arm-sim:latest` 的 Humble 环境里由模拟 Detector 和 Control 完成。相机、机械臂和现场标定留到实机联调。

| 验证方式 | 结果 |
|---|---|
| `python3 -m unittest discover -s tests -v` | 六个用例通过。锅和食材分别使用各自检测帧的时间戳。夹取和释放阶段只调用夹爪，夹取后先抬升，释放后先撤离。缺失或过期时间戳、释放失败和撤离超时均终止流程。 |
| 本地 mock 的 HTTP 流程 | 完成从接单到回零的全部阶段，成功和检测失败均回传终态。相同任务 ID 的重试复用已有反馈。 |
| 容器内两节点 ROS 2 流程 | Web 通过提交和反馈话题分别跑通成功和检测失败。 |

真实 ROS 2 服务类型、对应字段和冷锅空篮的工作位参数待核对。接口和启动方式见 [global_planner](../development/global-planner.md)。
