const form = document.querySelector("#order");
const ingredient = document.querySelector("#ingredient");
const start = document.querySelector("#start");
const status = document.querySelector("#status");
const currentIngredient = document.querySelector("#current-ingredient");
const countdown = document.querySelector("#countdown");
const progress = document.querySelector("#progress");
const error = document.querySelector("#error");
const activeStages = new Set(["placing", "cooking", "retrieving"]);
const ingredients = new Map();
const stageLabels = {
  idle: "选好食材就可以开始",
  placing: "正在下锅",
  cooking: "正在涮煮",
  retrieving: "正在捞出",
  completed: "已捞出，可以开吃",
};

let busy = false;
let submitting = false;
let connected = false;
let menuLoaded = false;
let revision = 0;

function updateControls() {
  ingredient.disabled = !connected || !menuLoaded || busy || submitting;
  start.disabled = ingredient.disabled || !ingredient.value;
}

function renderStatus(state) {
  busy = activeStages.has(state.stage);
  if (busy && menuLoaded) ingredient.value = state.ingredient_id;
  const item = ingredients.get(state.ingredient_id);
  currentIngredient.hidden = !item;
  currentIngredient.textContent = item?.name ?? "";
  const label = stageLabels[state.stage] ?? state.message;
  if (status.textContent !== label) status.textContent = label;
  status.dataset.stage = state.stage;
  const remaining = state.remaining_seconds;
  countdown.textContent = remaining === null
    ? "—"
    : `${String(Math.floor(remaining / 60)).padStart(2, "0")}:${String(remaining % 60).padStart(2, "0")}`;
  progress.hidden = remaining === null || !item?.seconds;
  if (!progress.hidden) {
    progress.max = item.seconds;
    progress.value = item.seconds - remaining;
  }
  updateControls();
}

function showError(message) {
  error.textContent = message;
  error.hidden = !message;
}

async function loadMenu() {
  const response = await fetch("/api/ingredients");
  if (!response.ok) throw new Error("menu unavailable");
  for (const item of await response.json()) {
    ingredients.set(item.id, item);
    ingredient.add(new Option(`${item.name} · 模拟 ${item.seconds} 秒`, item.id));
  }
  menuLoaded = true;
}

async function poll() {
  const requestRevision = revision;
  try {
    if (!menuLoaded) await loadMenu();
    const response = await fetch("/api/status");
    if (!response.ok) throw new Error("status unavailable");
    const state = await response.json();
    if (requestRevision === revision && !submitting) {
      connected = true;
      renderStatus(state);
    }
  } catch {
    if (requestRevision === revision && !submitting) {
      connected = false;
      status.textContent = "连接中断";
      delete status.dataset.stage;
      countdown.textContent = "—";
      progress.hidden = true;
      updateControls();
    }
  } finally {
    window.setTimeout(poll, 250);
  }
}

ingredient.addEventListener("change", () => {
  showError("");
  updateControls();
});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (start.disabled) return;
  submitting = true;
  revision += 1;
  updateControls();
  showError("");
  try {
    const response = await fetch("/api/start", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({ingredient_id: ingredient.value}),
    });
    const result = await response.json();
    if (response.ok) {
      renderStatus(result);
    } else {
      if (response.status === 409) busy = true;
      showError(result.message);
    }
  } catch {
    connected = false;
    showError("启动请求未确认，请等待状态恢复");
  } finally {
    submitting = false;
    updateControls();
  }
});

poll();
