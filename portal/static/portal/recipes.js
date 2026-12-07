(() => {
  const recipe = document.querySelector("[data-recipe-key]");
  if (!recipe) return;
  const key = `personalos:recipe:${recipe.dataset.recipeKey}`;
  let state;
  try {
    state = JSON.parse(sessionStorage.getItem(key)) || {};
  } catch {
    state = {};
  }
  state.checked ??= {};
  state.timers ??= [];
  function save() {
    try { sessionStorage.setItem(key, JSON.stringify(state)); } catch { /* optional browser storage */ }
  }

  for (const input of recipe.querySelectorAll("[data-ingredient]")) {
    input.checked = Boolean(state.checked[input.dataset.ingredient]);
    input.addEventListener("change", () => {
      state.checked[input.dataset.ingredient] = input.checked;
      save();
    });
  }
  if (!recipe.hasAttribute("data-cooking")) return;

  const steps = [...recipe.querySelectorAll("[data-step]")];
  if (!steps.length) return;
  const controls = recipe.querySelector("[data-controls]");
  const directions = [...controls.querySelectorAll("button")];
  const progress = recipe.querySelector("[data-progress]");
  const timerForm = recipe.querySelector("[data-custom-timer]");
  const timers = recipe.querySelector("[data-timers]");
  const status = recipe.querySelector("[data-timer-status]");
  const awake = recipe.querySelector("[data-awake]");
  controls.hidden = false;
  timerForm.hidden = false;
  function showStep(index) {
    state.step = Math.min(Math.max(index, 0), steps.length - 1);
    steps.forEach((step, position) => { step.hidden = position !== state.step; });
    progress.textContent = `第 ${state.step + 1} 步，共 ${steps.length} 步`;
    directions[0].disabled = state.step === 0;
    directions[1].disabled = state.step === steps.length - 1;
    save();
  }
  directions.forEach(button => button.addEventListener("click", () => showStep(state.step + Number(button.dataset.stepMove))));
  showStep(state.step || 0);

  function remaining(timer) {
    return timer.end ? Math.max(0, Math.ceil((timer.end - Date.now()) / 1000)) : timer.seconds;
  }
  function tick() {
    state.timers.forEach((timer, index) => {
      const seconds = remaining(timer);
      timers.children[index].querySelector("time").textContent =
        `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
      if (!seconds && timer.end) {
        timer.end = null;
        timer.seconds = 0;
        timers.children[index].querySelector("button").disabled = true;
        status.textContent = `${timer.label}计时结束。`;
        save();
      }
    });
  }
  function renderTimers() {
    timers.replaceChildren();
    for (const [index, timer] of state.timers.entries()) {
      const row = document.createElement("div");
      const name = document.createElement("span");
      const clock = document.createElement("time");
      const toggle = document.createElement("button");
      const cancel = document.createElement("button");
      name.textContent = timer.label;
      toggle.type = cancel.type = "button";
      toggle.className = cancel.className = "button";
      toggle.textContent = timer.end ? "暂停" : "继续";
      toggle.disabled = !remaining(timer);
      cancel.textContent = "移除";
      toggle.addEventListener("click", () => {
        if (timer.end) {
          timer.seconds = remaining(timer);
          timer.end = null;
        } else timer.end = Date.now() + timer.seconds * 1000;
        save();
        renderTimers();
      });
      cancel.addEventListener("click", () => {
        state.timers.splice(index, 1);
        save();
        renderTimers();
      });
      row.append(name, clock, toggle, cancel);
      timers.append(row);
    }
    tick();
  }
  function start(seconds, label) {
    if (!Number.isInteger(seconds) || seconds < 1 || seconds > 86400) return;
    if (state.timers.length >= 12) {
      status.textContent = "请先移除一个计时器。";
      return;
    }
    state.timers.push({label, seconds, end: Date.now() + seconds * 1000});
    save();
    renderTimers();
  }
  for (const button of recipe.querySelectorAll("[data-timer]")) {
    button.addEventListener("click", () => start(Number(button.dataset.timer), button.dataset.label));
  }
  timerForm.addEventListener("submit", event => {
    event.preventDefault();
    start(timerForm.querySelector("input").valueAsNumber, `步骤 ${state.step + 1}`);
  });
  renderTimers();
  setInterval(tick, 500);

  let lock;
  let wantsWake = false;
  async function wake() {
    if (!wantsWake || document.visibilityState !== "visible" || lock) return;
    try {
      lock = await navigator.wakeLock.request("screen");
      lock.addEventListener("release", () => { lock = null; });
    } catch {
      wantsWake = false;
      awake.textContent = "保持屏幕常亮";
      status.textContent = "浏览器暂时无法保持屏幕常亮。";
    }
  }
  if (navigator.wakeLock) {
    awake.hidden = false;
    awake.addEventListener("click", async () => {
      wantsWake = !wantsWake;
      awake.textContent = wantsWake ? "关闭常亮" : "保持屏幕常亮";
      if (wantsWake) await wake();
      else if (lock) await lock.release();
    });
    document.addEventListener("visibilitychange", wake);
  }
})();
