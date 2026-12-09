(() => {
  const form = document.querySelector("#entry-form");
  if (!form) return;
  const cover = form.elements.cover;
  cover?.addEventListener("change", () => {
    const image = form.querySelector("[data-cover-preview]");
    const empty = form.querySelector("[data-cover-empty]");
    image.hidden = !cover.value;
    empty.hidden = Boolean(cover.value);
    if (cover.value) image.src = "/files/" + encodeURIComponent(cover.value) + "/";
    else image.removeAttribute("src");
  });

  const sets = new Map();
  for (const section of form.querySelectorAll("[data-formset]")) {
    const prefix = section.dataset.formset;
    const rows = section.querySelector("[data-rows]");
    const total = section.querySelector('[name$="-TOTAL_FORMS"]');

    function add() {
      if (Number(total.value) >= 101) return null;
      const template = section.querySelector("template");
      const fragment = template.content.cloneNode(true);
      for (const element of fragment.querySelectorAll("[name], [id], [for]")) {
        for (const attribute of ["name", "id", "for"]) {
          const value = element.getAttribute(attribute);
          if (value) element.setAttribute(attribute, value.replaceAll("__prefix__", total.value));
        }
      }
      const row = fragment.querySelector("[data-row]");
      rows.append(fragment);
      total.value = Number(total.value) + 1;
      return row;
    }

    function inputs(row) {
      return [...row.querySelectorAll("input, select, textarea")].filter(
        field => field.name && !field.name.match(/-(ORDER|DELETE|id)$/)
      );
    }

    function filled(row) {
      return inputs(row).some(field => field.type === "checkbox" ? field.checked : field.value.trim());
    }

    function order() {
      [...rows.children].filter(row => !row.hidden && filled(row)).forEach((row, index) => {
        row.querySelector('[name$="-ORDER"]').value = index + 1;
      });
    }

    section.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (!button) return;
      if (button.hasAttribute("data-add")) {
        const row = add();
        if (row) inputs(row)[0]?.focus();
        return;
      }
      const row = button.closest("[data-row]");
      if (!row) return;
      if (button.hasAttribute("data-remove")) {
        row.querySelector('[name$="-DELETE"]').checked = true;
        row.hidden = true;
        section.querySelector("[data-add]").focus();
      }
      if (button.hasAttribute("data-move")) {
        const visible = [...rows.children].filter(item => !item.hidden);
        const direction = Number(button.dataset.move);
        const peer = visible[visible.indexOf(row) + direction];
        if (peer) {
          if (direction < 0) peer.before(row);
          else peer.after(row);
          button.focus();
        }
      }
      order();
    });
    form.addEventListener("submit", order);
    sets.set(prefix, {
      fill(values) {
        if ([...rows.children].some(row => !row.hidden && filled(row))) return;
        values.forEach(fields => {
          const row = [...rows.children].find(item => !item.hidden && !filled(item)) || add();
          if (!row) return;
          for (const [key, value] of Object.entries(fields)) {
            const input = row.querySelector(`[name$="-${key}"]`);
            if (input) {
              input.value = value;
              if (input.matches("select")) input.dispatchEvent(new Event("change", {bubbles: true}));
            }
          }
        });
      },
    });
  }

  const panel = form.querySelector("[data-import-url]");
  if (!panel) return;
  const status = panel.querySelector("[data-import-status]");
  const candidates = panel.querySelector("[data-candidates]");
  const existing = panel.querySelector("[data-existing]");
  const source = form.elements.source_url;
  const importButton = panel.querySelector("[data-import]");
  source.addEventListener("input", () => { form.elements.canonical_url.value = ""; });

  importButton.addEventListener("click", async () => {
    const url = panel.querySelector("[data-import-input]").value.trim() || source.value.trim();
    if (!url) {
      status.textContent = "请输入菜谱网址。";
      return;
    }
    if (!source.value) source.value = url;
    importButton.disabled = true;
    status.textContent = "正在读取网页…";
    candidates.replaceChildren();
    existing.hidden = true;
    try {
      const response = await fetch(panel.dataset.importUrl, {
        method: "POST", headers: {Accept: "application/json"},
        body: new URLSearchParams({url, current: panel.dataset.current,
          csrfmiddlewaretoken: form.elements.csrfmiddlewaretoken.value}),
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.error);
      if (data.existing) {
        existing.href = data.existing;
        existing.hidden = false;
      }
      status.textContent = data.recipes.length ? "选择要填入表单的菜谱。" : "未找到标准菜谱数据，可保留链接并手工录入。";
      for (const result of data.recipes) {
        const button = document.createElement("button");
        button.type = "button";
        button.textContent = result.title;
        button.addEventListener("click", () => {
          for (const [key, value] of Object.entries(result)) {
            const field = form.elements[key];
            if (field && !field.value && value !== null) {
              field.value = value;
              if (field.matches("select")) field.dispatchEvent(new Event("change", {bubbles: true}));
            }
          }
          form.elements.imported.checked = true;
          form.elements.public_use.checked = false;
          if (source.value.trim() === url) form.elements.canonical_url.value = data.canonical_url;
          sets.get("ingredient").fill(result.ingredients);
          sets.get("step").fill(result.steps);
          status.textContent = "已补入空白处。请核对内容、食材名称和用量，再保存草稿。";
          candidates.replaceChildren();
        });
        candidates.append(button);
      }
    } catch (error) {
      status.textContent = error.message || "导入失败，可保留链接后手工录入。";
    } finally {
      importButton.disabled = false;
    }
  });
})();
