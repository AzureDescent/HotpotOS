const form = document.querySelector("#order");
const ingredient = document.querySelector("#ingredient");
const start = document.querySelector("#start");
const retry = document.querySelector("#retry");
const status = document.querySelector("#status");
const mode = document.querySelector("#mode");
const connection = document.querySelector("#connection");
const currentIngredient = document.querySelector("#current-ingredient");
const stage = document.querySelector("#stage");
const progress = document.querySelector("#progress");
const taskMessage = document.querySelector("#task-message");
const taskId = document.querySelector("#task-id");
const error = document.querySelector("#error");

const ingredients = new Map();
const stageLabels = {
  DETECT: "检测",
  MOVE_TO_FOOD: "移向食材",
  GRAB: "夹取",
  MOVE_TO_POT: "移向锅位",
  RELEASE: "释放",
  RETURN: "回位",
};
const subStageLabels = {
  look_at_pot: "观察锅位",
  look_at_food: "观察食材",
  return_from_detection: "结束观测并回位",
  retreat: "撤离锅位",
  go_home: "回零位",
};
const statusLabels = {
  idle: "请选择食材",
  submitted: "等待受理",
  unconfirmed: "受理待确认",
  accepted: "已受理",
  running: "执行中",
  succeeded: "任务成功",
  failed: "任务失败",
  rejected: "任务未受理",
};
const activeStatuses = new Set(["submitted", "unconfirmed", "accepted", "running"]);
const modeLabels = {mock: "模拟模式", "ros-mock": "ROS 2 模拟模式", ros: "ROS 2 实机模式"};

let state = {status: "idle"};
let connected = false;
let managerReady = false;
let menuLoaded = false;
let submitting = false;
let pendingRequest = null;
let revision = 0;

function show(element, message) {
  if (element.textContent !== message) element.textContent = message;
  element.hidden = !message;
}

function retryRequest() {
  if (state.status === "unconfirmed") {
    return {task_id: state.task_id, food_tag_id: state.food_tag_id};
  }
  return activeStatuses.has(state.status) ? null : pendingRequest;
}

function updateControls() {
  const ready = connected && managerReady && menuLoaded && !submitting;
  const canRetry = Boolean(retryRequest());
  ingredient.disabled = !ready || activeStatuses.has(state.status) || canRetry;
  start.disabled = ingredient.disabled || !ingredient.value;
  retry.hidden = !canRetry;
  retry.disabled = !ready;
  show(connection, connected
    ? (managerReady ? "" : "等待 Task Manager 连接")
    : "等待 Web 后端连接");
}

function renderStatus(result) {
  state = result;
  if (pendingRequest && pendingRequest.task_id === state.task_id) {
    pendingRequest = null;
    show(error, "");
  }
  const item = ingredients.get(state.food_tag_id);
  show(currentIngredient, item?.name ?? "");
  show(status, pendingRequest && !activeStatuses.has(state.status)
    ? "受理待确认"
    : (statusLabels[state.status] ?? state.status));
  status.dataset.status = state.status;

  const labels = [state.fsm, stageLabels[state.stage] ?? state.stage,
    subStageLabels[state.sub_stage] ?? state.sub_stage];
  show(stage, labels.filter(Boolean).join(" / "));
  const step = Object.keys(stageLabels).indexOf(state.stage);
  progress.hidden = step < 0;
  if (!progress.hidden) progress.value = state.status === "succeeded" ? progress.max : step;
  show(taskMessage, [state.message, state.error_code].filter(Boolean).join(" · "));
  show(taskId, state.task_id ? `任务 ID ${state.task_id}` : "");
  updateControls();
}

async function loadMenu() {
  const response = await fetch("/api/ingredients", {signal: AbortSignal.timeout(5000)});
  if (!response.ok) throw new Error("menu unavailable");
  for (const item of await response.json()) {
    ingredients.set(item.food_tag_id, item);
    ingredient.add(new Option(item.name, item.food_tag_id));
  }
  menuLoaded = true;
}

async function poll() {
  const requestRevision = revision;
  try {
    if (!menuLoaded) await loadMenu();
    const response = await fetch("/api/status", {signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error("status unavailable");
    const result = await response.json();
    if (requestRevision === revision && !submitting) {
      connected = true;
      managerReady = result.manager_ready;
      show(mode, modeLabels[result.mode] ?? "");
      renderStatus(result);
    }
  } catch {
    if (requestRevision === revision && !submitting) {
      connected = false;
      updateControls();
    }
  } finally {
    window.setTimeout(poll, 300);
  }
}

async function sendTask(request) {
  submitting = true;
  revision += 1;
  show(error, "");
  updateControls();
  try {
    const response = await fetch("/api/start", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(request),
      signal: AbortSignal.timeout(5000),
    });
    const result = await response.json();
    if (response.ok) {
      pendingRequest = null;
      renderStatus(result);
    } else {
      show(error, result.message);
    }
  } catch {
    pendingRequest = request;
    connected = false;
    renderStatus(state);
    show(error, "未收到提交回执，请等待连接恢复");
  } finally {
    submitting = false;
    updateControls();
  }
}

ingredient.addEventListener("change", () => {
  show(error, "");
  updateControls();
});

form.addEventListener("submit", (event) => {
  event.preventDefault();
  if (start.disabled) return;
  const item = ingredients.get(Number(ingredient.value));
  if (!item || !window.confirm(`确认提交「${item.name}」？`)) return;
  sendTask({task_id: window.crypto.randomUUID(), food_tag_id: item.food_tag_id});
});

retry.addEventListener("click", () => {
  const request = retryRequest();
  if (request && !retry.disabled) sendTask(request);
});

poll();
