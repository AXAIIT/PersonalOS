(() => {
  const form = document.querySelector("#entry-form");
  if (!form) return;
  const csrf = form.elements.csrfmiddlewaretoken.value;
  const terms = value => value.split(/[,，、;；\n]+/).map(part => part.trim()).filter(Boolean);
  const keyOf = value => value.normalize("NFKC").trim().replace(/\s+/g, " ").toLowerCase();
  for (const group of form.querySelectorAll("[data-recipe-taxonomy]")) {
    const field = group.querySelector("[data-taxonomy-value]");
    const choices = group.querySelector("[data-taxonomy-choices]");
    const input = group.querySelector("[data-taxonomy-new]");
    const status = group.querySelector("[data-taxonomy-status]");
    const inputs = () => [...choices.querySelectorAll("input[type=checkbox]")];

    function choice(value) {
      const existing = inputs().find(input => keyOf(input.value) === keyOf(value));
      if (existing) return existing;
      const label = document.createElement("label");
      label.className = "recipe-check";
      const checkbox = Object.assign(document.createElement("input"), {type: "checkbox", value});
      const text = document.createElement("span");
      text.textContent = value;
      label.append(checkbox, text);
      choices.append(label);
      return checkbox;
    }
    function readValue() {
      inputs().forEach(input => { input.checked = false; });
      for (const value of terms(field.value)) choice(value).checked = true;
    }
    function writeValue() {
      const value = inputs().filter(input => input.checked).map(input => input.value).join("、");
      if (field.maxLength > 0 && [...value].length > field.maxLength) {
        status.textContent = `所选内容最多 ${field.maxLength} 字。`;
        readValue();
        return false;
      }
      field.value = value;
      status.textContent = "";
      return true;
    }
    function addTerms() {
      const newTerms = terms(input.value);
      if (!newTerms.length) {
        status.textContent = "请输入名称。";
        return;
      }
      for (const value of newTerms) choice(value).checked = true;
      if (writeValue()) input.value = "";
    }
    choices.addEventListener("change", writeValue);
    field.addEventListener("change", readValue);
    group.querySelector("[data-taxonomy-add]").addEventListener("click", addTerms);
    input.addEventListener("keydown", event => {
      if (event.key !== "Enter" || event.isComposing) return;
      event.preventDefault();
      addTerms();
    });
    readValue();
    group.querySelector("[data-taxonomy-fallback]").hidden = true;
    group.querySelector("[data-taxonomy-controls]").hidden = false;
  }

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
              if (input.type === "checkbox") input.checked = Boolean(value);
              else input.value = value;
              if (input.matches("select")) input.dispatchEvent(new Event("change", {bubbles: true}));
            }
          }
        });
      },
    });
  }

  function fillFields(fields) {
    for (const [key, value] of Object.entries(fields)) {
      const field = form.elements[key];
      if (!field || field.value.trim() || value === null || value === "") continue;
      if (key === "body") {
        const surface = field.closest("[data-rich-field]").querySelector(".rich-surface");
        if (surface && field.hidden) {
          surface.replaceChildren(...value.split("\n").map(line => {
            const paragraph = document.createElement("p");
            paragraph.textContent = line;
            return paragraph;
          }));
          surface.dispatchEvent(new Event("input", {bubbles: true}));
          continue;
        }
      }
      field.value = value;
      field.dispatchEvent(new Event("change", {bubbles: true}));
    }
    sets.get("ingredient")?.fill(fields.ingredients || []);
    sets.get("step")?.fill(fields.steps || []);
  }

  const textPanel = form.querySelector("[data-text-import-url]");
  if (textPanel) {
    const input = textPanel.querySelector("[data-text-import-input]");
    const status = textPanel.querySelector("[data-text-import-status]");
    const button = textPanel.querySelector("[data-import-text]");
    textPanel.querySelector("[data-copy-recipe-example]").addEventListener("click", async () => {
      const copy = textPanel.querySelector("[data-recipe-example-copy]");
      try {
        await navigator.clipboard.writeText(input.placeholder);
        copy.hidden = true;
        status.textContent = "已复制示例。";
      } catch {
        copy.value = input.placeholder;
        copy.hidden = false;
        copy.focus();
        copy.select();
        status.textContent = "示例已选中，可直接复制。";
      }
    });
    button.addEventListener("click", async () => {
      if (!input.value.trim()) {
        status.textContent = "请粘贴或输入菜谱文本。";
        return;
      }
      button.disabled = true;
      status.textContent = "正在检查格式…";
      try {
        const response = await fetch(textPanel.dataset.textImportUrl, {
          method: "POST", headers: {Accept: "application/json"},
          body: new URLSearchParams({text: input.value, csrfmiddlewaretoken: csrf}),
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.error || "请重新登录后操作。");
        fillFields(data.fields);
        if (data.fields.source_url && form.elements.source_url.value === data.fields.source_url) {
          form.elements.imported.checked = true;
        }
        status.textContent = "已将内容填入空白处。请核对后保存草稿。";
      } catch (error) {
        status.textContent = error instanceof SyntaxError ? "读取失败，请重新登录后重试。" : error.message;
      } finally {
        button.disabled = false;
      }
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
        body: new URLSearchParams({url, current: panel.dataset.current, csrfmiddlewaretoken: csrf}),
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
          fillFields(result);
          form.elements.imported.checked = true;
          form.elements.public_use.checked = false;
          if (source.value.trim() === url) form.elements.canonical_url.value = data.canonical_url;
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
