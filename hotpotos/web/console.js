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
const resetMenuConfigBtn = byId("reset-menu-config");
const saveMenuConfigBtn = byId("save-menu-config");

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
  retreat: "撤离锅位", go_home: "回零位",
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

let state = {status: "idle", plan: null};
let connected = false;
let sending = false;
let pendingPlan = null;
let menuLoaded = false;
let potTagId = null;
let savingMenu = false;
let renderedPlan;
let revision = 0;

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
  show(byId("stage"), [
    stageLabels[state.stage] ?? state.stage,
    subStageLabels[state.sub_stage] ?? state.sub_stage,
  ].filter(Boolean).join(" · "));
  const step = Object.keys(stageLabels).indexOf(state.stage);
  const progress = byId("progress");
  progress.hidden = step < 0;
  if (step >= 0) progress.value = state.status === "succeeded" ? progress.max : step;
  show(byId("task-message"), [state.message, state.error_code].filter(Boolean).join(" · "));
  byId("task-detail").hidden = !state.task_id;
  show(byId("task-id"), state.task_id ? `任务 ID ${state.task_id}` : "");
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

function renderPlan() {
  const plan = state.plan?.items?.length ? state.plan : null;
  const armBusy = activeStatuses.has(state.status)
    || Boolean(plan?.items.some(item => armBusyStatuses.has(item.status)));
  const key = JSON.stringify({plan, armBusy});
  if (key !== renderedPlan) {
    renderedPlan = key;
    planLive.replaceChildren();
    for (const [index, item] of (plan?.items ?? []).entries()) {
      const {row, body, side} = planRow(item, index);
      row.dataset.state = item.status;
      const label = item.status === "queued" && plan.paused ? "已暂停" : statusLabels[item.status];
      const detail = item.message || (activeStatuses.has(item.status) ? stageLabels[item.stage] : "");
      if (detail && detail !== label) body.append(element("span", "hint", detail));
      const inactive = ["failed", "rejected", "skipped", "retrieved"].includes(item.status);
      const time = inactive ? "—" : formatTime(item.remaining_seconds ?? item.cook_seconds);
      side.append(element("strong", "plan-time", time), element("span", "hint", label));
      const rowBtns = element("div", "plan-item-btns");
      if (item.status === "timing" || item.status === "ready") {
        const retBtn = element("button", "secondary", "取出");
        retBtn.type = "button";
        retBtn.disabled = armBusy || sending;
        retBtn.addEventListener("click", async () => {
          retBtn.disabled = true;
          try {
            const resp = await fetch("/api/retrieve", {
              method: "POST",
              headers: {"Content-Type": "application/json"},
              body: JSON.stringify({task_id: makeId(), food_tag_id: item.food_tag_id}),
              signal: AbortSignal.timeout(5000),
            });
            const data = await resp.json().catch(() => ({}));
            show(byId("plan-notice"), data.message || `已下发取出 ${foodName(item.food_tag_id)} 任务`);
          } catch {
            show(byId("plan-notice"), `下发取出 ${foodName(item.food_tag_id)} 失败`);
          } finally {
            retBtn.disabled = false;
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
            applyView({...state, plan: data});
            show(byId("plan-notice"), `已移除「${foodName(item.food_tag_id)}」记录。`);
          } else {
            show(byId("plan-notice"), data?.message || "删除记录失败");
          }
        } catch {
          show(byId("plan-notice"), "网络异常，删除记录失败");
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
  planLive.hidden = !plan;
  byId("plan-empty").hidden = Boolean(plan || draft.length);
  const totalCount = (plan?.items.length ?? 0) + draft.length;
  byId("plan-count").textContent = `${totalCount} 道`;
  const due = plan?.items.filter(item => item.status === "ready").map(item => foodName(item.food_tag_id)) ?? [];
  show(byId("plan-notice"), [
    plan?.paused ? "本轮任务失败，待下锅食材已暂停。" : "",
    due.length ? `${due.join("、")}计时到点，请检查后取用。` : "",
  ].filter(Boolean).join(" "));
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

function renderMenuConfigRows() {
  if (!menuConfigRows) return;
  menuConfigRows.replaceChildren();
  for (const item of ingredients.values()) {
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
    const symbol = dishIcons.get(item.name) ?? (/牛|肉|羊|猪/.test(item.name) ? "🥩" :
      /菇|菌/.test(item.name) ? "🍄" : /菜|笋/.test(item.name) ? "🥬" : "🍲");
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
  send("/api/plan", {
    plan_id: makeId(),
    items: draft.map(item => ({...item, task_id: makeId()})),
  });
});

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

poll();
