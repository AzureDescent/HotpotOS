# Web 与 Task Manager 联调记录

2026-12-05 在开发机验证 v0.4 的单菜品任务链路。用 Python 本地 mock 和现有 `hotpotos-arm-sim:latest` 镜像验证，容器加载 ROS 2 Humble，在独立 ROS 域 87 运行 Web 后端和 mock 节点。容器使用内部回环通信，未接 RDK X5、相机或机械臂。本轮用模拟标签 ID 0 验证最小非负 ID。

| 验证 | 结果 |
|---|---|
| 本地 mock 的 HTTP 流程 | 成功任务收到检测到回位的六个阶段和终态。检测失败回传了 `TAG_NOT_FOUND`，后续阶段未出现。状态接口可重复读回任务和结果。 |
| 重试和单任务 | 模拟丢失受理回执后，Web 后端以原 ID 重试。重复请求收到最新反馈，mock 只执行一轮。另一个 ID 在忙时被拒绝。 |
| 两个独立 ROS 2 节点 | 通过提交和反馈 Topic 分别跑过成功和检测失败。mock 启动前 Web 返回等待连接，mock 停止后 Web 状态回到等待连接。 |
| 页面交互逻辑 | 用 Node 模拟 DOM 和网络，验证取消确认、连点保护、子阶段、失败原因、断连后原 ID 重试和成功显示。 |
| 单篮命令行 | `python3 -m hotpotos.scheduler demo_a --yes` 完成原有模拟放篮、计时和取篮流程。 |

RDK X5 上仍需用第一张菜品的实际标签 ID 和队友的 Task Manager 验证一轮冷锅空篮流程。启动和观察命令见 [单篮调度与 Task Manager 控制台](../development/basket-demo.md)。
