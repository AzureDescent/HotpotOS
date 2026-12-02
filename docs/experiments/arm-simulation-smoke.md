# 机械臂仿真验证

2026-12-02 在 Ubuntu 24.04 宿主机上用 Docker 构建 ROS 2 Humble / MoveIt 2 镜像。构建和启动命令见[环境配置指南](../development/arm-simulation.md)。

- 无窗口启动了 `/move_group`。机械臂、夹爪和关节状态广播控制器均为 active。
- 通过 `/plan_kinematic_path` 请求 `arm` 组将 `joint1` 从零转到 0.15 rad，其余六轴中的五轴目标为零。MoveIt 返回 9 个轨迹点。
- 通过 `/execute_trajectory` 执行该轨迹，返回成功，`/joint_states` 的 `joint1` 约为 0.152 rad。
- 图形模式已验证 RViz 初始化与 `arm` 规划组就绪。

后续在无窗口模式通过 `/apply_planning_scene` 加入锅，并用 `/get_planning_scene` 读回一个直径 320 mm 的圆柱锅底和 32 段锅壁，核对总高 130 mm、内深 100 mm。RViz 中的交互试规划、桌面与漏篮碰撞体及实机取放待验证。
