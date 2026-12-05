# 硬件资料

以下为团队已借用的设备。系统镜像、固件、SDK 版本及联调结果以实机记录为准。

## 实机核对（2026-12-05）

- RDK X5：Ubuntu 22.04.5 LTS，系统版本 3.5.0，内核 6.1.83；ROS 2 Humble 与 TROS Humble 位于 `/opt/ros/humble`、`/opt/tros/humble`。
- Gemini 305：USB `2bc5:0840` 识别正常，UVC 彩色流可用（重插会改变节点顺序：14:47 是 `/dev/video0`，15:05 是 `/dev/video6`；GREY 节点为深度/IR）。Orbbec SDK v2.10.6 预装于 `/opt/orbbec/`，深度流待验证。相机为团队共用，使用前与队友约定时段。
- PiPER-X：尚未接入，CAN 未启用、无 USB-CAN 设备，SDK 与固件版本待核对。

详见[基础环境测试](../experiments/basic-env-check.md)。

## 地瓜机器人 RDK X5（8 GB）

主计算平台，用于相机接入、端侧推理和任务调度。

- [RDK Classroom 中文开发资料](https://d-robotics.github.io/rdk-course-demos/zh/)

## 松灵 PiPER-X 六轴机械臂

负责漏篮取放，随设备借用两指夹爪。接入前按实机型号和固件核对 SDK 兼容性，再验证状态读取与冷锅空篮取放。

- [PiPER SDK](https://github.com/agilexrobotics/piper_sdk)
- [PiPER-X 用户手册（语雀）](https://agilexsupport.yuque.com/staff-hso6mo/alxgtf/zf0ded864bbne2h1?singleDoc#)
- [ROS 1 Noetic](https://github.com/agilexrobotics/piper_ros/tree/noetic) · [ROS 2 Humble](https://github.com/agilexrobotics/piper_ros/tree/humble)

## 奥比中光 Gemini 305 双目 3D 相机

首轮可用 RGB 流识别颜色标签，深度流留作定位验证。厂商支持矩阵将 Gemini 305 列入 SDK v2。联调时核对相机固件与所用 SDK 版本。

- [厂商产品资料](https://www.orbbec.com.cn/index/Download2025/info.html?cate=121&id=1)
- [Orbbec SDK v2](https://github.com/orbbec/OrbbecSDK_v2) · [C++ API 指南](https://orbbec.github.io/docs/OrbbecSDKv2_API_User_Guide/) · [开发示例](https://github.com/orbbec/OrbbecSDK_v2/tree/main/examples)
- [Python SDK（v2-main）](https://github.com/orbbec/pyorbbecsdk/tree/v2-main) · [ROS 2（v2-main）](https://github.com/orbbec/OrbbecSDK_ROS2/tree/v2-main)

首轮将 ROS 链接作为接入参考，实际依赖随联调需求确定。
