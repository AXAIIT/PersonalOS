"use strict";

const paperEditor = document.querySelector("#entry-form");
const paperImport = paperEditor?.querySelector("[data-paper-import]");
if (paperImport) {
  const identifier = paperImport.querySelector("#paper-identifier");
  const useMetadata = paperImport.querySelector("[data-import-button]");
  const status = paperImport.querySelector("[data-import-status]");
  const existing = paperImport.querySelector("[data-import-existing]");
  useMetadata.hidden = false;

  identifier.addEventListener("keydown", (event) => {
    if (event.key === "Enter") {
      event.preventDefault();
      useMetadata.click();
    }
  });
  useMetadata.addEventListener("click", async () => {
    const value = identifier.value.trim();
    if (!value) {
      status.textContent = "请先输入 DOI 或 arXiv 编号。";
      identifier.focus();
      return;
    }
    useMetadata.disabled = true;
    existing.hidden = true;
    status.textContent = "正在获取书目…";
    try {
      const body = new URLSearchParams({identifier: value, current: paperImport.dataset.current});
      const response = await fetch(paperImport.dataset.paperImport, {
        method: "POST", body,
        headers: {Accept: "application/json", "X-CSRFToken": paperEditor.elements.csrfmiddlewaretoken.value},
        signal: AbortSignal.timeout(15000),
      });
      const result = await response.json();
      if (!response.ok) throw new Error(result.error);
      for (const [key, value] of Object.entries(result.fields)) {
        const input = paperEditor.elements.namedItem(key);
        if (input && !input.value.trim() && value !== null) input.value = value;
      }
      status.textContent = "已补全可用的空字段，请核对书目信息后保存。";
      if (result.existing) {
        existing.href = result.existing;
        existing.hidden = false;
        status.textContent = "这个标识已经收录，可以打开原条目核对。";
      }
    } catch (error) {
      status.textContent = error instanceof Error && error.message && /^[\u4e00-\u9fff]/.test(error.message)
        ? error.message : "暂时无法补全书目，已保留输入，可以继续手工填写。";
    } finally {
      useMetadata.disabled = false;
    }
  });
}

for (const rowset of document.querySelectorAll("[data-paper-rows]")) {
  const list = rowset.querySelector("[data-row-list]");
  const add = rowset.querySelector("[data-add-row]");
  const total = document.getElementById("id_" + rowset.dataset.paperRows + "-TOTAL_FORMS");
  const template = rowset.querySelector("template");
  const refresh = () => {
    for (const row of list.children) row.classList.toggle("paper-row-removed", row.querySelector('[name$="-DELETE"]').checked);
    add.disabled = list.querySelectorAll("[data-editor-row]:not(.paper-row-removed)").length >= Number(rowset.dataset.maximum);
  };
  add.hidden = false;
  refresh();
  list.addEventListener("change", refresh);
  add.addEventListener("click", () => {
    list.insertAdjacentHTML("beforeend", template.innerHTML.replaceAll("__prefix__", total.value));
    total.value = Number(total.value) + 1;
    refresh();
    list.lastElementChild.querySelector("input, select")?.focus();
  });
}
