const purchaseForm = document.querySelector("[data-purchase-status]");
if (purchaseForm && window.fetch) {
  const list = purchaseForm.closest("#shopping-list");
  const selects = [...list.querySelectorAll("[data-purchase-row]")];
  const saved = new Map(selects.map(select => [select, select.value]));
  const feedback = purchaseForm.querySelector("[data-purchase-feedback]");
  const login = purchaseForm.querySelector("[data-purchase-login]");
  const button = purchaseForm.querySelector("button");
  const pending = document.querySelector("[data-saved-list][aria-current] [data-saved-pending]");
  let saving;

  function dirty() {
    return selects.some(select => saved.get(select) !== select.value);
  }

  function show(message, error = false) {
    feedback.textContent = message;
    feedback.toggleAttribute("data-purchase-error", error);
  }

  async function save(manual = false) {
    if (saving) return saving;
    if (!dirty()) {
      if (manual) show("所有状态均已保存。");
      return true;
    }
    const submitted = new Map(selects.map(select => [select, select.value]));
    const changes = Object.fromEntries(selects.filter(select => saved.get(select) !== submitted.get(select))
      .map(select => [select.dataset.purchaseRow, submitted.get(select)]));
    const formData = new FormData();
    for (const field of ["csrfmiddlewaretoken", "action", "list", "base_version"]) {
      formData.set(field, purchaseForm.elements.namedItem(field).value);
    }
    formData.set("selections", JSON.stringify(changes));
    button.disabled = true;
    show("正在保存状态…");
    saving = fetch(location.href, {method: "POST", body: formData, headers: {Accept: "application/json"}})
      .then(async response => {
        const result = await response.json();
        if (response.status === 401) {
          login.href = result.login_url;
          login.hidden = false;
          show("登录已失效，状态尚未保存。请重新登录。", true);
          return false;
        }
        if (!response.ok) throw new Error(result.error || "保存失败，请重试。");
        login.hidden = true;
        for (const version of list.querySelectorAll('[name="base_version"]')) version.value = result.version;
        for (const select of selects) {
          const value = result.statuses[select.dataset.purchaseRow];
          if (value === undefined) continue;
          saved.set(select, value);
          if (select.value === submitted.get(select) && select.value !== value) {
            select.value = value;
            select.dispatchEvent(new Event("change", {bubbles: true}));
          }
        }
        if (pending) pending.textContent = `${Object.values(result.statuses).filter(value => value === "pending").length} 项待买`;
        show(dirty() ? "还有更改待保存。" : manual ? "采购状态已更新。" : "采购状态已自动保存。");
        return true;
      })
      .catch(error => {
        show(error instanceof TypeError || error instanceof SyntaxError ? "暂时无法保存，选择已保留。" : error.message, true);
        return false;
      })
      .finally(() => {
        button.disabled = false;
        saving = null;
      });
    return saving;
  }

  purchaseForm.addEventListener("submit", event => {
    event.preventDefault();
    save(true);
  });
  list.addEventListener("change", event => {
    if (event.target.matches("[data-purchase-row]")) {
      event.target.closest(".recipe-purchase-row").dataset.state = event.target.value;
      if (!saving) show(dirty() ? "有更改待保存。" : "所有状态均已保存。");
    }
  });
  for (const form of list.querySelectorAll("form:not([data-purchase-status])")) {
    form.addEventListener("submit", async event => {
      if (!saving && !dirty()) return;
      event.preventDefault();
      if (await save()) form.requestSubmit(event.submitter || undefined);
    });
  }
  feedback.hidden = false;
  setInterval(save, 60000);
}
