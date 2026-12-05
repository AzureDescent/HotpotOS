# 文字陪聊演示验证

2026-12-05 验证 Web 控制台文字陪聊。任务由软件 mock 执行，进度查询使用与页面相同的 Task Manager 状态快照。

| 验证 | 结果 |
|---|---|
| 本地演示模式 | 推荐菜品和陪聊能返回演示回复。下单问题得到操作指引，任务仍处于空闲。检测失败后询问原因，回复包含 mock 的失败原因。 |
| 模型接口 | 用本机模拟接口检查最近对话、快照和模型回复。等待模型时仍可提交任务、查询 FSM 进度。异常回复触发演示回复。 |
| 页面交互 | 用 Node 模拟 DOM 和网络，验证快捷提问、最近对话、回复等待状态和发送失败后的草稿恢复。原选菜面板的交互回归通过。 |
| 板端演示 | RDK X5 运行控制台和 mock Task Manager，开发机用 llama.cpp b6900 运行 Qwen2.5 1.5B Q4_K_M。经 SSH 把 Web 转到开发机的 8001，并反向转发模型端口。实际提交一轮肥牛任务，查询到检测中和完成状态，普通聊天收到真实的 Qwen 中文回复。 |

本机 Ollama 安装缺少推理运行时。本轮把经过 SHA-256 校验的官方 GGUF 交给 llama.cpp 运行。 [Qwen 官方文件](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/blob/main/qwen2.5-1.5b-instruct-q4_k_m.gguf)

启动方式和模型配置见 [文字陪聊](../development/basket-demo.md#文字陪聊)。
