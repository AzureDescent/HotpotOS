const byId = id => document.getElementById(id);
function makeId() {
  if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
    return globalThis.crypto.randomUUID();
  }
  const bytes = new Uint8Array(16);
  if (globalThis.crypto && typeof globalThis.crypto.getRandomValues === "function") {
    globalThis.crypto.getRandomValues(bytes);
  } else {
    for (let i = 0; i < 16; i += 1) bytes[i] = Math.floor(Math.random() * 256);
  }
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = Array.from(bytes, b => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}
const order = byId("order");
const start = byId("start");
const retry = byId("retry");
const cancelPending = byId("cancel-pending");
const dialog = byId("confirm-plan");
const error = byId("error");
const menuItems = byId("menu-items");
const planDraft = byId("plan-draft");
const planLive = byId("plan-live");
const toggleMenuConfig = byId("toggle-menu-config");
const menuConfigPanel = byId("menu-config-panel");
const menuConfigRows = byId("menu-config-rows");
const menuConfigMsg = byId("menu-config-msg");
const menuPotNote = byId("menu-pot-note");
const addMenuRowBtn = byId("add-menu-row");
const defaultMenuConfigBtn = byId("default-menu-config");
const resetMenuConfigBtn = byId("reset-menu-config");
const collapseMenuConfigBtn = byId("collapse-menu-config");
const saveMenuConfigBtn = byId("save-menu-config");
const soundToggleBtn = byId("sound-toggle");
const clearFinishedBtn = byId("clear-finished");
const resetPlanBtn = byId("reset-plan");
const forceRefreshBtn = byId("force-refresh");
const monitorPanel = document.querySelector(".monitor");
const twinGl = byId("twin-gl");
const twinHud = byId("twin-hud");
const twinSourceBadge = byId("twin-source-badge");
const twinCamBadge = byId("twin-cam-badge");
const twinTagChips = byId("twin-tag-chips");
const twinTcpReadout = byId("twin-tcp-readout");
const twinJointsEl = byId("twin-joints");
const twinExpandBtn = byId("twin-expand");
const twinViewBtns = document.querySelectorAll(".twin-view-btn[data-view]");
const twinViewer = (twinGl && twinHud && typeof window.createArmDigitalTwin === "function")
  ? window.createArmDigitalTwin({glCanvas: twinGl, hudCanvas: twinHud})
  : null;

const ingredients = new Map();
const menuButtons = new Map();
const dishIcons = new Map([["鱼丸", "🍢"], ["土豆块", "🥔"], ["玉米段", "🌽"]]);
const draft = [];
const stageLabels = {
  DETECT: "检测", MOVE_TO_FOOD: "移向食材", GRAB: "夹取",
  MOVE_TO_POT: "移向锅位", RELEASE: "释放", RETURN: "回位",
  OPEN_GRIPPER: "张开夹爪", MOVE_TO_POT_FOOD: "移向锅内滤网", LIFT_FROM_POT: "抬离锅口", MOVE_TO_SERVE: "移向出菜位",
};
const subStageLabels = {
  look_at_pot: "观察锅位", look_at_food: "观察食材", return_from_detection: "结束观测并回位",
  retrieve_view_1: "观察锅内 (视角1)", retrieve_view_2: "观察锅内 (视角2)",
  drip: "锅口沥汤", retreat: "撤离锅位", go_home: "回零位",
};
const PLACE_STAGES = ["DETECT", "MOVE_TO_FOOD", "GRAB", "MOVE_TO_POT", "RELEASE", "RETURN"];
const RETRIEVE_STAGES = [
  "DETECT", "OPEN_GRIPPER", "MOVE_TO_POT_FOOD", "GRAB",
  "LIFT_FROM_POT", "MOVE_TO_SERVE", "RELEASE", "RETURN",
];
const SUB_STAGE_FRACTIONS = {
  look_at_pot: 0.2,
  look_at_food: 0.55,
  retrieve_view_1: 0.25,
  retrieve_view_2: 0.55,
  return_from_detection: 0.85,
  drip: 0.65,
  retreat: 0.35,
  go_home: 0.75,
};
const statusLabels = {
  idle: "等待选菜", submitted: "等待受理", unconfirmed: "受理待确认", accepted: "已受理",
  running: "执行中", succeeded: "回位完成", failed: "任务失败", rejected: "任务未受理",
  queued: "待下锅", timing: "计时中", ready: "计时到点", retrieved: "已取出", skipped: "已取消",
};
const activeStatuses = new Set(["submitted", "unconfirmed", "accepted", "running"]);
const armBusyStatuses = new Set(["queued", "submitted", "unconfirmed", "accepted", "running"]);
const inPotStatuses = new Set(["queued", "submitted", "unconfirmed", "accepted", "running", "timing", "ready"]);
const modeLabels = {mock: "模拟模式", "ros-mock": "ROS 2 模拟模式", ros: "ROS 2 实机模式"};

const SOUND_STORAGE_KEY = "hotpotos.soundEnabled";

let state = {status: "idle", plan: null};
let connected = false;
let sending = false;
let pendingPlan = null;
let menuLoaded = false;
let potTagId = null;
let defaultMenuItems = [
  {food_tag_id: 3, name: "肥牛卷", cook_seconds: 20},
  {food_tag_id: 1, name: "鱼丸", cook_seconds: 30},
];
let savingMenu = false;
let renderedPlan;
let revision = 0;
let retrievingTag = null;
let retrievingUntil = 0;
let noticeStickyText = "";
let noticeStickyUntil = 0;
let soundEnabled = loadSoundPref();
let audioCtx = null;
const readySince = new Map();
const chimedReadyIds = new Set();

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function show(node, message) {
  if (node.textContent !== message) node.textContent = message;
  node.hidden = !message;
}

function loadSoundPref() {
  try {
    return window.localStorage.getItem(SOUND_STORAGE_KEY) !== "false";
  } catch {
    return true;
  }
}

function unlockAudio() {
  if (!soundEnabled) return;
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return;
  if (!audioCtx) audioCtx = new Ctx();
  if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
}

function playReadyChime() {
  if (!soundEnabled) return;
  const Ctx = window.AudioContext || window.webkitAudioContext;
  if (!Ctx) return;
  try {
    if (!audioCtx) audioCtx = new Ctx();
    if (audioCtx.state === "suspended") audioCtx.resume().catch(() => {});
    const now = audioCtx.currentTime;
    for (const [offset, freq] of [[0, 1046.5], [0.14, 1318.5]]) {
      const osc = audioCtx.createOscillator();
      const gain = audioCtx.createGain();
      osc.type = "sine";
      osc.frequency.setValueAtTime(freq, now + offset);
      gain.gain.setValueAtTime(0.0001, now + offset);
      gain.gain.exponentialRampToValueAtTime(0.08, now + offset + 0.02);
      gain.gain.exponentialRampToValueAtTime(0.0001, now + offset + 0.32);
      osc.connect(gain).connect(audioCtx.destination);
      osc.start(now + offset);
      osc.stop(now + offset + 0.34);
    }
  } catch {
    // Ignore audio blocked errors cleanly.
  }
}

function updateSoundButton() {
  if (!soundToggleBtn) return;
  soundToggleBtn.setAttribute("aria-pressed", String(soundEnabled));
  soundToggleBtn.textContent = soundEnabled ? "提示音：开" : "提示音：关";
}

function setStickyNotice(message, ms = 2600) {
  noticeStickyText = message;
  noticeStickyUntil = Date.now() + ms;
  show(byId("plan-notice"), message);
}

function formatTime(seconds) {
  const minutes = String(Math.floor(seconds / 60)).padStart(2, "0");
  return `${minutes}:${String(seconds % 60).padStart(2, "0")}`;
}

function foodName(tag) {
  return ingredients.get(tag)?.name ?? `食材 ${tag}`;
}

function validDraft() {
  return draft.length > 0 && draft.every(({cook_seconds}) =>
    Number.isInteger(cook_seconds) && cook_seconds >= 1 && cook_seconds <= 3600);
}

function updateControls() {
  const armBusy = activeStatuses.has(state.status)
    || Boolean(state.plan?.items.some(item => armBusyStatuses.has(item.status)));
  const editable = !armBusy && !sending && !pendingPlan;
  const canSend = connected && state.manager_ready && !sending;
  const inPotTags = new Set(
    (state.plan?.items ?? [])
      .filter(item => inPotStatuses.has(item.status))
      .map(item => item.food_tag_id),
  );
  for (const [tag, button] of menuButtons) {
    const inPot = inPotTags.has(tag);
    const selected = draft.some(item => item.food_tag_id === tag);
    button.disabled = !editable || inPot;
    button.setAttribute("aria-pressed", String(selected));
    button.dataset.inPot = String(inPot);
    button.querySelector(".dish-add").textContent = inPot ? "锅" : (selected ? "✓" : "+");
  }
  for (const field of planDraft.querySelectorAll("button, input")) {
    field.disabled = !editable || field.dataset.unavailable === "true";
  }
  const canRetry = Boolean(pendingPlan) || state.status === "unconfirmed";
  retry.hidden = !canRetry;
  retry.textContent = pendingPlan ? "重试提交计划" : "重试当前任务";
  retry.disabled = !canSend;
  start.hidden = Boolean(canRetry || armBusy);
  start.disabled = !canSend || !editable || !validDraft();
  cancelPending.hidden = !state.plan?.items.some(item => item.status === "queued");
  cancelPending.disabled = !connected || sending;
  show(byId("connection"), connected
    ? (state.manager_ready ? "" : "等待 Task Manager")
    : "等待 Web 后端");
  byId("connection-dot").dataset.online = String(Boolean(connected && state.manager_ready));
}

function renderTask() {
  show(byId("mode"), modeLabels[state.mode] ?? "等待连接");
  show(byId("current-ingredient"), state.food_tag_id === undefined ? "" : foodName(state.food_tag_id));
  const status = byId("status");
  show(status, statusLabels[state.status] ?? state.status);
  status.dataset.status = state.status;
  if (monitorPanel) {
    monitorPanel.dataset.busy = String(activeStatuses.has(state.status));
  }
  const sequence = state.fsm === "retrieve_planner" ? RETRIEVE_STAGES : PLACE_STAGES;
  const step = sequence.indexOf(state.stage);
  const progress = byId("progress");
  progress.hidden = step < 0;
  let stepLabel = "";
  if (step >= 0) {
    progress.max = sequence.length;
    if (state.status === "succeeded") {
      progress.value = sequence.length;
      stepLabel = `${sequence.length}/${sequence.length}`;
    } else {
      const subFrac = SUB_STAGE_FRACTIONS[state.sub_stage] ?? 0.5;
      progress.value = Math.min(sequence.length, step + subFrac);
      stepLabel = `${step + 1}/${sequence.length}`;
    }
  }
  show(byId("stage"), [
    stepLabel ? `步骤 ${stepLabel}` : "",
    stageLabels[state.stage] ?? state.stage,
    subStageLabels[state.sub_stage] ?? state.sub_stage,
  ].filter(Boolean).join(" · "));
  show(byId("task-message"), [state.message, state.error_code].filter(Boolean).join(" · "));
  byId("task-detail").hidden = !state.task_id;
  show(byId("task-id"), state.task_id ? `任务 ID ${state.task_id}` : "");
  twinViewer?.setTaskState(state);
}

function planRow(item, index) {
  const row = element("li", "plan-row");
  const body = element("div", "plan-row-body");
  const side = element("div", "plan-row-side");
  const title = element("strong", "", foodName(item.food_tag_id));
  title.append(element("span", "plan-tag-badge", `Tag ${item.food_tag_id}`));
  body.append(title);
  row.append(element("span", "plan-index", String(index + 1).padStart(2, "0")), body, side);
  return {row, body, side};
}

function currentRetrievingTag(plan, armBusy) {
  if (state.fsm === "retrieve_planner" && activeStatuses.has(state.status) && state.food_tag_id !== undefined) {
    retrievingTag = state.food_tag_id;
    retrievingUntil = Date.now() + 2000;
    return state.food_tag_id;
  }
  if (retrievingTag !== null && Date.now() < retrievingUntil && !armBusy) {
    const stillInPot = plan?.items.some(it => it.food_tag_id === retrievingTag && ["timing", "ready"].includes(it.status));
    if (stillInPot) return retrievingTag;
  }
  if (!armBusy && Date.now() >= retrievingUntil) retrievingTag = null;
  return null;
}

function updateOvertimeLabels() {
  const now = Date.now();
  for (const el of planLive.querySelectorAll(".plan-overtime[data-tid]")) {
    const startMs = readySince.get(el.dataset.tid);
    if (!startMs) continue;
    const extraSec = Math.max(0, Math.floor((now - startMs) / 1000));
    el.textContent = extraSec > 0 ? `已超 +${formatTime(extraSec)}` : "刚刚到点";
  }
}

function renderPlan() {
  const plan = state.plan?.items?.length ? state.plan : null;
  const armBusy = activeStatuses.has(state.status)
    || Boolean(plan?.items.some(item => armBusyStatuses.has(item.status)));
  const activeRetTag = currentRetrievingTag(plan, armBusy);

  // Track ready timestamps for chime + overtime stopwatch
  const liveReadyIds = new Set();
  for (const item of plan?.items ?? []) {
    if (item.status === "ready") {
      liveReadyIds.add(item.task_id);
      if (!readySince.has(item.task_id)) {
        readySince.set(item.task_id, Date.now());
      }
      if (!chimedReadyIds.has(item.task_id)) {
        chimedReadyIds.add(item.task_id);
        playReadyChime();
      }
    }
  }
  for (const tid of Array.from(readySince.keys())) {
    if (!liveReadyIds.has(tid)) readySince.delete(tid);
  }

  const finishedCount = (plan?.items ?? []).filter(
    it => ["retrieved", "failed", "rejected", "skipped"].includes(it.status),
  ).length;
  if (clearFinishedBtn) clearFinishedBtn.hidden = finishedCount === 0 || armBusy;
  if (resetPlanBtn) resetPlanBtn.hidden = !(plan?.items?.length || draft.length || pendingPlan);

  const key = JSON.stringify({plan, armBusy, activeRetTag, stage: state.stage});
  if (key !== renderedPlan) {
    renderedPlan = key;
    planLive.replaceChildren();
    for (const [index, item] of (plan?.items ?? []).entries()) {
      const {row, body, side} = planRow(item, index);
      const isRetrieving = activeRetTag === item.food_tag_id && ["timing", "ready"].includes(item.status);
      row.dataset.state = isRetrieving ? "retrieving" : item.status;
      const label = isRetrieving
        ? "取出中"
        : (item.status === "queued" && plan.paused ? "已暂停" : statusLabels[item.status]);
      const detail = isRetrieving
        ? (stageLabels[state.stage] || "正在向锅内捞取")
        : (item.message || (activeStatuses.has(item.status) ? stageLabels[item.stage] : ""));
      if (detail && detail !== label) body.append(element("span", "hint", detail));
      const inactive = ["failed", "rejected", "skipped", "retrieved"].includes(item.status);
      const time = inactive ? "—" : formatTime(item.remaining_seconds ?? item.cook_seconds);
      side.append(element("strong", "plan-time", time), element("span", "hint", label));
      if (item.status === "ready" && !isRetrieving) {
        const ot = element("span", "plan-overtime", "刚刚到点");
        ot.dataset.tid = item.task_id;
        side.append(ot);
      }
      const rowBtns = element("div", "plan-item-btns");
      if (item.status === "timing" || item.status === "ready") {
        const retBtn = element("button", "secondary plan-retrieve-btn", isRetrieving ? "取出中…" : "取出");
        retBtn.type = "button";
        retBtn.disabled = armBusy || sending || isRetrieving;
        retBtn.addEventListener("click", async () => {
          unlockAudio();
          retrievingTag = item.food_tag_id;
          retrievingUntil = Date.now() + 3000;
          retBtn.disabled = true;
          retBtn.textContent = "取出中…";
          setStickyNotice(`已下发取出「${foodName(item.food_tag_id)}」任务…`);
          try {
            const resp = await fetch("/api/retrieve", {
              method: "POST",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({task_id: makeId(), food_tag_id: item.food_tag_id}),
              signal: AbortSignal.timeout(5000),
            });
            const data = await resp.json().catch(() => ({}));
            if (!resp.ok) {
              retrievingTag = null;
              setStickyNotice(data.message || `取出「${foodName(item.food_tag_id)}」未受理`);
            }
          } catch {
            retrievingTag = null;
            setStickyNotice(`下发取出「${foodName(item.food_tag_id)}」失败`);
          }
        });
        rowBtns.append(retBtn);
      }
      const delBtn = element("button", "secondary plan-force-del", "强制删除");
      delBtn.type = "button";
      delBtn.title = "移除此条记录并释放对应锅位占用";
      delBtn.addEventListener("click", async () => {
        const needConfirm = inPotStatuses.has(item.status);
        if (needConfirm && !window.confirm(`确认强制删除「${foodName(item.food_tag_id)}」(Tag ${item.food_tag_id})？若在锅内将同步释放锅位占用。`)) {
          return;
        }
        delBtn.disabled = true;
        try {
          const resp = await fetch("/api/plan/item/delete", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({task_id: item.task_id, force: true}),
            signal: AbortSignal.timeout(5000),
          });
          const data = await resp.json().catch(() => null);
          if (resp.ok) {
            setStickyNotice(`已移除「${foodName(item.food_tag_id)}」记录。`);
            applyView({...state, plan: data});
          } else {
            setStickyNotice(data?.message || "删除记录失败");
          }
        } catch {
          setStickyNotice("网络异常，删除记录失败");
        } finally {
          delBtn.disabled = false;
        }
      });
      rowBtns.append(delBtn);
      side.append(rowBtns);
      if (item.status === "timing") {
        const meter = element("progress", "plan-meter");
        meter.max = item.cook_seconds;
        meter.value = item.cook_seconds - item.remaining_seconds;
        meter.setAttribute("aria-label", `${foodName(item.food_tag_id)}计时进度`);
        row.append(meter);
      }
      planLive.append(row);
    }
  }
  updateOvertimeLabels();
  planLive.hidden = !plan;
  byId("plan-empty").hidden = Boolean(plan || draft.length);
  const totalCount = (plan?.items.length ?? 0) + draft.length;
  byId("plan-count").textContent = `${totalCount} 道`;
  const due = plan?.items.filter(item => item.status === "ready" && activeRetTag !== item.food_tag_id).map(item => foodName(item.food_tag_id)) ?? [];
  if (Date.now() < noticeStickyUntil && noticeStickyText) {
    show(byId("plan-notice"), noticeStickyText);
  } else {
    show(byId("plan-notice"), [
      plan?.paused ? "本轮任务失败，待下锅食材已暂停。" : "",
      due.length ? `${due.join("、")}计时到点，请检查后取用。` : "",
    ].filter(Boolean).join(" "));
  }
}

function moveDraft(index, offset) {
  const target = index + offset;
  if (target < 0 || target >= draft.length) return;
  [draft[index], draft[target]] = [draft[target], draft[index]];
  renderDraft();
  const row = planDraft.children[target];
  (row.querySelector(`[data-move="${offset}"]:not(:disabled)`) ??
    row.querySelector("input")).focus();
}

function renderDraft() {
  planDraft.replaceChildren();
  for (const [index, item] of draft.entries()) {
    const {row, body, side} = planRow(item, index);
    const duration = element("label", "duration");
    const input = element("input");
    input.type = "number";
    input.min = "1";
    input.max = "3600";
    input.value = Number.isInteger(item.cook_seconds) ? item.cook_seconds : "";
    input.setAttribute("aria-label", `${foodName(item.food_tag_id)}计时秒数`);
    input.addEventListener("input", () => {
      item.cook_seconds = input.valueAsNumber;
      updateControls();
    });
    duration.append(input, element("span", "", "秒"));
    body.append(duration);
    const actions = element("div", "row-actions");
    for (const [offset, symbol, label] of [[-1, "↑", "上移"], [1, "↓", "下移"]]) {
      const button = element("button", "", symbol);
      button.type = "button";
      button.dataset.move = offset;
      button.dataset.unavailable = String(index + offset < 0 || index + offset >= draft.length);
      button.setAttribute("aria-label", `${label}${foodName(item.food_tag_id)}`);
      button.addEventListener("click", () => moveDraft(index, offset));
      actions.append(button);
    }
    const remove = element("button", "", "×");
    remove.type = "button";
    remove.setAttribute("aria-label", `移除${foodName(item.food_tag_id)}`);
    remove.addEventListener("click", () => {
      draft.splice(index, 1);
      renderDraft();
      menuButtons.get(item.food_tag_id)?.focus();
    });
    actions.append(remove);
    side.append(actions);
    planDraft.append(row);
  }
  planDraft.hidden = !draft.length;
  renderPlan();
  updateControls();
  emitState();
}

function emitState() {
  window.dispatchEvent(new CustomEvent("hotpotos:state", {
    detail: {
      state,
      ingredients: Array.from(ingredients.values()),
      draft: draft.map(item => ({...item, name: foodName(item.food_tag_id)})),
    },
  }));
}

function setMenuConfigMsg(text, kind = "") {
  if (!menuConfigMsg) return;
  menuConfigMsg.className = `hint${kind ? " " + kind : ""}`;
  show(menuConfigMsg, text);
}

function nextFreeTagId(usedTags) {
  let candidate = 3;
  while (usedTags.has(candidate) || candidate === potTagId) candidate += 1;
  return candidate;
}

function appendMenuConfigRow(item) {
  const row = element("div", "menu-config-row");
  const nameInput = element("input");
  nameInput.type = "text";
  nameInput.maxLength = 24;
  nameInput.placeholder = "如：肥牛卷";
  nameInput.value = item.name ?? "";
  nameInput.setAttribute("aria-label", "菜品名称");

  const tagInput = element("input");
  tagInput.type = "number";
  tagInput.min = "0";
  tagInput.step = "1";
  tagInput.value = Number.isInteger(item.food_tag_id) ? item.food_tag_id : "";
  tagInput.setAttribute("aria-label", "Tag ID");

  const secInput = element("input");
  secInput.type = "number";
  secInput.min = "1";
  secInput.max = "3600";
  secInput.step = "1";
  secInput.value = Number.isInteger(item.cook_seconds) ? item.cook_seconds : 20;
  secInput.setAttribute("aria-label", "默认秒数");

  const delBtn = element("button", "secondary", "删");
  delBtn.type = "button";
  delBtn.addEventListener("click", () => {
    if (menuConfigRows.children.length <= 1) return;
    row.remove();
    updateMenuRowButtons();
  });

  row.append(nameInput, tagInput, secInput, delBtn);
  menuConfigRows.append(row);
  updateMenuRowButtons();
}

function updateMenuRowButtons() {
  if (!menuConfigRows) return;
  const rows = Array.from(menuConfigRows.children);
  for (const row of rows) {
    const del = row.querySelector("button");
    if (del) del.disabled = rows.length <= 1 || savingMenu;
  }
  if (addMenuRowBtn) addMenuRowBtn.disabled = rows.length >= 12 || savingMenu;
  if (saveMenuConfigBtn) saveMenuConfigBtn.disabled = savingMenu;
}

function renderMenuConfigRows(sourceItems = null) {
  if (!menuConfigRows) return;
  menuConfigRows.replaceChildren();
  const rowsData = Array.isArray(sourceItems) ? sourceItems : Array.from(ingredients.values());
  for (const item of rowsData) {
    appendMenuConfigRow(item);
  }
  if (menuPotNote) {
    menuPotNote.textContent = potTagId !== null
      ? `锅基准标签：Tag ${potTagId}（菜品不能占用）`
      : "每个菜品需对应唯一的 Tag ID";
  }
}

async function loadMenu() {
  const response = await fetch("/api/ingredients", {signal: AbortSignal.timeout(5000)});
  if (!response.ok) throw new Error("menu unavailable");
  const list = await response.json();

  try {
    const cfgResp = await fetch("/api/menu/config", {signal: AbortSignal.timeout(3000)});
    if (cfgResp.ok) {
      const cfg = await cfgResp.json();
      potTagId = Number.isInteger(cfg.pot_tag_id) ? cfg.pot_tag_id : null;
      if (Array.isArray(cfg.default_items) && cfg.default_items.length) {
        defaultMenuItems = cfg.default_items;
      }
    }
  } catch {
    // Optional metadata endpoint.
  }

  ingredients.clear();
  menuButtons.clear();
  menuItems.replaceChildren();

  for (const item of list) {
    ingredients.set(item.food_tag_id, item);
    const card = element("button", "dish-card");
    card.type = "button";
    card.setAttribute("aria-label", `${item.name} Tag ${item.food_tag_id}`);
    const symbol = dishIcons.get(item.name) ?? (/鸡|鸭|鹅|ikun/i.test(item.name) ? "🍗" :
      /虾|蟹|贝/.test(item.name) ? "🦐" :
      /牛|肉|羊|猪/.test(item.name) ? "🥩" :
      /丸|滑/.test(item.name) ? "🍢" :
      /菇|菌/.test(item.name) ? "🍄" :
      /菜|笋|藕/.test(item.name) ? "🥬" :
      /豆|腐/.test(item.name) ? "🧈" : "🍲");
    const art = element("span", "dish-art", symbol);
    const add = element("span", "dish-add", "+");
    art.setAttribute("aria-hidden", "true");
    add.setAttribute("aria-hidden", "true");
    const copy = element("span", "dish-copy");
    copy.append(
      element("strong", "", item.name),
      element("small", "", `Tag ${item.food_tag_id} · 默认 ${formatTime(item.cook_seconds)}`),
    );
    card.append(art, copy, add);
    card.addEventListener("click", () => {
      const index = draft.findIndex(entry => entry.food_tag_id === item.food_tag_id);
      if (index >= 0) draft.splice(index, 1);
      else draft.push({food_tag_id: item.food_tag_id, cook_seconds: item.cook_seconds});
      show(error, "");
      renderDraft();
    });
    menuButtons.set(item.food_tag_id, card);
    menuItems.append(card);
  }
  menuItems.setAttribute("aria-busy", "false");
  show(byId("menu-message"), "");
  show(byId("menu-count"), `${ingredients.size} 道食材`);
  twinViewer?.setMenu(ingredients);
  menuLoaded = true;
  renderedPlan = "";
  for (let i = draft.length - 1; i >= 0; i -= 1) {
    if (!ingredients.has(draft[i].food_tag_id)) draft.splice(i, 1);
  }
  renderMenuConfigRows();
  renderDraft();
}

function applyView(result) {
  state = result;
  if (pendingPlan && state.plan?.plan_id === pendingPlan.plan_id) {
    pendingPlan = null;
    draft.length = 0;
    show(error, "");
    renderDraft();
  }
  renderTask();
  renderPlan();
  updateControls();
  emitState();
}

async function poll() {
  const requestRevision = revision;
  try {
    if (!menuLoaded) await loadMenu();
    const response = await fetch("/api/status", {signal: AbortSignal.timeout(5000)});
    if (!response.ok) throw new Error("status unavailable");
    const result = await response.json();
    if (requestRevision === revision && !sending) {
      connected = true;
      applyView(result);
    }
  } catch {
    if (requestRevision === revision && !sending) {
      connected = false;
      if (!menuLoaded) show(byId("menu-message"), "正在等待菜单连接…");
      updateControls();
    }
  } finally {
    window.setTimeout(poll, 320);
  }
}

async function send(path, payload) {
  sending = true;
  revision += 1;
  show(error, "");
  if (path === "/api/plan") pendingPlan = payload;
  updateControls();
  try {
    const response = await fetch(path, {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify(payload),
      signal: AbortSignal.timeout(5000),
    });
    const result = await response.json();
    if (!response.ok) {
      if (path === "/api/plan") pendingPlan = null;
      show(error, result.message || "操作未受理");
    } else if (path !== "/api/start") {
      applyView({...state, plan: result});
    } else {
      applyView({...state, ...result});
    }
  } catch {
    connected = false;
    show(error, "未收到回执，连接恢复后可重试。");
  } finally {
    sending = false;
    updateControls();
  }
}

order.addEventListener("submit", event => {
  event.preventDefault();
  if (start.disabled) return;
  const summary = byId("confirm-items");
  summary.replaceChildren(...draft.map(item =>
    element("li", "", `${foodName(item.food_tag_id)} · ${formatTime(item.cook_seconds)}`)));
  dialog.returnValue = "cancel";
  dialog.showModal();
});

dialog.addEventListener("close", () => {
  if (dialog.returnValue !== "confirm" || start.disabled) return;
  unlockAudio();
  send("/api/plan", {
    plan_id: makeId(),
    items: draft.map(item => ({...item, task_id: makeId()})),
  });
});

if (soundToggleBtn) {
  updateSoundButton();
  soundToggleBtn.addEventListener("click", () => {
    soundEnabled = !soundEnabled;
    try { window.localStorage.setItem(SOUND_STORAGE_KEY, String(soundEnabled)); } catch {}
    updateSoundButton();
    if (soundEnabled) playReadyChime();
  });
}

if (clearFinishedBtn) {
  clearFinishedBtn.addEventListener("click", async () => {
    clearFinishedBtn.disabled = true;
    try {
      const resp = await fetch("/api/plan/clear_finished", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: "{}",
        signal: AbortSignal.timeout(5000),
      });
      const data = await resp.json().catch(() => null);
      if (resp.ok) {
        setStickyNotice("已清空已结束记录。", 2000);
        applyView({...state, plan: data});
      }
    } catch {
      setStickyNotice("清空记录失败，请重试。");
    } finally {
      clearFinishedBtn.disabled = false;
    }
  });
}

if (resetPlanBtn) {
  resetPlanBtn.addEventListener("click", async () => {
    const hasLive = Boolean(state.plan?.items?.length);
    const armRunning = activeStatuses.has(state.status) || Boolean(state.plan?.active);
    const confirmMsg = armRunning
      ? "机械臂当前可能有任务执行中，确定强制初始化并清空所有计划与锅位占用吗？"
      : "确定初始化并清空全部待下锅/计时记录与锅位占用吗？";
    if ((hasLive || draft.length) && !window.confirm(confirmMsg)) return;
    resetPlanBtn.disabled = true;
    try {
      const resp = await fetch("/api/plan/reset", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({force: armRunning}),
        signal: AbortSignal.timeout(5000),
      });
      const data = await resp.json().catch(() => null);
      if (resp.status === 409 && window.confirm(`${data?.message || "任务执行中"}，是否强制初始化清空？`)) {
        const forced = await fetch("/api/plan/reset", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({force: true}),
          signal: AbortSignal.timeout(5000),
        });
        if (!forced.ok) {
          setStickyNotice("强制初始化失败，请重试。");
          return;
        }
      } else if (!resp.ok) {
        setStickyNotice(data?.message || "初始化清空失败，请重试。");
        return;
      }
      draft.length = 0;
      pendingPlan = null;
      readySince.clear();
      chimedReadyIds.clear();
      setStickyNotice("已初始化清空所有计划与锅位占用。", 2500);
      applyView({...state, plan: null});
      renderDraft();
    } catch {
      setStickyNotice("初始化清空失败，请检查网络或服务。");
    } finally {
      resetPlanBtn.disabled = false;
    }
  });
}

if (new URLSearchParams(window.location.search).has("_refresh")) {
  const cleanUrl = new URL(window.location.href);
  cleanUrl.searchParams.delete("_refresh");
  window.history.replaceState(null, "", cleanUrl.toString());
}

if (forceRefreshBtn) {
  forceRefreshBtn.addEventListener("click", async () => {
    forceRefreshBtn.disabled = true;
    forceRefreshBtn.textContent = "刷新中…";
    await Promise.race([
      Promise.allSettled([
        fetch("/", {cache: "reload"}),
        fetch("/style.css", {cache: "reload"}),
        fetch("/arm_twin.js", {cache: "reload"}),
        fetch("/console.js", {cache: "reload"}),
        fetch("/chat.js", {cache: "reload"}),
      ]),
      new Promise(resolve => setTimeout(resolve, 450)),
    ]);
    const nextUrl = new URL(window.location.href);
    nextUrl.searchParams.set("_refresh", String(Date.now()));
    window.location.replace(nextUrl.toString());
  });
}

if (collapseMenuConfigBtn && menuConfigPanel && toggleMenuConfig) {
  collapseMenuConfigBtn.addEventListener("click", () => {
    menuConfigPanel.hidden = true;
    toggleMenuConfig.setAttribute("aria-expanded", "false");
  });
}

retry.addEventListener("click", () => {
  if (retry.disabled) return;
  if (pendingPlan) send("/api/plan", pendingPlan);
  else if (state.status === "unconfirmed") {
    send("/api/start", {task_id: state.task_id, food_tag_id: state.food_tag_id});
  }
});

cancelPending.addEventListener("click", () => {
  if (state.plan && window.confirm("取消本轮尚未下锅的食材？")) {
    send("/api/plan/cancel", {plan_id: state.plan.plan_id});
  }
});

if (toggleMenuConfig && menuConfigPanel) {
  toggleMenuConfig.addEventListener("click", () => {
    const opening = menuConfigPanel.hidden;
    menuConfigPanel.hidden = !opening;
    toggleMenuConfig.setAttribute("aria-expanded", String(opening));
    if (opening) {
      setMenuConfigMsg("");
      renderMenuConfigRows();
    }
  });
}

if (addMenuRowBtn) {
  addMenuRowBtn.addEventListener("click", () => {
    if (menuConfigRows.children.length >= 12) return;
    const used = new Set();
    for (const row of menuConfigRows.children) {
      const tag = row.querySelectorAll("input")[1]?.valueAsNumber;
      if (Number.isInteger(tag) && tag >= 0) used.add(tag);
    }
    const nextTag = nextFreeTagId(used);
    appendMenuConfigRow({name: `菜品 ${nextTag}`, food_tag_id: nextTag, cook_seconds: 20});
    setMenuConfigMsg("");
  });
}

if (defaultMenuConfigBtn) {
  defaultMenuConfigBtn.addEventListener("click", () => {
    renderMenuConfigRows(defaultMenuItems);
    setMenuConfigMsg("已填入两菜默认配置，请点击「保存并生效」。");
  });
}

if (resetMenuConfigBtn) {
  resetMenuConfigBtn.addEventListener("click", () => {
    renderMenuConfigRows();
    setMenuConfigMsg("已恢复为当前生效的菜单配置。");
  });
}

if (menuConfigPanel) {
  menuConfigPanel.addEventListener("submit", async event => {
    event.preventDefault();
    if (savingMenu) return;
    const items = [];
    const seenTags = new Set();
    const seenNames = new Set();
    for (const row of menuConfigRows.children) {
      const [nameEl, tagEl, secEl] = row.querySelectorAll("input");
      const name = nameEl.value.trim();
      const tag = tagEl.valueAsNumber;
      const cookSeconds = secEl.valueAsNumber;
      if (!name || name.length > 24) {
        setMenuConfigMsg("每道菜品都需要 1–24 字的名称。", "err");
        nameEl.focus();
        return;
      }
      if (!Number.isInteger(tag) || tag < 0) {
        setMenuConfigMsg(`「${name}」的 Tag ID 必须是非负整数。`, "err");
        tagEl.focus();
        return;
      }
      if (potTagId !== null && tag === potTagId) {
        setMenuConfigMsg(`Tag ${tag} 是锅标签，不能分给「${name}」。`, "err");
        tagEl.focus();
        return;
      }
      if (seenTags.has(tag)) {
        setMenuConfigMsg(`Tag ${tag} 重复了，请确保每个菜品对应唯一 Tag ID。`, "err");
        tagEl.focus();
        return;
      }
      if (seenNames.has(name)) {
        setMenuConfigMsg(`菜品名称「${name}」重复了，请确保一一对应。`, "err");
        nameEl.focus();
        return;
      }
      if (!Number.isInteger(cookSeconds) || cookSeconds < 1 || cookSeconds > 3600) {
        setMenuConfigMsg(`「${name}」的默认秒数需在 1–3600 之间。`, "err");
        secEl.focus();
        return;
      }
      seenTags.add(tag);
      seenNames.add(name);
      items.push({food_tag_id: tag, name, cook_seconds: cookSeconds});
    }

    savingMenu = true;
    updateMenuRowButtons();
    setMenuConfigMsg("正在保存并同步配置…");
    try {
      const resp = await fetch("/api/ingredients", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({items}),
        signal: AbortSignal.timeout(5000),
      });
      const result = await resp.json();
      if (!resp.ok) {
        setMenuConfigMsg(result.message || "保存失败", "err");
        return;
      }
      await loadMenu();
      setMenuConfigMsg(result.message || "已保存菜品配置", "ok");
    } catch {
      setMenuConfigMsg("网络异常，未能保存配置。", "err");
    } finally {
      savingMenu = false;
      updateMenuRowButtons();
    }
  });
}

const aiScanBtn = byId("ai-scan-menu");
const aiScanDialog = byId("ai-scan-dialog");
const aiScanForm = byId("ai-scan-form");
const aiScanModel = byId("ai-scan-model");
const aiScanStatus = byId("ai-scan-status");
const aiScanPreviewWrap = byId("ai-scan-preview-wrap");
const aiScanImg = byId("ai-scan-img");
const aiScanRows = byId("ai-scan-rows");
const aiScanRetryBtn = byId("ai-scan-retry");
const aiScanCancelBtn = byId("ai-scan-cancel");
const aiScanApplyBtn = byId("ai-scan-apply");

let scanningMenu = false;

function setAiScanStatus(text, isError = false) {
  if (!aiScanStatus) return;
  aiScanStatus.textContent = text || "";
  aiScanStatus.classList.toggle("ai-scan-status-err", Boolean(isError));
}

function updateAiScanButtons() {
  const hasRows = Boolean(aiScanRows && aiScanRows.querySelectorAll(".ai-scan-row").length > 0);
  if (aiScanApplyBtn) aiScanApplyBtn.disabled = scanningMenu || !hasRows;
  if (aiScanRetryBtn) aiScanRetryBtn.disabled = scanningMenu;
  if (aiScanBtn) aiScanBtn.disabled = scanningMenu || Boolean(state?.plan?.active);
}

function renderAiScanRows(items) {
  if (!aiScanRows) return;
  aiScanRows.replaceChildren();
  for (const item of items || []) {
    const row = element("div", "ai-scan-row");
    row.dataset.tagId = String(item.food_tag_id);

    const tagBadge = element("span", "ai-scan-tag", `Tag #${item.food_tag_id}`);
    const nameInput = document.createElement("input");
    nameInput.type = "text";
    nameInput.className = "ai-scan-name";
    nameInput.maxLength = 24;
    nameInput.required = true;
    nameInput.value = item.name || "";
    nameInput.placeholder = "食材名称";
    nameInput.setAttribute("aria-label", `Tag ${item.food_tag_id} 菜品名称`);

    const secWrap = element("label", "ai-scan-sec-wrap");
    const secInput = document.createElement("input");
    secInput.type = "number";
    secInput.className = "ai-scan-sec";
    secInput.min = "1";
    secInput.max = "3600";
    secInput.step = "1";
    secInput.required = true;
    secInput.value = String(item.cook_seconds ?? 20);
    secInput.setAttribute("aria-label", `Tag ${item.food_tag_id} 推荐涮煮秒数`);
    secWrap.append(secInput, document.createTextNode("秒"));

    const delBtn = element("button", "secondary ai-scan-del", "×");
    delBtn.type = "button";
    delBtn.title = "移除此识别项";
    delBtn.addEventListener("click", () => {
      row.remove();
      updateAiScanButtons();
    });

    row.append(tagBadge, nameInput, secWrap, delBtn);
    if (item.reason) {
      row.append(element("small", "ai-scan-reason", `AI 建议：${item.reason}`));
    }
    aiScanRows.append(row);
  }
  updateAiScanButtons();
}

async function runAiScan() {
  if (scanningMenu || !aiScanDialog) return;
  if (state?.plan?.active) {
    setStickyNotice("当前计时计划执行中，请先完成或取消待下锅菜品后再 AI 识菜。", 3000);
    return;
  }
  scanningMenu = true;
  if (!aiScanDialog.open) aiScanDialog.showModal();
  if (aiScanModel) aiScanModel.hidden = true;
  if (aiScanPreviewWrap) aiScanPreviewWrap.hidden = true;
  if (aiScanRows) aiScanRows.replaceChildren();
  setAiScanStatus("正在将机械臂移动至 food_view 并调用 GLM 视觉模型识菜，请稍候…");
  updateAiScanButtons();

  try {
    const resp = await fetch("/api/ingredients/scan", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({move_to_food_view: true}),
      signal: AbortSignal.timeout(45000),
    });
    const data = await resp.json().catch(() => ({}));
    if (data.image_b64 && aiScanImg && aiScanPreviewWrap) {
      aiScanImg.src = `data:image/jpeg;base64,${data.image_b64}`;
      aiScanPreviewWrap.hidden = false;
    }
    if (data.model && aiScanModel) {
      aiScanModel.textContent = data.model;
      aiScanModel.hidden = false;
    }
    if (!resp.ok) {
      setAiScanStatus(data.message || "AI 识菜失败，请检查相机视野与 API 配置后重试。", true);
      return;
    }
    renderAiScanRows(data.items || []);
    setAiScanStatus(data.message || "识别完成，可微调菜名或秒数后点击「确认更新菜单」。");
  } catch (err) {
    const msg = err?.name === "TimeoutError"
      ? "AI 识菜超时（请检查机械臂是否到位及网络是否可访问 GLM API）"
      : "网络异常，AI 识菜请求未完成。";
    setAiScanStatus(msg, true);
  } finally {
    scanningMenu = false;
    updateAiScanButtons();
  }
}

if (aiScanBtn && aiScanDialog) {
  aiScanBtn.addEventListener("click", () => runAiScan());
}
if (aiScanRetryBtn) {
  aiScanRetryBtn.addEventListener("click", () => runAiScan());
}
if (aiScanCancelBtn && aiScanDialog) {
  aiScanCancelBtn.addEventListener("click", () => {
    if (!scanningMenu) aiScanDialog.close();
  });
}
if (aiScanForm && aiScanDialog) {
  aiScanForm.addEventListener("submit", async event => {
    event.preventDefault();
    if (scanningMenu) return;
    const rows = Array.from(aiScanRows?.querySelectorAll(".ai-scan-row") || []);
    const items = rows.map(row => ({
      food_tag_id: Number.parseInt(row.dataset.tagId, 10),
      name: row.querySelector(".ai-scan-name")?.value.trim() || "",
      cook_seconds: Number.parseInt(row.querySelector(".ai-scan-sec")?.value, 10),
    }));
    if (!items.length) {
      setAiScanStatus("请至少保留 1 道菜品再更新菜单。", true);
      return;
    }
    scanningMenu = true;
    updateAiScanButtons();
    setAiScanStatus("正在更新菜单并同步调度器…");
    try {
      const resp = await fetch("/api/ingredients", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({items}),
        signal: AbortSignal.timeout(5000),
      });
      const result = await resp.json().catch(() => ({}));
      if (!resp.ok) {
        setAiScanStatus(result.message || "更新菜单失败，请检查菜名是否重复。", true);
        return;
      }
      await loadMenu();
      aiScanDialog.close();
      setStickyNotice(result.message || `已更新 ${items.length} 道 AI 识别菜品并同步调度器`, 3500);
    } catch {
      setAiScanStatus("网络异常，未能更新菜单。", true);
    } finally {
      scanningMenu = false;
      updateAiScanButtons();
    }
  });
}

const jointBarRefs = [];
if (twinJointsEl && twinViewer) {
  for (let i = 0; i < 6; i += 1) {
    const [minDeg, maxDeg] = twinViewer.limitsDeg[i];
    const cell = element("div", "twin-joint-cell");
    const head = element("div", "twin-joint-head");
    const label = element("span", "", `J${i + 1}`);
    const val = element("strong", "", "—");
    head.append(label, val);
    const bar = element("div", "twin-joint-bar");
    const fill = element("div", "twin-joint-fill");
    const zero = element("div", "twin-joint-zero");
    const zeroPct = Math.max(0, Math.min(100, ((-minDeg) / (maxDeg - minDeg)) * 100));
    zero.style.left = `${zeroPct.toFixed(1)}%`;
    bar.append(fill, zero);
    cell.append(head, bar);
    twinJointsEl.append(cell);
    jointBarRefs.push({cell, val, fill, minDeg, maxDeg});
  }
}

function renderTelemetry(data) {
  if (!twinViewer) return;
  twinViewer.updateTelemetry(data);
  const stats = twinViewer.getStats();
  const hasMesh = stats.meshCount > 0 || (data?.meshes?.length ?? 0) > 0;
  if (twinSourceBadge) {
    const modeLabel = data?.source === "live"
      ? (data?.arm?.ctrl_mode_name || "实机 CAN")
      : (data?.source === "simulated" ? "模拟推演" : "未连接实机");
    const kindLabel = hasMesh ? "URDF 3D" : "运动学预览";
    twinSourceBadge.textContent = `${modeLabel} · ${kindLabel}`;
    twinSourceBadge.dataset.live = String(data?.source === "live");
  }
  if (twinCamBadge) {
    const camOk = Boolean(data?.camera?.image_ok && data?.camera?.detect_ready);
    twinCamBadge.hidden = !camOk;
    if (camOk) {
      twinCamBadge.textContent = data?.camera?.handeye_loaded ? "视觉+手眼就绪" : "视觉在线";
      twinCamBadge.dataset.live = "true";
    }
  }
  if (twinTagChips) {
    const tags = stats.rememberedTags || [];
    if (!tags.length) {
      twinTagChips.replaceChildren(element("span", "twin-tag-chip", "未发现 Tag"));
    } else {
      twinTagChips.replaceChildren(...tags.map(tag => {
        const coords = Array.isArray(tag.base_mm)
          ? `(${Math.round(tag.base_mm[0])},${Math.round(tag.base_mm[1])})`
          : "";
        const chip = element("span", "twin-tag-chip", `${tag.name} #${tag.id} ${coords}`);
        chip.dataset.role = tag.role || "tag";
        chip.dataset.live = String(Boolean(tag.live));
        return chip;
      }));
    }
  }
  if (twinTcpReadout) {
    const [tx, ty, tz] = stats.tcpMm;
    const gripText = typeof data?.arm?.gripper_mm === "number"
      ? `${data.arm.gripper_mm.toFixed(1)} mm`
      : "—";
    twinTcpReadout.textContent = `TCP ${tx}, ${ty}, ${tz} mm · 夹爪 ${gripText}`;
  }
  const joints = data?.arm?.joints_deg;
  for (let i = 0; i < jointBarRefs.length; i += 1) {
    const ref = jointBarRefs[i];
    const deg = Array.isArray(joints) && typeof joints[i] === "number" ? joints[i] : null;
    if (deg === null) {
      ref.val.textContent = "—";
      ref.fill.style.width = "0%";
      ref.cell.dataset.warn = "false";
      continue;
    }
    ref.val.textContent = `${deg.toFixed(1)}°`;
    const pct = Math.max(0, Math.min(100, ((deg - ref.minDeg) / (ref.maxDeg - ref.minDeg)) * 100));
    ref.fill.style.left = "0%";
    ref.fill.style.width = `${pct.toFixed(1)}%`;
    ref.cell.dataset.warn = String((deg - ref.minDeg) < 8 || (ref.maxDeg - deg) < 8);
  }
}

if (twinViewer) {
  twinViewBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      twinViewer.setPreset(btn.dataset.view);
      twinViewBtns.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
    });
  });
}

if (twinExpandBtn && monitorPanel) {
  const toggleExpand = force => {
    const expanding = typeof force === "boolean" ? force : !monitorPanel.classList.contains("is-expanded");
    monitorPanel.classList.toggle("is-expanded", expanding);
    twinExpandBtn.setAttribute("aria-pressed", String(expanding));
    twinExpandBtn.textContent = expanding ? "✕ 收起" : "⛶ 放大";
  };
  twinExpandBtn.addEventListener("click", () => toggleExpand());
  window.addEventListener("keydown", e => {
    if (e.key === "Escape" && monitorPanel.classList.contains("is-expanded")) {
      toggleExpand(false);
    }
  });
}

async function pollTelemetry() {
  if (!twinViewer) {
    window.setTimeout(pollTelemetry, 500);
    return;
  }
  if (!document.hidden) {
    try {
      const resp = await fetch("/api/telemetry", {signal: AbortSignal.timeout(1200)});
      if (resp.ok) {
        const data = await resp.json();
        renderTelemetry(data);
      }
    } catch {
      // Next telemetry cycle will retry cleanly.
    }
  }
  window.setTimeout(pollTelemetry, document.hidden ? 600 : 160);
}

window.setInterval(updateOvertimeLabels, 1000);
poll();
pollTelemetry();
