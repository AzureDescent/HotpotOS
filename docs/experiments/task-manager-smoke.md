# Task Manager 验证

2026-12-05 在开发机用本地 mock 和 `hotpotos-arm-sim:latest` 的 ROS 2 Humble 容器验证。RDK X5 实机、现场 Detector 和 Control 服务待联调。

| 验证 | 结果 |
|---|---|
| `python3 -m unittest discover -s tests -v` | 11 个用例通过。覆盖并发重复提交、忙时拒绝、相同 ID 的标签冲突、数据库独占、回执发送失败、进程重启去重及中断恢复。 |
| 独立 ROS 2 Task Manager | 网页已收到执行中进度时强制结束模拟 Manager。用同一 SQLite 库重启后，原网页收到带失败阶段的 `TASK_INTERRUPTED`，新任务收到 `RECOVERY_REQUIRED`。 |
| 恢复后重新接单 | 加 `--ack-recovery` 并用 `--adapter` 加载测试适配模块。新任务回传成功并保持原任务的失败记录。 |
| 现有 mock 入口 | 本地 HTTP 和两节点 ROS 2 的成功、检测失败流程均通过。 |
| 合并后的实机入口 | 在 Humble 中为 `hotpotos.real_task_manager` 换入模拟的 Detector 和 Control，沿实际 ROS 2 话题提交。新 Web 进程再次提交原任务 ID 时收到已完成的反馈，模拟设备只执行了一轮。未配置的食材标签收到拒绝。 |

强制结束进程后，DDS 的节点发现状态有延迟。本轮以任务回执确认接单，回执超时可沿用原 ID 重试。 [独立进程启动与恢复步骤](../development/task-manager.md)
