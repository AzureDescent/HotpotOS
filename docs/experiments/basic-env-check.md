# RDK X5 基础环境与 Gemini 305 彩色出图验证

2026-12-05 14:40–15:10 在 DDC 黑客松现场（上海张江科学会堂）完成。用借用的 RDK X5 核对系统、ROS、相机与演示仓库启动链路。Gemini 305 为队友同期共用设备，本次只做单帧抓取，不长时间占用视频流。

## 设备与版本

| 项目 | 实测值 |
|---|---|
| 主控 | RDK X5 8 GB，主机名 `ubuntu`，eth0 `192.168.127.10/24` |
| 操作系统 | Ubuntu 22.04.5 LTS (Jammy)，系统版本 3.5.0，内核 6.1.83 aarch64 |
| 内存 / 存储 | 6.9 GiB 内存；根分区 29 GB，剩余 17 GB |
| 相机 | Orbbec Gemini 305，USB ID `2bc5:0840`，UVC 1.50，接在 `usb-xhci-hcd.2.auto-1.4` |
| 视频节点 | `/dev/video0`–`/dev/video9`、`/dev/media0`–`/dev/media2`，名称均为 `Orbbec Gemini 305` |
| CAN | 板载 `can0`（TCAN4X5x，SPI5）；PiPER-X 用随箱 USB-CAN 模块（candleLight `1d50:606f`）接入 `can1` |
| Orbbec SDK | `/opt/orbbec/OrbbecSDK_v2.10.6_202609291004_575347c_linux_arm64` |
| ROS 2 | `/opt/ros/humble`、`/opt/tros/humble`；`source` 后 `ros2` 位于 `/opt/ros/humble/bin/ros2` |
| Python | 3.10.12；OpenCV 4.11.0；NumPy 1.26.4 |

## 已验证

1. **网络与 SSH**：开发主机经 USB 网卡直连板卡（主机侧 `192.168.127.67`），`ssh sunrise@192.168.127.10` 免密可用。板卡默认网关 `192.168.127.1` 不通，当前无外网，部署走主机到板卡直连。
2. **Gemini 305 彩色出图**：相机重插前后 UVC 节点顺序不同。14:47 彩色流在 `/dev/video0`；14:52 相机重插后 `/dev/video0` 变为 GREY 灰度节点，彩色流移到 `/dev/video6`（首格式 YUYV，支持 640×480 / 848×480 / 848×530 / 1280×720 / 1280×800）。两次都抓到现场实拍而非黑帧；生成物存 `/tmp/`，不入库。
3. **演示仓库部署启动**：仓库打包到板卡 `~/hotpotos`，`python3 -m hotpotos.console --port 8000` 启动成功，`GET /api/status` 返回 `{"stage": "idle", "ingredient_id": null, "message": "等待开始", "remaining_seconds": null}`。
4. **ROS 2 命令可用**：`source /opt/ros/humble/setup.bash`（或 `/opt/tros/humble/setup.bash`）后 `ros2` 可执行；本次未跑节点或 launch。
5. **PiPER-X 经 USB-CAN 接入 `can1`，通信正常**：机械臂随箱 USB-CAN 模块（`1d50:606f` candleLight / gs_usb）插到 RDK X5 后出现 `can1`，`sudo ip link set can1 type can bitrate 1000000 && sudo ip link set can1 up` 后 `candump` 收到约 200 Hz 主动反馈帧（0x2A1–0x2A8、0x251–0x256）。板载 `can0`（TCAN4X5x）本次未使用。
6. **piper_sdk 可读机械臂状态**：`piper_sdk 0.6.2` + `python-can 4.6.1` 已离线装到板卡，`C_PiperInterface_V2("can1")` 读取成功：六关节均使能，关节角约 `[8.01, −0.22, 0.93, 23.16, 0, 11.71]°`，末端位姿约 `(90.9, 12.8, 167.3) mm / (−109.25, 11.07, −85.83)°`，夹爪行程 900、扭矩 0；控制模式为 `TEACHING_MODE`，做运动控制前需用 `MotionCtrl_2(ctrl_mode=0x01)` 切到 CAN 指令控制模式。

## 未验证

- **PiPER-X 运动与安全流程**：通信已通，但控制模式切换、使能/失能流程、低速关节运动、停止方式、夹爪开合、末端 TCP 与篮柄相对偏移、冷锅空篮取放均未实机验证。
- **Gemini 305 深度流**：本次只验证彩色 UVC 通路；深度/IR 节点（GREY 格式）的流用途、Orbbec SDK 示例、深度与彩色对齐、相机固件版本均未验证。相机重插会改变 `/dev/videoN` 顺序，脚本不要写死节点，应先按像素格式枚举，或接 Orbbec SDK 固定流。
- **相机占用**：相机为团队共用，测试前需和正在使用它的队友确认时段；本次只抓单帧，未长时间占流。
- **板端外网**：当前只能从开发主机直连；板端 pip / apt 安装需现场 Wi-Fi 或主机转发，未验证。
- **持续运行**：未做长时间跑流、温升和断连恢复测试。

## 复现命令

以下在仓库根目录执行。

### 相机单帧抓取

相机重插会改变节点顺序，先确认当前彩色节点。首格式为 YUYV 或 MJPG 的是彩色流，GREY 是深度或 IR：

```bash
ssh sunrise@192.168.127.10 'for n in /dev/video*; do fmt=$(v4l2-ctl -d "$n" --list-formats 2>/dev/null | grep -oE "YUYV|MJPG|GREY" | head -1); if [ -n "$fmt" ]; then echo "$n $fmt"; fi; done; true'
```

2026-12-05 15:05 实测彩色为 `/dev/video6`，同时 `/dev/video8` 也报 YUYV（未核对，可能为 IR）；`/dev/video2` 为 GREY。把下面脚本里的节点换成能稳定出彩色帧的节点：

```bash
ssh sunrise@192.168.127.10 'python3 -' <<'PY'
import cv2
cap = cv2.VideoCapture('/dev/video6', cv2.CAP_V4L2)
cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*'YUYV'))
ok, frame = cap.read()
print('ok' if ok else 'no-frame', frame.shape if ok else '')
if ok:
    cv2.imwrite('/tmp/gemini-color.jpg', frame)
cap.release()
PY
```

预期打印 `ok (480, 640, 3)`，并在板卡 `/tmp/gemini-color.jpg` 得到现场彩色画面。使用前先和正在用相机的队友确认，只抓单帧即可。

### 部署仓库并启动控制台

```bash
tar czf - --exclude=.git --exclude='__pycache__' --exclude='*.pyc' . \
  | ssh sunrise@192.168.127.10 'mkdir -p ~/hotpotos && tar xzf - -C ~/hotpotos'
ssh sunrise@192.168.127.10 'cd ~/hotpotos && (nohup python3 -m hotpotos.console --port 8000 >/tmp/hotpotos-console.log 2>&1 &)'
ssh sunrise@192.168.127.10 'curl -s http://127.0.0.1:8000/api/status'
```

预期最后一条输出控制台待机 JSON。控制台只监听板卡本机，主机浏览器通过端口转发查看：

```bash
ssh -L 8000:127.0.0.1:8000 sunrise@192.168.127.10
# 另开一个终端后打开 http://127.0.0.1:8000
```

### ROS 2 环境

```bash
ssh sunrise@192.168.127.10 'bash -lc "source /opt/ros/humble/setup.bash && ros2 pkg list > /tmp/ros2-pkgs.txt && head -5 /tmp/ros2-pkgs.txt"'
```

`ros2 pkg list` 直接接 `head` 会因管道提前关闭报 `BrokenPipeError`，先落盘再取前几行即可。

## 结论

- RDK X5 与 Gemini 305 的彩色通路可用，端侧演示具备最小运行环境。
- 下一步依次为：接入 PiPER-X 并确认 CAN 与 SDK 状态 → 冷锅空篮低速取放 → 接入扫码识别。相机共用时段需在接入识别前约定。
