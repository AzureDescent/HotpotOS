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
const cookAllBtn = byId("cook-all-btn");
const clearFinishedBtn = byId("clear-finished");
const resetPlanBtn = byId("reset-plan");
const forceRefreshBtn = byId("force-refresh");
const monitorPanel = document.querySelector(".monitor");
const twinGl = byId("twin-gl");
const twinHud = byId("twin-hud");
const twinSourceBadge = byId("twin-source-badge");
const twinHardware = byId("twin-hardware");
const twinTaskTitle = byId("twin-task-title");
const twinSteps = byId("twin-steps");
const twinCamBadge = byId("twin-cam-badge");
const cameraStatusBadge = byId("camera-status-badge");
const twinTagChips = byId("twin-tag-chips");
const twinTcpReadout = byId("twin-tcp-readout");
const twinJointsEl = byId("twin-joints");
const twinExpandBtn = byId("twin-expand");
const twinViewBtns = document.querySelectorAll(".twin-view-btn[data-view]");
const twinThemeBtns = document.querySelectorAll(".twin-view-btn[data-theme-choice]");
const twinViewer = (twinGl && twinHud && typeof window.createArmDigitalTwin === "function")
  ? window.createArmDigitalTwin({glCanvas: twinGl, hudCanvas: twinHud})
  : null;

const ingredients = new Map();
const menuButtons = new Map();
const dishCards = new Map();
const dishCookSeconds = new Map();
const dishIcons = new Map([["鱼丸", "🍢"], ["土豆块", "🥔"], ["玉米段", "🌽"]]);
const EMOJI_RULES = [
  [/橙|橘|柑|柚/, "🍊"],
  [/苹果/, "🍎"],
  [/香蕉/, "🍌"],
  [/葡萄|提子/, "🍇"],
  [/西瓜/, "🍉"],
  [/草莓/, "🍓"],
  [/柠檬/, "🍋"],
  [/桃/, "🍑"],
  [/梨/, "🍐"],
  [/牛|肥牛|雪花|牛腩|牛百叶/, "🥩"],
  [/羊/, "🍖"],
  [/猪|五花|培根|午餐肉|火腿|香肠|脆皮肠/, "🥓"],
  [/蛋/, "🥚"],
  [/鸡|鸭|鹅|翅|掌|ikun/i, "🍗"],
  [/肚|毛肚|黄喉|肠|腰|脑|血/, "🥘"],
  [/虾|滑/, "🦐"],
  [/蟹/, "🦀"],
  [/鱼|巴沙|鳕/, "🐟"],
  [/贝|蛤|鲍|蚝|扇/, "🦪"],
  [/鱿|章|墨/, "🦑"],
  [/丸|饺|包/, "🍡"],
  [/西兰花|花菜/, "🥦"],
  [/土豆|马铃薯|薯/, "🥔"],
  [/玉米/, "🌽"],
  [/萝卜|胡萝卜/, "🥕"],
  [/番茄|西红柿/, "🍅"],
  [/藕/, "🪷"],
  [/菇|菌|木耳|银耳/, "🍄"],
  [/笋|竹/, "🎍"],
  [/辣|椒/, "🌶️"],
  [/葱|蒜|洋葱/, "🧅"],
  [/瓜|黄瓜|冬瓜|南瓜|丝瓜/, "🥒"],
  [/菜|生菜|白菜|菠菜|油麦|空心|茼蒿|娃娃/, "🥬"],
  [/豆|腐|千张|腐竹/, "🧈"],
  [/面|粉|乌冬|宽粉|粉丝/, "🍜"],
  [/年糕|米|饭/, "🍚"],
  [/奶|茶|饮|可乐|水|汁|瓶|盒/, "🧃"],
  [/包|袋|零食|薯片|饼干/, "🍿"],
  [/块|方|道具|模型/, "📦"],
];
function dishEmoji(name) {
  const n = String(name || "").trim();
  if (dishIcons.has(n)) return dishIcons.get(n);
  for (const [re, icon] of EMOJI_RULES) {
    if (re.test(n)) return icon;
  }
  return "🍲";
}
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
function subStageFraction(subStage) {
  if (subStage && Object.prototype.hasOwnProperty.call(SUB_STAGE_FRACTIONS, subStage)) {
    return SUB_STAGE_FRACTIONS[subStage];
  }
  const m = typeof subStage === "string" && subStage.match(/^wp_(\d+)_of_(\d+)$/);
  if (m) {
    const idx = Math.max(1, Number(m[1]));
    const total = Math.max(1, Number(m[2]));
    return Math.min(0.95, idx / (total + 0.5));
  }
  return 0.5;
}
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
  if (!node) return;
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

function unlockAudio() {}

function playReadyChime() {}

function updateSoundButton() {}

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
  const canSend = connected && state.manager_ready && !sending;
  const planItems = state.plan?.items ?? [];
  const activeRetTag = currentRetrievingTag(state.plan, armBusy);

  for (const [tag, ref] of dishCards) {
    const item = [...planItems].reverse().find(it => it.food_tag_id === tag) || null;
    const rawSt = item ? item.status : "idle";
    const st = (rawSt === "retrieved" || rawSt === "skipped") ? "idle" : rawSt;
    const isRetrieving = activeRetTag === tag && (st === "timing" || st === "ready" || st === "idle");
    const visualState = isRetrieving ? "retrieving" : st;
    ref.card.dataset.state = visualState;

    const isInActiveCycle = Boolean(item && inPotStatuses.has(st));
    const isTiming = st === "timing" && !isRetrieving;
    const isReady = st === "ready" && !isRetrieving;
    const isBusyDish = ["queued", "submitted", "unconfirmed", "accepted", "running"].includes(st);

    // Status pill text & tone
    let pillText = "待下锅";
    let pillTone = "idle";
    if (isRetrieving) {
      pillText = `正在拿取 · ${stageLabels[state.stage] || "执行中"}`;
      pillTone = "ready";
    } else if (isReady) {
      pillText = "到点 · 自动取出中";
      pillTone = "ready";
    } else if (isTiming) {
      pillText = "锅内涮煮中";
      pillTone = "timing";
    } else if (st === "queued") {
      pillText = state.plan?.paused ? "排队暂停" : "排队等待下锅";
      pillTone = "busy";
    } else if (isBusyDish) {
      pillText = `正在下锅 · ${stageLabels[item.stage] || statusLabels[st]}`;
      pillTone = "busy";
    } else if (st === "retrieved") {
      pillText = "已出锅";
      pillTone = "done";
    } else if (st === "failed" || st === "rejected") {
      pillText = item.message ? `失败：${item.message}` : "上次失败";
      pillTone = "err";
    }
    ref.statusPill.textContent = pillText;
    ref.statusPill.dataset.tone = pillTone;

    // Timer area: stepper when idle/done/failed vs live countdown when timing/ready/retrieving
    const showCountdown = isTiming || isReady || isRetrieving;
    ref.stepperWrap.hidden = showCountdown;
    ref.countdownWrap.hidden = !showCountdown;
    if (!showCountdown) {
      const secs = dishCookSeconds.get(tag) ?? ingredients.get(tag)?.cook_seconds ?? 20;
      ref.secReadout.textContent = `${secs} 秒`;
      ref.minusBtn.disabled = isInActiveCycle || secs <= 5;
      ref.plusBtn.disabled = isInActiveCycle || secs >= 3600;
    } else if (isRetrieving) {
      const inRetrieveFsm = state.fsm === "retrieve_planner";
      const rStep = inRetrieveFsm ? RETRIEVE_STAGES.indexOf(state.stage) : -1;
      const rSub = subStageFraction(state.sub_stage);
      const rPct = inRetrieveFsm && state.status === "succeeded"
        ? 100
        : (rStep >= 0
          ? Math.min(98, Math.max(5, ((rStep + rSub) / RETRIEVE_STAGES.length) * 100))
          : 5);
      ref.countdownNum.textContent = "🥢 自动夹出中…";
      ref.countdownSub.textContent = inRetrieveFsm && rStep >= 0
        ? [
            `步骤 ${rStep + 1}/${RETRIEVE_STAGES.length}`,
            stageLabels[state.stage] || state.stage,
            subStageLabels[state.sub_stage] || "",
          ].filter(Boolean).join(" · ")
        : "准备夹出…";
      ref.progressFill.style.width = `${rPct.toFixed(1)}%`;
    } else if (isReady) {
      ref.countdownNum.textContent = "⏰ 时间到！准备自动取出";
      ref.countdownSub.textContent = "机械臂空闲后将立即夹出";
      ref.progressFill.style.width = "100%";
    } else {
      const rem = item.remaining_seconds ?? item.cook_seconds;
      const total = Math.max(1, item.cook_seconds || 1);
      const pct = Math.max(0, Math.min(100, ((total - rem) / total) * 100));
      ref.countdownNum.textContent = `剩 ${formatTime(rem)}`;
      ref.countdownSub.textContent = `总计 ${formatTime(total)} · 到点自动取出`;
      ref.progressFill.style.width = `${pct.toFixed(1)}%`;
    }

    // Force-delete button shown whenever dish has an active/in-pot record
    ref.forceDelBtn.hidden = !isInActiveCycle;
    ref.forceDelBtn.dataset.taskId = item ? item.task_id : "";

    // Big primary buttons: 下锅 & 拿取
    ref.cookBtn.disabled = !canSend || isInActiveCycle || isRetrieving;
    if (isBusyDish) {
      ref.cookBtn.textContent = st === "queued" ? "⏳ 排队下锅中" : "🍲 正在下锅…";
    } else if (isTiming) {
      ref.cookBtn.textContent = `🔥 涮煮中 ${formatTime(item.remaining_seconds ?? 0)}`;
    } else if (isReady || isRetrieving) {
      ref.cookBtn.textContent = "⏰ 已到点";
    } else {
      ref.cookBtn.textContent = "🍲 下锅";
    }

    ref.retrieveBtn.disabled = !canSend || armBusy || isRetrieving;
    ref.retrieveBtn.textContent = isRetrieving ? "🥢 拿取中…" : "🥢 拿取";
  }

  if (cookAllBtn) {
    const idleTags = Array.from(ingredients.keys()).filter(tag => {
      const it = [...planItems].reverse().find(x => x.food_tag_id === tag);
      return !(it && inPotStatuses.has(it.status));
    });
    cookAllBtn.disabled = !canSend || idleTags.length === 0;
    cookAllBtn.textContent = idleTags.length > 0 ? `🍲 一键下锅 (${idleTags.length})` : "🍲 全部已下锅";
  }
  if (resetPlanBtn) {
    resetPlanBtn.hidden = !planItems.length;
  }
  if (typeof updateAiScanButtons === "function") {
    updateAiScanButtons();
  }
  show(byId("connection"), connected
    ? (state.manager_ready ? "" : "等待 Task Manager")
    : "等待 Web 后端");
  byId("connection-dot").dataset.online = String(Boolean(connected && state.manager_ready));
}

function renderTask() {
  show(byId("mode"), modeLabels[state.mode] ?? "等待连接");
  show(byId("current-ingredient"), state.food_tag_id === undefined ? "" : foodName(state.food_tag_id));
  const status = byId("status");
  if (status) {
    show(status, statusLabels[state.status] ?? state.status);
    status.dataset.status = state.status;
  }
  if (monitorPanel) {
    monitorPanel.dataset.busy = String(activeStatuses.has(state.status));
  }
  const isRetrieve = state.fsm === "retrieve_planner";
  const sequence = isRetrieve ? RETRIEVE_STAGES : PLACE_STAGES;
  const step = sequence.indexOf(state.stage);
  const progress = byId("progress");
  let stepLabel = "";
  if (progress) {
    progress.hidden = step < 0;
    if (step >= 0) {
      progress.max = sequence.length;
      if (state.status === "succeeded") {
        progress.value = sequence.length;
        stepLabel = `${sequence.length}/${sequence.length}`;
      } else {
        const subFrac = subStageFraction(state.sub_stage);
        progress.value = Math.min(sequence.length, step + subFrac);
        stepLabel = `${step + 1}/${sequence.length}`;
      }
    }
  } else if (step >= 0) {
    stepLabel = state.status === "succeeded" ? `${sequence.length}/${sequence.length}` : `${step + 1}/${sequence.length}`;
  }
  if (twinTaskTitle) {
    if (state.food_tag_id !== undefined && activeStatuses.has(state.status)) {
      twinTaskTitle.textContent = `${isRetrieve ? "拿取" : "下锅"}：${foodName(state.food_tag_id)}`;
    } else if (state.food_tag_id !== undefined && state.status === "succeeded") {
      twinTaskTitle.textContent = `已完成：${foodName(state.food_tag_id)}`;
    } else {
      twinTaskTitle.textContent = "待命中";
    }
  }
  if (twinSteps) {
    twinSteps.replaceChildren(...sequence.map((st, idx) => {
      const li = element("li", "", stageLabels[st] ?? st);
      if (state.status === "succeeded" || (step >= 0 && idx < step)) li.dataset.state = "done";
      else if (step >= 0 && idx === step && activeStatuses.has(state.status)) li.dataset.state = "active";
      else li.dataset.state = "pending";
      return li;
    }));
  }
  show(byId("stage"), [
    stepLabel ? `步骤 ${stepLabel}` : "",
    stageLabels[state.stage] ?? state.stage,
    subStageLabels[state.sub_stage] ?? state.sub_stage,
  ].filter(Boolean).join(" · "));
  show(byId("task-message"), [state.message, state.error_code].filter(Boolean).join(" · "));
  const taskDetail = byId("task-detail");
  if (taskDetail) taskDetail.hidden = !state.task_id;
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
  // Handled directly inside updateControls() on the unified dish cards.
}

function renderPlan() {
  const plan = state.plan?.items?.length ? state.plan : null;
  const armBusy = activeStatuses.has(state.status)
    || Boolean(plan?.items.some(item => armBusyStatuses.has(item.status)));
  const activeRetTag = currentRetrievingTag(plan, armBusy);

  // Track ready timestamps for sound chime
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

  const due = plan?.items.filter(item => item.status === "ready" && activeRetTag !== item.food_tag_id).map(item => foodName(item.food_tag_id)) ?? [];
  if (Date.now() < noticeStickyUntil && noticeStickyText) {
    show(byId("plan-notice"), noticeStickyText);
  } else {
    show(byId("plan-notice"), [
      plan?.paused ? "有下锅任务失败，待下锅队列已暂停。" : "",
      due.length ? `${due.join("、")}已到点，正在排队自动取出…` : "",
    ].filter(Boolean).join(" "));
  }
}

function renderDraft() {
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
  dishCards.clear();
  menuItems.replaceChildren();

  for (const item of list) {
    ingredients.set(item.food_tag_id, item);
    if (!dishCookSeconds.has(item.food_tag_id)) {
      dishCookSeconds.set(item.food_tag_id, item.cook_seconds);
    } else {
      dishCookSeconds.set(item.food_tag_id, item.cook_seconds);
    }

    const card = element("article", "dish-row-card");
    card.dataset.tagId = String(item.food_tag_id);
    card.dataset.state = "idle";

    const top = element("div", "dish-row-top");
    const emoji = element("div", "dish-emoji", dishEmoji(item.name));
    emoji.setAttribute("aria-hidden", "true");

    const meta = element("div", "dish-row-meta");
    const titleLine = element("div", "dish-row-title-line");
    const nameEl = element("strong", "dish-row-name", item.name);
    const tagPill = element("span", "dish-tag-pill", `Tag #${item.food_tag_id}`);
    titleLine.append(nameEl, tagPill);
    const statusPill = element("span", "dish-status-pill", "待下锅");
    meta.append(titleLine, statusPill);

    const topRight = element("div", "dish-row-top-right");
    const forceDelBtn = element("button", "secondary dish-force-del", "× 移除");
    forceDelBtn.type = "button";
    forceDelBtn.hidden = true;
    forceDelBtn.title = "强制移除此条记录并释放锅位";
    forceDelBtn.addEventListener("click", async () => {
      const tid = forceDelBtn.dataset.taskId;
      if (!tid) return;
      if (!window.confirm(`确认强制移除「${item.name}」(Tag ${item.food_tag_id})？若在锅内将同步释放锅位。`)) {
        return;
      }
      forceDelBtn.disabled = true;
      try {
        const resp = await fetch("/api/plan/item/delete", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({task_id: tid, force: true}),
          signal: AbortSignal.timeout(5000),
        });
        const data = await resp.json().catch(() => null);
        if (resp.ok) {
          setStickyNotice(`已移除「${item.name}」记录并释放锅位。`);
          applyView({...state, plan: data});
        } else {
          setStickyNotice(data?.message || "移除失败");
        }
      } catch {
        setStickyNotice("网络异常，移除失败");
      } finally {
        forceDelBtn.disabled = false;
      }
    });
    topRight.append(forceDelBtn);
    top.append(emoji, meta, topRight);

    // Timer / Countdown area
    const timerArea = element("div", "dish-timer-area");
    const stepperWrap = element("div", "dish-stepper");
    const minusBtn = element("button", "dish-step-btn", "−5s");
    minusBtn.type = "button";
    minusBtn.setAttribute("aria-label", `减少${item.name}涮煮秒数`);
    const secReadout = element("span", "dish-sec-readout", `${item.cook_seconds} 秒`);
    const plusBtn = element("button", "dish-step-btn", "+5s");
    plusBtn.type = "button";
    plusBtn.setAttribute("aria-label", `增加${item.name}涮煮秒数`);
    const timerHint = element("span", "dish-timer-hint", "倒计时结束后自动夹出");
    minusBtn.addEventListener("click", () => {
      const cur = dishCookSeconds.get(item.food_tag_id) ?? item.cook_seconds;
      const next = Math.max(5, cur - 5);
      dishCookSeconds.set(item.food_tag_id, next);
      secReadout.textContent = `${next} 秒`;
      updateControls();
    });
    plusBtn.addEventListener("click", () => {
      const cur = dishCookSeconds.get(item.food_tag_id) ?? item.cook_seconds;
      const next = Math.min(3600, cur + 5);
      dishCookSeconds.set(item.food_tag_id, next);
      secReadout.textContent = `${next} 秒`;
      updateControls();
    });
    stepperWrap.append(minusBtn, secReadout, plusBtn, timerHint);

    const countdownWrap = element("div", "dish-countdown-wrap");
    countdownWrap.hidden = true;
    const countdownHead = element("div", "dish-countdown-head");
    const countdownNum = element("strong", "dish-countdown-num", "");
    const countdownSub = element("span", "dish-timer-hint", "");
    countdownHead.append(countdownNum, countdownSub);
    const progressTrack = element("div", "dish-progress-track");
    const progressFill = element("div", "dish-progress-fill");
    progressFill.style.width = "0%";
    progressTrack.append(progressFill);
    countdownWrap.append(countdownHead, progressTrack);
    timerArea.append(stepperWrap, countdownWrap);

    // Two HUGE touchscreen action buttons: 下锅 & 拿取
    const actions = element("div", "dish-row-actions");
    const cookBtn = element("button", "dish-action-btn dish-btn-cook", "🍲 下锅");
    cookBtn.type = "button";
    cookBtn.addEventListener("click", async () => {
      unlockAudio();
      show(error, "");
      const secs = dishCookSeconds.get(item.food_tag_id) ?? item.cook_seconds;
      cookBtn.disabled = true;
      setStickyNotice(`已加入下锅：「${item.name}」(${secs} 秒)…`);
      try {
        const resp = await fetch("/api/dish/cook", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({food_tag_id: item.food_tag_id, cook_seconds: secs}),
          signal: AbortSignal.timeout(5000),
        });
        const data = await resp.json().catch(() => ({}));
        if (!resp.ok) {
          show(error, data.message || `「${item.name}」下锅未受理`);
          return;
        }
        applyView({...state, plan: data});
      } catch {
        show(error, "网络异常，下锅请求未送达。");
      } finally {
        updateControls();
      }
    });

    const retrieveBtn = element("button", "dish-action-btn dish-btn-retrieve", "🥢 拿取");
    retrieveBtn.type = "button";
    retrieveBtn.addEventListener("click", async () => {
      unlockAudio();
      show(error, "");
      retrievingTag = item.food_tag_id;
      retrievingUntil = Date.now() + 3000;
      retrieveBtn.disabled = true;
      retrieveBtn.textContent = "🥢 拿取中…";
      setStickyNotice(`已下发拿取「${item.name}」任务…`);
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
          show(error, data.message || `拿取「${item.name}」未受理`);
        }
      } catch {
        retrievingTag = null;
        show(error, `下发拿取「${item.name}」失败`);
      } finally {
        updateControls();
      }
    });

    actions.append(cookBtn, retrieveBtn);
    card.append(top, timerArea, actions);
    dishCards.set(item.food_tag_id, {
      card, statusPill, stepperWrap, secReadout, minusBtn, plusBtn,
      countdownWrap, countdownNum, countdownSub, progressFill,
      cookBtn, retrieveBtn, forceDelBtn,
    });
    menuItems.append(card);
  }
  menuItems.setAttribute("aria-busy", "false");
  show(byId("menu-message"), list.length ? "" : "暂无食材，请点击「✨ AI 识菜」或「⚙ 配置菜品」添加。");
  show(byId("menu-count"), `${ingredients.size} 道`);
  twinViewer?.setMenu(ingredients);
  menuLoaded = true;
  renderedPlan = "";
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

if (order && dialog) {
  order.addEventListener("submit", event => {
    event.preventDefault();
    if (start?.disabled) return;
    const summary = byId("confirm-items");
    summary.replaceChildren(...draft.map(item =>
      element("li", "", `${foodName(item.food_tag_id)} · ${formatTime(item.cook_seconds)}`)));
    dialog.returnValue = "cancel";
    dialog.showModal();
  });

  dialog.addEventListener("close", () => {
    if (dialog.returnValue !== "confirm" || start?.disabled) return;
    unlockAudio();
    send("/api/plan", {
      plan_id: makeId(),
      items: draft.map(item => ({...item, task_id: makeId()})),
    });
  });
}

if (cookAllBtn) {
  cookAllBtn.addEventListener("click", async () => {
    const planItems = state.plan?.items ?? [];
    const targets = Array.from(ingredients.values()).filter(item => {
      const cur = [...planItems].reverse().find(x => x.food_tag_id === item.food_tag_id);
      return !(cur && inPotStatuses.has(cur.status));
    });
    if (!targets.length) return;
    show(error, "");
    cookAllBtn.disabled = true;
    let added = 0;
    let lastPlan = state.plan;
    for (const item of targets) {
      const secs = dishCookSeconds.get(item.food_tag_id) ?? item.cook_seconds;
      try {
        const resp = await fetch("/api/dish/cook", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({food_tag_id: item.food_tag_id, cook_seconds: secs}),
          signal: AbortSignal.timeout(5000),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok) {
          added += 1;
          lastPlan = data;
        } else {
          show(error, data.message || `「${item.name}」入队失败`);
          break;
        }
      } catch {
        show(error, "网络异常，一键下锅未完成。");
        break;
      }
    }
    if (added > 0) {
      setStickyNotice(`已一键下锅 ${added} 道食材，将依次入锅并到点自动取出！`, 3200);
      applyView({...state, plan: lastPlan});
    } else {
      updateControls();
    }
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

if (retry) {
  retry.addEventListener("click", () => {
    if (retry.disabled) return;
    if (pendingPlan) send("/api/plan", pendingPlan);
    else if (state.status === "unconfirmed") {
      send("/api/start", {task_id: state.task_id, food_tag_id: state.food_tag_id});
    }
  });
}

if (cancelPending) {
  cancelPending.addEventListener("click", () => {
    if (state.plan && window.confirm("取消本轮尚未下锅的食材？")) {
      send("/api/plan/cancel", {plan_id: state.plan.plan_id});
    }
  });
}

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
const aiScanSwapBtn = byId("ai-scan-swap");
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
  const rowCount = aiScanRows ? aiScanRows.querySelectorAll(".ai-scan-row").length : 0;
  const hasRows = rowCount > 0;
  if (aiScanApplyBtn) aiScanApplyBtn.disabled = scanningMenu || !hasRows;
  if (aiScanRetryBtn) aiScanRetryBtn.disabled = scanningMenu;
  if (aiScanSwapBtn) {
    aiScanSwapBtn.hidden = rowCount < 2;
    aiScanSwapBtn.disabled = scanningMenu;
  }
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
  setAiScanStatus("智能识别中，请稍候…");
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
    if (aiScanModel) {
      aiScanModel.hidden = true;
    }
    if (!resp.ok) {
      setAiScanStatus(data.message || "AI 识菜失败，请检查相机视野与 API 配置后重试。", true);
      return;
    }
    renderAiScanRows(data.items || []);
    setAiScanStatus(data.message || "识别完成，可微调菜名或秒数后点击「确认更新菜单」。");
  } catch (err) {
    const msg = err?.name === "TimeoutError"
      ? "智能识别超时（请检查机械臂是否到位及网络连接）"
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
if (aiScanSwapBtn) {
  aiScanSwapBtn.addEventListener("click", () => {
    const rows = Array.from(aiScanRows?.querySelectorAll(".ai-scan-row") || []);
    if (rows.length < 2) return;
    const payloads = rows.map(r => ({
      name: r.querySelector(".ai-scan-name")?.value || "",
      sec: r.querySelector(".ai-scan-sec")?.value || "15",
      reason: r.querySelector(".ai-scan-reason")?.textContent || "",
    }));
    payloads.push(payloads.shift());
    rows.forEach((r, idx) => {
      const n = r.querySelector(".ai-scan-name");
      const s = r.querySelector(".ai-scan-sec");
      const rs = r.querySelector(".ai-scan-reason");
      if (n) n.value = payloads[idx].name;
      if (s) s.value = payloads[idx].sec;
      if (rs) rs.textContent = payloads[idx].reason;
    });
    setAiScanStatus("已互换各 Tag 对应的菜品与秒数，请确认后点击「确认更新菜单」。");
  });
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
  if (twinHardware) {
    const isLive = data?.source === "live" && Boolean(data?.arm?.connected);
    twinHardware.textContent = isLive
      ? "机械臂在线 · CAN"
      : (data?.source === "simulated" ? "模拟模式" : "等待机械臂连接");
    twinHardware.dataset.live = String(isLive);
  }
  if (cameraStatusBadge) {
    const imgOk = Boolean(data?.camera?.image_ok);
    const detOk = Boolean(data?.camera?.detect_ready);
    const isOffline = data?.source === "offline";
    if (isOffline) {
      cameraStatusBadge.textContent = "⚠️ 视觉后端离线";
      cameraStatusBadge.dataset.state = "err";
    } else if (data?.source === "simulated") {
      cameraStatusBadge.textContent = "📷 模拟相机";
      cameraStatusBadge.dataset.state = "ok";
    } else if (imgOk && detOk) {
      cameraStatusBadge.textContent = "📷 相机在线";
      cameraStatusBadge.dataset.state = "ok";
    } else if (imgOk && !detOk) {
      cameraStatusBadge.textContent = "⚠️ 相机在线 · 检测未就绪";
      cameraStatusBadge.dataset.state = "warn";
    } else {
      cameraStatusBadge.textContent = "⚠️ 相机掉线 / 重连中";
      cameraStatusBadge.dataset.state = "err";
    }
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
    twinTagChips.hidden = true;
    twinTagChips.replaceChildren();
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

if (monitorPanel && twinThemeBtns.length) {
  twinThemeBtns.forEach(btn => {
    btn.addEventListener("click", () => {
      monitorPanel.dataset.theme = btn.dataset.themeChoice || "light";
      twinThemeBtns.forEach(b => b.setAttribute("aria-pressed", String(b === btn)));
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
  window.setTimeout(pollTelemetry, document.hidden ? 800 : 200);
}

window.setInterval(updateOvertimeLabels, 1000);
poll();
pollTelemetry();
