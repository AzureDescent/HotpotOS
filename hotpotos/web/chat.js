const chatForm = document.querySelector("#chat-form");
const chatInput = document.querySelector("#chat-input");
const chatSend = document.querySelector("#chat-send");
const chatLog = document.querySelector("#chat-log");
const chatMode = document.querySelector("#chat-mode");
const chatPending = document.querySelector("#chat-pending");
const chatError = document.querySelector("#chat-error");
const chatPrompts = document.querySelectorAll(".chat-prompts button:not(#chat-nudge)");
const chatFoodPrompt = document.querySelector("#chat-food-prompt");
const chatNudge = document.querySelector("#chat-nudge");
const personaButtons = document.querySelectorAll(".persona-btn");
const personaHint = document.querySelector("#chat-persona-hint");

const PERSONA_STORAGE_KEY = "hotpotos.chatPersona.v2";
const IDLE_INTERVAL_MS = 18000;
const MIN_PROACTIVE_GAP_MS = 3500;

const chatSources = {
  task: "任务状态",
  guide: "操作指引",
  demo: "演示回复",
  fallback: "模型暂不可用 · 演示回复",
  proactive: "话痨模式 · 主动分享",
  "proactive-model": "话痨模式 · 模型主动分享",
};

const personaDescriptions = {
  quiet: "普通模式：你问我答，保持安静不主动插话。",
  talkative: "话痨模式：会自动结合菜单、下锅阶段与倒计时主动安利吃法、蘸料与出锅提醒。",
};

let chatHistory = [];
let chatBusy = false;
let proactiveBusy = false;
let backendMode = "demo";
let persona = loadSavedPersona();
let latestDetail = null;
let lastActivityAt = Date.now();
let lastProactiveAt = 0;
let idleTimer = null;

const seenEvents = new Set();
const seenDraftFoods = new Set();
const recentProactive = [];

function loadSavedPersona() {
  try {
    const saved = window.localStorage.getItem(PERSONA_STORAGE_KEY);
    return saved === "quiet" ? "quiet" : "talkative";
  } catch {
    return "talkative";
  }
}

function savePersona(next) {
  try {
    window.localStorage.setItem(PERSONA_STORAGE_KEY, next);
  } catch {
    // Ignore storage unavailability in private/restricted views.
  }
}

function appendChat(role, content, source) {
  const line = document.createElement("p");
  const isProactive = source === "proactive" || source === "proactive-model";
  line.className = `chat-line ${role}${isProactive ? " proactive" : ""}`;
  line.textContent = content;
  if (chatSources[source]) {
    const label = document.createElement("span");
    label.className = "chat-source";
    label.textContent = chatSources[source];
    line.append(label);
  }
  chatLog.append(line);
  chatLog.scrollTop = chatLog.scrollHeight;
  lastActivityAt = Date.now();
  return line;
}

function setChatBusy(busy) {
  chatBusy = busy;
  chatSend.disabled = busy;
  for (const prompt of chatPrompts) prompt.disabled = busy;
  if (chatNudge) chatNudge.disabled = busy || proactiveBusy;
  chatPending.hidden = !busy;
}

function updatePersonaUI() {
  for (const button of personaButtons) {
    const active = button.dataset.persona === persona;
    button.setAttribute("aria-checked", String(active));
  }
  if (personaHint) {
    personaHint.textContent = personaDescriptions[persona];
  }
  if (chatNudge) {
    chatNudge.hidden = persona !== "talkative";
  }
  if (chatInput) {
    chatInput.placeholder = persona === "talkative"
      ? "随便聊聊吃法、蘸料或任务进度…"
      : "聊点什么？";
  }
  updateModeBadge();
}

function updateModeBadge() {
  const base = backendMode === "model" ? "模型陪聊" : "演示陪聊";
  chatMode.textContent = persona === "talkative" ? `${base} · 话痨模式` : `${base} · 普通模式`;
  chatMode.hidden = false;
}

function currentFoodName(detail = latestDetail) {
  if (!detail) return "";
  const {state, ingredients = [], draft = []} = detail;
  const byTag = new Map(ingredients.map(item => [item.food_tag_id, item.name]));
  if (state?.food_tag_id !== undefined && byTag.has(state.food_tag_id)) {
    return byTag.get(state.food_tag_id);
  }
  const activeItem = state?.plan?.items?.find(item => ["running", "timing", "ready"].includes(item.status));
  if (activeItem && byTag.has(activeItem.food_tag_id)) {
    return byTag.get(activeItem.food_tag_id);
  }
  if (draft.length > 0 && draft[draft.length - 1].name) {
    return draft[draft.length - 1].name;
  }
  return ingredients[0]?.name ?? "";
}

async function triggerProactive(trigger, {foodName = "", stage = "", remainingSeconds = null, force = false} = {}) {
  if (persona !== "talkative" || chatBusy || proactiveBusy) return;
  const now = Date.now();
  if (!force && now - lastProactiveAt < MIN_PROACTIVE_GAP_MS) return;

  proactiveBusy = true;
  if (chatNudge) chatNudge.disabled = true;
  try {
    const payload = {
      trigger,
      food_name: foodName || currentFoodName(),
      recent_replies: recentProactive.slice(-8),
    };
    if (stage) payload.stage = stage;
    if (Number.isInteger(remainingSeconds)) payload.remaining_seconds = remainingSeconds;

    const response = await fetch("/api/chat/proactive", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(16000),
    });
    if (!response.ok) return;
    const result = await response.json();
    if (!result.reply) return;

    appendChat("assistant", result.reply, result.source || "proactive");
    lastProactiveAt = Date.now();
    recentProactive.push(result.reply);
    if (recentProactive.length > 10) recentProactive.shift();
  } catch {
    // Proactive chatter is best-effort and never blocks task control.
  } finally {
    proactiveBusy = false;
    if (chatNudge) chatNudge.disabled = chatBusy;
  }
}

function scheduleIdleChatter() {
  if (idleTimer !== null) {
    window.clearInterval(idleTimer);
    idleTimer = null;
  }
  if (persona !== "talkative") return;
  idleTimer = window.setInterval(() => {
    if (document.hidden || persona !== "talkative" || chatBusy || proactiveBusy) return;
    if (Date.now() - lastActivityAt >= IDLE_INTERVAL_MS) {
      triggerProactive("idle");
    }
  }, 4000);
}

function setPersona(next, {announce = true} = {}) {
  if (next !== "quiet" && next !== "talkative") return;
  const changed = next !== persona;
  persona = next;
  savePersona(next);
  updatePersonaUI();
  scheduleIdleChatter();
  if (changed && announce) {
    if (next === "talkative") {
      triggerProactive("enter", {force: true});
    } else {
      appendChat("assistant", "已切回普通模式，有需要随时叫我。");
    }
  }
}

function handleStateUpdate(detail) {
  latestDetail = detail;
  if (!detail) return;
  const {state, ingredients = [], draft = []} = detail;
  if (chatFoodPrompt) {
    const focusName = currentFoodName(detail) || ingredients[0]?.name || "肥牛卷";
    chatFoodPrompt.textContent = `${focusName}怎么吃？`;
  }
  const byTag = new Map(ingredients.map(item => [item.food_tag_id, item.name]));

  // Track seen state keys even in quiet mode so toggling later doesn't replay old events.
  for (const item of draft) {
    if (item.name && !seenDraftFoods.has(item.name)) {
      seenDraftFoods.add(item.name);
      if (persona === "talkative") {
        triggerProactive("draft", {foodName: item.name});
      }
    }
  }

  if (state?.task_id && state.stage && ["GRAB", "MOVE_TO_POT", "RETURN"].includes(state.stage)) {
    const key = `stage:${state.task_id}:${state.stage}`;
    if (!seenEvents.has(key)) {
      seenEvents.add(key);
      if (persona === "talkative") {
        triggerProactive("stage", {
          foodName: byTag.get(state.food_tag_id) ?? "",
          stage: state.stage,
        });
      }
    }
  }

  if (state?.task_id && ["failed", "rejected"].includes(state.status)) {
    const key = `failed:${state.task_id}:${state.status}`;
    if (!seenEvents.has(key)) {
      seenEvents.add(key);
      if (persona === "talkative") {
        triggerProactive("failed", {foodName: byTag.get(state.food_tag_id) ?? ""});
      }
    }
  }

  for (const item of state?.plan?.items ?? []) {
    if (item.status === "ready") {
      const key = `ready:${item.task_id}`;
      if (!seenEvents.has(key)) {
        seenEvents.add(key);
        if (persona === "talkative") {
          triggerProactive("ready", {foodName: byTag.get(item.food_tag_id) ?? ""});
        }
      }
    }
  }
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
      body: JSON.stringify({message, history: chatHistory, persona}),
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
if (chatNudge) {
  chatNudge.addEventListener("click", () => triggerProactive("nudge", {force: true}));
}
for (const button of personaButtons) {
  button.addEventListener("click", () => setPersona(button.dataset.persona));
}
window.addEventListener("hotpotos:state", event => handleStateUpdate(event.detail));

async function loadChatMode() {
  try {
    const response = await fetch("/api/chat", {signal: AbortSignal.timeout(5000)});
    if (!response.ok) return;
    const {mode} = await response.json();
    backendMode = mode === "model" ? "model" : "demo";
    updateModeBadge();
  } catch {
    // Sending a message independently retries the connection.
  }
}

updatePersonaUI();
scheduleIdleChatter();
if (persona === "talkative") {
  window.setTimeout(() => triggerProactive("enter", {force: true}), 800);
}
loadChatMode();
