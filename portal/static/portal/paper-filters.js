"use strict";

const paperQuery = document.querySelector('.paper-query input[name="q"]');
paperQuery.addEventListener("input", () => {
  const value = paperQuery.value.trim();
  for (const tab of document.querySelectorAll(".paper-tabs a:not([aria-current])")) {
    const destination = new URL(tab.href);
    if (value) destination.searchParams.set("q", value);
    else destination.searchParams.delete("q");
    tab.href = destination;
  }
});

for (const facet of document.querySelectorAll("[data-paper-facet]")) {
  const control = facet.querySelector("select");
  const trigger = facet.querySelector(".facet-trigger");
  const popover = facet.querySelector(".facet-popover");
  const search = facet.querySelector(".facet-search");
  const options = facet.querySelector(".facet-options");
  const empty = facet.querySelector(".facet-empty");
  const label = facet.querySelector("label");
  const buttons = [];
  function update() {
    trigger.querySelector("span").textContent = control.selectedOptions[0].textContent;
    facet.classList.toggle("facet-active", control.value !== "");
    for (const button of buttons) button.setAttribute("aria-pressed", String(button.dataset.value === control.value));
  }
  function resetSearch() {
    search.value = "";
    filterOptions();
  }
  function filterOptions() {
    const query = search.value.trim().toLocaleLowerCase();
    for (const button of buttons) button.hidden = !button.dataset.label.toLocaleLowerCase().includes(query);
    empty.hidden = buttons.some(button => !button.hidden);
  }
  function close(focus) {
    popover.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
    if (focus) trigger.focus();
  }
  function align() {
    popover.style.removeProperty("--facet-shift");
    const {left, right} = popover.getBoundingClientRect();
    const shift = left < 10 ? 10 - left : Math.min(0, document.documentElement.clientWidth - 10 - right);
    popover.style.setProperty("--facet-shift", shift + "px");
  }
  function open(focusOptions) {
    resetSearch();
    popover.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    align();
    if (focusOptions) (buttons.find(button => button.dataset.value === control.value) || buttons[0]).focus();
    else if (!search.hidden) search.focus();
  }
  for (const option of control.options) {
    const button = document.createElement("button");
    const name = document.createElement("span");
    button.type = "button";
    button.className = "facet-option";
    button.dataset.value = option.value;
    button.dataset.label = name.textContent = option.textContent;
    button.append(name);
    if (option.dataset.count) {
      const count = document.createElement("small");
      count.textContent = option.dataset.count + " 篇";
      button.append(count);
    }
    button.addEventListener("click", () => {
      control.value = option.value;
      update();
      close(true);
    });
    options.append(button);
    buttons.push(button);
  }
  search.hidden = buttons.length <= 10;
  search.addEventListener("input", filterOptions);
  trigger.disabled = control.disabled;
  label.htmlFor = trigger.id = control.id + "-button";
  control.hidden = true;
  trigger.hidden = false;
  update();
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
    const visible = buttons.filter(button => !button.hidden);
    const current = visible.indexOf(document.activeElement);
    const index = event.key === "Home" ? 0 : event.key === "End" ? visible.length - 1
      : (current + (event.key === "ArrowDown" ? 1 : -1) + visible.length) % visible.length;
    visible[index]?.focus();
  });
  facet.addEventListener("focusout", event => {
    if (event.relatedTarget && !facet.contains(event.relatedTarget)) close(false);
  });
  document.addEventListener("pointerdown", event => {
    if (!facet.contains(event.target)) close(false);
  });
  window.addEventListener("resize", () => { if (!popover.hidden) align(); });
}
