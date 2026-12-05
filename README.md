# HotpotOS（涮搭子）

> **DDC2026 · 12号队伍 · 云汉龙队 出品**

[接手手册](docs/接手手册.md) · [调试页面](docs/调试页面.md) · [锅沿验证](docs/锅沿验证.md)

HotpotOS 是为 2026 年 12 月 5–7 日地瓜机器人黑客松开发的智能火锅搭子。项目使用 RDK X5（8 GB）、PiPER-X 六轴机械臂和 Gemini 305 双目 3D 相机，计划通过标准化漏篮、固定工位和易抓取结构降低感知与操作难度。

## 首个演示目标

在固定工位扫描食材二维码，由操作者确认后取篮、下锅，到时取出，并显示完成状态。

## 当前进度

三件设备已借用。2026-12-05 已在现场验证 RDK X5 基础环境与 Gemini 305 彩色出图，演示控制台可在板端启动；PiPER-X 机械臂尚未接入，实机取放流程待验证。优先用冷锅和空篮验证取放路径与重复性，再接入识别和计时，最后验证热锅演示。厂商手册与 SDK 链接见 [硬件资料](docs/hardware/)，验证记录见[基础环境测试](docs/experiments/basic-env-check.md)。

闭环稳定后，可逐步探索视觉反馈、异常恢复、多食材并行调度、自助区取菜，以及语音、LLM 对话和多人点菜。

项目资料见[文档索引](docs/)、[单篮调度与模拟控制台](docs/development/basket-demo.md)、[仿真环境配置指南](docs/development/arm-simulation.md)和[赛前计划](docs/development/pre-hackathon.md)。
