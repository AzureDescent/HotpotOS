# 机械臂规划仿真

首轮在 Ubuntu 24.04 上用 Docker 运行 Ubuntu 22.04、ROS 2 Humble、MoveIt 2 和 RViz，复用松灵带夹爪的模型。固定版本的官方 launch 使用 `mock_components/GenericSystem` 执行轨迹，仿真无需接 CAN。此配置用于检查可达性、关节运动和已建模的碰撞。

## 先认识这几层

| 名称 | 在这次实验中做什么 |
|---|---|
| Ubuntu 24.04 与 Docker | 你在宿主机终端编辑仓库。Docker 根据 `sim/Dockerfile` 构建一个 Ubuntu 22.04 + ROS 2 Humble 镜像，容器是这个镜像的一次运行。 |
| ROS 2 Humble | 让多个节点交换数据。话题（topic）适合持续发布关节状态，动作（action）适合发送一段耗时轨迹并收到反馈和结果。它们运行在 Linux 上。 |
| URDF / Xacro | 描述连杆、关节、坐标和几何。Xacro 在启动时生成 URDF。模型相当于你以前用过的关节定义、连杆参数和模型坐标的集中描述。 |
| MoveIt 2 | 根据模型、目标和碰撞场景，计算六关节随时间变化的轨迹。类似上位机的规划部分。 |
| ros2_control 与 mock | 轨迹控制器接收目标并更新模拟关节状态。实机控制链中的 CAN 通信、夹爪反馈和电机闭环由之后确认的厂商控制入口负责。 |
| RViz | 显示模型、起点、目标和规划路径，便于交互调试。夹持摩擦、篮子负载和机械重复性靠实机测。 |

## 1. 在仓库根目录构建镜像

需要可运行的 Docker，以及首次构建时访问 Docker Hub、Ubuntu 和 ROS 软件源、GitHub 源码下载站的网络。只跑无窗口检查时可以在 SSH 终端操作。图形模式需要本机 X11 显示会话和 `xauth`。

在宿主机终端执行：

```bash
pwd
docker info --format '{{.ServerVersion}}'
docker build -t hotpotos-arm-sim sim
```

`pwd` 应显示 HotpotOS 仓库目录。`-t` 给镜像命名，最后的 `sim` 是构建上下文，Docker 只需要读取该目录。Dockerfile 内的 `apt-get` 安装容器依赖，`ADD` 下载指定提交的厂商源码压缩包，`colcon build --packages-up-to` 构建目标 ROS 包及其工作区依赖。构建后的 `install/setup.bash` 把这些包加入当前 shell 的搜索路径。源码和 `build/`、`install/`、`log/` 都留在镜像里。

构建包含厂商的 `piper_gazebo` 包，因为上游 Xacro 展开时会查找它的配置路径。本次启动使用 mock 控制器，Gazebo 物理引擎无需安装或启动。

## 2. 先检查 ROS 节点与控制器

在第一个终端启动无窗口仿真：

```bash
docker run --rm -it --name hotpotos-arm-sim-check hotpotos-arm-sim \
  bash -c 'source install/setup.bash && exec ros2 launch piper_with_gripper_moveit demo.launch.py use_rviz:=false'
```

启动后，在第二个终端检查同一个容器。ROS 环境变量对 shell 生效，`docker exec` 新开的 shell 需要重新加载环境：

```bash
docker exec hotpotos-arm-sim-check bash -c '
  source /opt/ros/humble/setup.bash
  source install/setup.bash
  ros2 node list
  ros2 control list_controllers
  ros2 topic echo /joint_states --once
'
```

预期看到 `/move_group`、处于 `active` 的 `arm_controller` 和 `joint_state_broadcaster`，以及包含关节名称与位置的消息。用第一个终端的 Ctrl+C 停止。两个终端里的 CLI 都在同一容器内运行，模拟节点的发现限制在本地。

## 3. 打开 RViz，规划一段动作

在带 X11 的 Linux 桌面终端运行。先用 `echo "$DISPLAY"` 确认有显示地址，并用 `command -v xauth` 确认有 X11 授权工具。下面的命令用临时文件传递当前会话的 X11 授权，无需修改桌面的全局访问设置。

```bash
(
  sim_xauth=$(mktemp) || exit 1
  trap 'rm -f "$sim_xauth"' EXIT
  if ! xauth nlist "$DISPLAY" | sed 's/^..../ffff/' | xauth -f "$sim_xauth" nmerge - ||
     [ ! -s "$sim_xauth" ]; then
    echo "未找到当前 DISPLAY 的 X11 授权" >&2
    exit 1
  fi
  docker run --rm -it --name hotpotos-arm-sim-check \
    -e DISPLAY -e XAUTHORITY=/tmp/hotpotos.xauth \
    -e QT_X11_NO_MITSHM=1 -e LIBGL_ALWAYS_SOFTWARE=1 \
    -v /tmp/.X11-unix:/tmp/.X11-unix:ro \
    -v "$sim_xauth:/tmp/hotpotos.xauth:ro" \
    hotpotos-arm-sim
)
```

`-e` 传环境变量，`-v` 挂载 X11 套接字和授权文件，`:ro` 设成只读。`--rm` 在退出后清理容器，镜像可重复使用。

1. 在 RViz 的 MotionPlanning 面板选择 `arm` 规划组。
2. 在工具栏选 Interact，小幅拖动末端目标。点 Plan，观察起点、轨迹和终点。
3. 点 Execute，观察模型走到目标后停下。Ctrl+C 退出。
4. 从仓库根目录打开第二个终端，按下面的命令加入锅模型，再逐段检查取篮上方、抬升、越过锅沿和下放。

如果第 2 步节点与关节状态正常，而第 3 步打不开窗口，先查桌面会话的 `DISPLAY` 和 `xauth`。规划失败时，先把目标拉回初始姿态附近，并查看 MoveIt 日志。

动手练习时，先预测从 Plan 到 Execute 哪一步会改变当前关节值，再从第二个终端复用第 2 步的检查命令，用 `/joint_states` 验证。

### 加入 32 cm 火锅

```bash
docker exec -i hotpotos-arm-sim-check bash -c 'source install/setup.bash && python3 - "$@"' _ \
  --x 0.36 --y 0.12 < sim/add_pot.py
```

预期输出 `已添加 hotpotos_pot`。锅会出现在同一 RViz 场景里，也可在 MotionPlanning 的 Scene Objects 选项卡查看。如果物体未显示，检查 MotionPlanning 的场景几何显示是否开启。

模型用一个圆柱锅底和 32 个窄盒近似圆形锅壁，外径 32 cm、外高 13 cm、内深 10 cm，顶部向内开口。锅壁暂按 3 mm，锅底以下空间按 30 mm 实心包络处理。脚本中的 `make_pot()` 定义尺寸和各段的位置。默认基座和台面齐高，加入 `--base-height 0.18` 可按对侧布局把台面设在基座下方 18 cm。修改位置后重跑会替换同名碰撞对象。

可以将末端目标先放到锅口上方，再试规划到锅口内。若目标贴到锅壁或锅底，MoveIt 会将其纳入碰撞检查。场景目前只加入锅，锅柄、支座、桌面和夹持中的漏网几何需要实测后补充。

## 4. 把成果留在仓库

从仓库根目录用 `git status --short` 看本次改动。环境配置集中在 `sim/Dockerfile`，操作说明放在本页。第一次成功后，在 `docs/experiments/` 记下镜像构建命令、目标姿态、执行结果和异常。等工位尺寸确定，再把实际用到的规划场景加入 `sim/`。

## 仿真与实机的边界

HotpotOS 调度层发出 `放篮`、`取篮` 两个动作请求，执行层负责动作内的工位、夹爪、到位确认和超时。放篮成功后开始计时。动作失败或超时时停住流程，等待人工处理。扫码和调度共享这套语义。

- 仿真入口使用 MoveIt 和 mock 控制器。验证关节目标、动作顺序与碰撞场景。
- 实机入口单独启动。先用厂商 SDK 或驱动读状态，核对 PiPER-X 型号、固件、关节单位及夹爪，再低速验证现场标定的点位。执行成功以实机反馈为准。赛前先验证固定点位方案，在线规划待确认兼容性和实际需求后再接。
- 仿真和实机各自维护工位参数。同一工位名可共享，位置和关节数值由各自环境决定。调度默认无实机连接，实机执行由操作者显式启动。

本机已验证镜像构建、RViz 启动和无窗口规划及模拟执行。具体结果见[仿真验证记录](../experiments/arm-simulation-smoke.md)。

- [官方 MoveIt 文档](https://github.com/agilexrobotics/piper_ros/blob/017ffefa64511bc6325bd77ddc4e16065c152051/src/piper_moveit/README.md)
- [固定版本的 mock 控制器配置](https://github.com/agilexrobotics/piper_ros/blob/017ffefa64511bc6325bd77ddc4e16065c152051/src/piper_moveit/piper_with_gripper_moveit/config/piper.ros2_control.xacro)
- [MoveIt RViz 操作教程](https://moveit.picknik.ai/humble/doc/tutorials/quickstart_in_rviz/quickstart_in_rviz_tutorial.html)
