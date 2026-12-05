# 多食材计时控制台验证

2026-12-06 在开发机验证多食材规划，使用软件 mock 及 ROS 2 Humble 容器。演示菜单的 tag ID 与默认时间仅供模拟。

| 验证 | 结果 |
|---|---|
| 任务状态和规划 | 15 个单元测试通过。覆盖单臂顺序提交、计时并行、任务终态去重、失败暂停及输入校验。 |
| 桌面与手机 | Chromium 通过 1440 × 1080 和 390 × 844 验证。三道菜能选入同一轮，可更换顺序、修改秒数、取消确认、查看计时和在刷新后恢复计划。陪聊入口能读取任务状态。 |
| 两个 ROS 2 节点 | 在独立 ROS 域中按计划顺序提交两道菜，两道菜回位后各自倒计时。 |
| 本地故障 | 第一项检测失败后，第二项保持待下锅。点击取消只跳过待下锅的项目。 |

实机的食材标签、计时参数和冷锅空篮流程待现场验证。 [菜单配置与启动方法](../development/basket-demo.md)

## 主视觉

大会标识沿用团队提供的 DDC2026 素材，放在 `hotpotos/web/ddc2026.svg`。火锅主图用内置 imagegen 生成，WebP 资产放在 `hotpotos/web/hotpot-hero.webp`。

```text
Use case: photorealistic-natural. Website dashboard hero photograph for HotpotOS, landscape 3:2. A real brushed stainless steel Chinese hot pot seen from a high three-quarter overhead angle, with deep red chili broth and clear mushroom broth in its yin-yang divider, gentle wisps of steam and a few red chilis, a restrained side plate of rolled beef in the far upper-right. Sophisticated culinary editorial photography, near-black charcoal table, bright vermilion orange rim lighting subtly reflecting off the steel, natural food texture. Place the full pot right of center, with very dark clean negative space across the left third for type that will be added by HTML. Dark, cinematic, focused, sharp food detail. Photo only. No lettering, typography, marks, UI, watermark, people, or hands.
```
