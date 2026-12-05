# HotpotOS 屏幕 AprilTag 手眼标定 (`calibration/`)

使用笔记本/外接显示器全屏显示大尺寸 `tag36h11` 标定板，对 **PiPER-X + Gemini 305（腕上 Eye-in-Hand）** 进行高精度的 `T_flange_cam` 手眼标定。

## 为什么电脑屏幕比小贴纸更好？

- **刚性平面 + 零纸张翘曲**：显示器玻璃面平整，消除纸质打印不平带来的 PnP 畸变。
- **更大像素尺寸 + 多 Tag 联合求解**：默认在主屏（如 `2560x1600`，`345x215 mm`）显示 **3×2 `tag36h11` 阵列**（单个黑框约 `71 mm`，整板跨度约 `258×164 mm`），比 `23.4 mm` 贴纸大 3 倍以上；多 Tag 联合 PnP 彻底消除单方块 `IPPE_SQUARE` 平面翻转歧义。
- **独立 `tag36h11` 族**：不与锅沿/漏网业务用的 `tag25h9` 冲突，板端无需停止原有节点；本工具只读订阅 `/camera/color/image_raw`、`/camera/color/camera_info`、`/arm/flange_pose`、`/arm/joint_states` 和 `/arm/status`。

## 目录说明

- `display_target.py`：本地纯标准库（`tkinter` + `xrandr`）屏幕靶标显示程序，按整数像素块绘制并生成 `target_spec.json`。
- `tag_patterns.py`：与板端 OpenCV 4.11 一致的 `tag36h11` / `tag25h9` 位矩阵与标定板 3D 角点定义。
- `solver.py`：多 Tag PnP（`CORNER_REFINE_APRILTAG` + 0.5 px 像素中心对齐 + `IPPE`/`LM`）、离群样本剔除、`SE(3)` 非线性精修、**2D 重投影 Bundle Adjustment**、LOOCV 交叉验证与姿态多样性诊断。
- `board_calib.py` / `web_ui.html`：运行在 RDK X5 (`10.10.20.11:8780`) 的被动采集节点与网页控制台。
- `start_board_calib.sh`：一键将采集程序和 `target_spec.json` 同步到板端并启动 `8780` 端口控制台。
- `pull_result.sh`：将板端最新一次会话的 `handeye.yaml` 与 `solve_report.json` 拉回 `calibration/output/`。

## 实机标定步骤

### 1. 在电脑屏幕全屏显示 AprilTag 标定板

```bash
python3 calibration/display_target.py
```

常用选项：
- `--layout 3x2`（默认，6 个约 71 mm Tag）、`2x2`（4 个更大方形 Tag）或 `1x1`（单个超大 Tag）。
- `--monitor HDMI-0`：指定副屏显示（默认为主屏 `DP-0`）。
- `--measured-bar-mm 150.0`：画面底部会画出一条标称 `150.0 mm` 的校验刻度尺。若用实体直尺量出实际长度与 `150.0 mm` 有偏差（例如 `151.2 mm`），传入 `--measured-bar-mm 151.2` 自动修正全部物理尺寸。
- 快捷键：`F` 切换全屏，`I` 隐藏/显示文字与刻度尺，`Q`/`Esc` 退出。

> 标定过程注意事项：
> 1. 标定过程中 **电脑屏幕必须保持完全静止**，不要移动笔记本或改变屏幕开合角度；关闭自动熄屏/息屏亮度变化。
> 2. 屏幕亮度调至中等（约 50%–70%），避免高反光或白色过曝导致黑边泛白。
> 3. 确认已开启机械臂（当前板端 `/arm/status` 显示处于 `TEACHING` 示教拖拽模式，可直接手拖摆姿）。

### 2. 启动板端采集控制台（端口 8780，不干扰队友 8770/8771）

新开一个终端运行：

```bash
bash calibration/start_board_calib.sh
```

然后在浏览器打开：`http://10.10.20.11:8780`

### 3. 采集 15–25 组多视角样本

1. 拖动 PiPER-X 机械臂，让相机画面中至少看到 **2 个及以上** 完整 Tag（尽量看到 4–6 个）。
2. 每次摆姿后松手停稳约 `0.5 s`（界面顶部显示 `Motion: STEADY` 且 `Board: N tags` 变绿），按 **空格键** 或点击 **采集样本**。
3. **关键**：必须包含明显的 **俯仰（Pitch）、横滚（Roll）、偏航（Yaw）和远近（25–55 cm）** 变化，界面上的 `weakest_axis_deg` 建议达到 `>= 15°`（纯平移无法解出相机平移外参）。

### 4. 解算、核验与部署

1. 点击 **解算 Hand-Eye**，检查指标：
   - `target_spread_mean_mm` / `loocv_pos_mm`：正常应 `< 2.5 mm`（优秀 `< 1.5 mm`）
   - `loocv_rot_deg`：正常应 `< 0.8°`
   - `reproj_rmse_px`（2D BA 重投影误差）：正常应 `< 0.8 px`
2. 确认无误后：
   - 点击 **保存本地 YAML**（保存到板端会话目录）
   - 若要更新当前机器人使用的外参，点击 **覆盖部署到 HotPotter (含备份)**（自动先备份原 `~/Workspace/HotPotter/calib/config/handeye.yaml` 为 `.bak.<时间戳>`）。
   - 注意：部署新的 `handeye.yaml` 后，需重启板端 `closed_loop.launch.py`（`flange_to_camera_tf` 与 `control_node` 启动时加载该文件）才能在 MoveIt/Control 中生效。
3. 在本机拉回备份结果：

```bash
bash calibration/pull_result.sh
```

## 离线测试

- 本机纯几何与规格测试：

```bash
python3 -m unittest -v calibration/test_calibration.py
```

- 板端完整 PnP + 手眼 + Bundle Adjustment 测试（需将 `calibration/{tag_patterns,solver,test_calibration}.py` 拷至板端后用 `unittest discover` 运行）。
