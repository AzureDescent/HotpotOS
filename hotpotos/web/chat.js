const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatSend = document.querySelector("#chat-send");
const chatLog = document.querySelector("#chat-log");
const chatMode = document.querySelector("#chat-mode");
const chatPending = document.querySelector("#chat-pending");
const chatError = document.querySelector("#chat-error");
const chatPrompts = document.querySelectorAll(".chat-prompts button");
const chatSources = {
  task: "任务状态", guide: "操作指引", demo: "演示回复", fallback: "模型暂不可用 · 演示回复",
};

let chatHistory = [];
let chatBusy = false;

function appendChat(role, content, source) {
  const line = document.createElement("p");
  line.className = `chat-line ${role}`;
  line.textContent = content;
  if (chatSources[source]) {
    const label = document.createElement("span");
    label.className = "chat-source";
    label.textContent = chatSources[source];
    line.append(label);
  }
  chatLog.append(line);
  chatLog.scrollTop = chatLog.scrollHeight;
  return line;
}

function setChatBusy(busy) {
  chatBusy = busy;
  chatSend.disabled = busy;
  for (const prompt of chatPrompts) prompt.disabled = busy;
  chatPending.hidden = !busy;
}

async function sendChat(text) {
  const message = text.trim();
  if (chatBusy || !message) return;
  const fromInput = chatInput.value.trim() === message;
  if (fromInput) chatInput.value = "";
  chatError.hidden = true;
  const question = appendChat("user", message);
  setChatBusy(true);
  try {
    const response = await fetch("/api/chat", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({message, history: chatHistory}),
      signal: AbortSignal.timeout(19000),
    });
    const result = await response.json();
    if (!response.ok) throw new Error(result.message || "陪聊暂时不可用");
    appendChat("assistant", result.reply, result.source);
    chatHistory = [...chatHistory,
      {role: "user", content: message}, {role: "assistant", content: result.reply},
    ].slice(-8);
  } catch (error) {
    question.remove();
    if (fromInput && !chatInput.value) chatInput.value = message;
    chatError.textContent = error.message === "请输入 1–300 个字符"
      ? error.message : "消息暂未送达，请重试。";
    chatError.hidden = false;
  } finally {
    setChatBusy(false);
  }
}

chatForm.addEventListener("submit", event => {
  event.preventDefault();
  sendChat(chatInput.value);
});
for (const prompt of chatPrompts) {
  prompt.addEventListener("click", () => sendChat(prompt.textContent));
}

async function loadChatMode() {
  try {
    const response = await fetch("/api/chat", {signal: AbortSignal.timeout(5000)});
    if (!response.ok) return;
    const {mode} = await response.json();
    chatMode.textContent = mode === "model" ? "模型陪聊" : "演示陪聊";
    chatMode.hidden = false;
  } catch {
    // Sending a message independently retries the connection.
  }
}

loadChatMode();
