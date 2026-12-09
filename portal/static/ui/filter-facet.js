"use strict";

let activeFacet;

function enhanceFacet(facet, control, label) {
  const trigger = facet.querySelector(".facet-trigger");
  const popover = facet.querySelector(".facet-popover");
  const search = facet.querySelector(".facet-search");
  const options = facet.querySelector(".facet-options");
  const empty = facet.querySelector(".facet-empty");
  const value = trigger.querySelector("span");
  const fieldName = label.textContent.trim().replace(/\s*\*$/, "");
  label.id ||= control.id + "-label";
  value.id = control.id + "-value";
  popover.id = control.id + "-options";
  trigger.setAttribute("aria-controls", popover.id);
  trigger.setAttribute("aria-labelledby", `${label.id} ${value.id}`);
  popover.setAttribute("aria-labelledby", label.id);
  search.setAttribute("aria-label", `搜索${fieldName}选项`);
  search.placeholder = `搜索${fieldName}…`;
  const buttons = [];
  function update() {
    const selected = control.selectedOptions;
    value.textContent = control.multiple ? (selected.length ? `已选 ${selected.length} 项` : `选择${fieldName}`)
      : selected[0]?.textContent || "请选择";
    facet.classList.toggle("facet-active", facet.hasAttribute("data-filter-facet") && control.value !== "");
    trigger.removeAttribute("aria-invalid");
    facet.querySelector(".facet-error")?.remove();
    buttons.forEach((button, index) => button.setAttribute("aria-pressed", String(Boolean(control.options[index]?.selected))));
  }
  function resetSearch() {
    search.value = "";
    filterOptions();
  }
  function filterOptions() {
    const query = search.value.normalize("NFKC").trim().toLocaleLowerCase();
    for (const button of buttons) button.hidden = !button.dataset.label.toLocaleLowerCase().includes(query);
    empty.hidden = buttons.some(button => !button.hidden);
  }
  function close(focus) {
    if (activeFacet?.element === facet) activeFacet = undefined;
    popover.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (focus) trigger.focus();
  }
  function align() {
    popover.style.removeProperty("--facet-shift");
    const triggerBox = trigger.getBoundingClientRect();
    const below = window.innerHeight - triggerBox.bottom;
    const above = triggerBox.top;
    popover.classList.toggle("facet-above", below < 270 && above > below);
    popover.style.setProperty("--facet-space", Math.max(60, (popover.classList.contains("facet-above") ? above : below) - 66) + "px");
    const {left, right} = popover.getBoundingClientRect();
    const shift = left < 10 ? 10 - left : Math.min(0, document.documentElement.clientWidth - 10 - right);
    popover.style.setProperty("--facet-shift", shift + "px");
  }
  function open(focusOptions) {
    activeFacet?.close(false);
    activeFacet = {element: facet, align, close};
    resetSearch();
    popover.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    align();
    if (focusOptions) (buttons.find(button => button.dataset.value === control.value) || buttons[0])?.focus();
    else if (!search.hidden) search.focus();
  }
  function addOption(option) {
    const button = document.createElement("button");
    const name = document.createElement("span");
    button.type = "button";
    button.className = "facet-option";
    button.dataset.value = option.value;
    button.dataset.label = option.textContent.normalize("NFKC");
    name.textContent = option.textContent;
    button.disabled = option.disabled;
    button.append(name);
    if (option.dataset.cover) {
      const cover = document.createElement("img");
      cover.className = "facet-cover";
      cover.src = "/files/" + encodeURIComponent(option.dataset.cover) + "/";
      cover.alt = "";
      cover.loading = "lazy";
      button.prepend(cover);
    }
    if (option.dataset.count) {
      const count = document.createElement("small");
      count.textContent = option.dataset.count;
      button.append(count);
    }
    button.addEventListener("click", () => {
      if (control.multiple || !option.selected) {
        option.selected = !option.selected;
        control.dispatchEvent(new Event("change", {bubbles: true}));
      }
      if (!control.multiple) close(true);
    });
    options.append(button);
    buttons.push(button);
  }
  function rebuildOptions() {
    buttons.length = 0;
    options.replaceChildren();
    for (const option of control.options) addOption(option);
    search.hidden = buttons.length <= 10;
    trigger.disabled = control.disabled || !buttons.length;
    update();
    filterOptions();
  }
  search.addEventListener("input", filterOptions);
  label.htmlFor = trigger.id = control.id + "-button";
  control.hidden = true;
  trigger.hidden = false;
  rebuildOptions();
  if (control.hasAttribute("data-recipe-asset-options")) {
    new MutationObserver(rebuildOptions).observe(control, {childList: true});
  }
  control.addEventListener("change", update);
  control.addEventListener("invalid", event => {
    event.preventDefault();
    if (!facet.querySelector(".facet-error")) {
      const error = document.createElement("p");
      error.className = "facet-error";
      error.setAttribute("role", "alert");
      error.textContent = `请选择${fieldName}。`;
      trigger.setAttribute("aria-invalid", "true");
      facet.append(error);
    }
    if (activeFacet?.element !== facet) open(false);
    if (search.hidden) trigger.focus();
  });
  trigger.addEventListener("click", () => popover.hidden ? open(false) : close(false));
  trigger.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      open(true);
    }
  });
  facet.addEventListener("keydown", event => {
    if (popover.hidden) return;
    if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    }
    if (!["ArrowUp", "ArrowDown", "Home", "End"].includes(event.key) || event.target === trigger) return;
    if (event.target === search && event.key !== "ArrowDown") return;
    event.preventDefault();
    const visible = buttons.filter(button => !button.hidden && !button.disabled);
    const current = visible.indexOf(document.activeElement);
    const index = event.key === "Home" ? 0 : event.key === "End" ? visible.length - 1
      : (current + (event.key === "ArrowDown" ? 1 : -1) + visible.length) % visible.length;
    visible[index]?.focus();
  });
  facet.addEventListener("focusout", event => {
    if (event.relatedTarget && !facet.contains(event.relatedTarget)) close(false);
  });
}

document.addEventListener("pointerdown", event => {
  if (activeFacet && !activeFacet.element.contains(event.target)) activeFacet.close(false);
});
window.addEventListener("resize", () => activeFacet?.align());

for (const facet of document.querySelectorAll("[data-filter-facet]")) {
  enhanceFacet(facet, facet.querySelector("select"), facet.querySelector("label"));
}

const recipeSelectTemplate = document.querySelector("#recipe-select-template");
if (recipeSelectTemplate) {
  function enhanceRecipeSelects(root) {
    for (const control of root.querySelectorAll("select[data-recipe-select]:not([hidden])")) {
      const label = control.labels[0];
      if (!label || !control.id) continue;
      const facet = document.createElement("div");
      facet.className = "filter-facet recipe-select";
      control.before(facet);
      facet.append(control, recipeSelectTemplate.content.cloneNode(true));
      enhanceFacet(facet, control, label);
    }
  }
  enhanceRecipeSelects(document);
  const form = document.querySelector(".recipe-editor");
  if (form) new MutationObserver(records => {
    for (const record of records) {
      for (const element of record.addedNodes) {
        if (element instanceof HTMLElement && element.matches("[data-row]")) enhanceRecipeSelects(element);
      }
    }
  }).observe(form, {childList: true, subtree: true});
}
