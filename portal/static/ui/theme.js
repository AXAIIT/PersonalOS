(() => {
  "use strict";

  const key = "personalos.theme";
  const system = window.matchMedia("(prefers-color-scheme: dark)");
  const choices = ["system", "light", "dark"];
  const normalize = (value) => choices.includes(value) ? value : "system";
  let preference = "system";
  try {
    preference = normalize(localStorage.getItem(key));
  } catch {
    // Restricted storage still allows a selection in this document.
  }

  const pickers = () => document.querySelectorAll("[data-theme-picker]");
  function applyTheme() {
    document.documentElement.dataset.theme = preference === "system"
      ? (system.matches ? "dark" : "light")
      : preference;
    pickers().forEach((picker) => {
      const trigger = picker.querySelector(".theme-trigger");
      picker.querySelectorAll("[data-theme-option]").forEach((option) => {
        const selected = option.dataset.themeOption === preference;
        option.setAttribute("aria-checked", String(selected));
        if (selected) {
          const label = option.textContent.trim();
          trigger.querySelector(".theme-current").textContent = label;
          trigger.querySelector(".theme-swatch").dataset.swatch = preference;
          trigger.setAttribute("aria-label", "选择主题，当前" + label);
        }
      });
    });
  }

  function setupPicker(picker) {
    const trigger = picker.querySelector(".theme-trigger");
    const menu = picker.querySelector(".theme-menu");
    const options = Array.from(menu.querySelectorAll("[data-theme-option]"));
    function closeMenu(restoreFocus = false) {
      menu.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      if (restoreFocus) trigger.focus();
    }
    function openMenu(target) {
      menu.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      target.focus();
    }
    trigger.addEventListener("click", () => {
      if (menu.hidden) openMenu(options.find((option) => option.dataset.themeOption === preference));
      else closeMenu();
    });
    trigger.addEventListener("keydown", (event) => {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        openMenu(event.key === "ArrowDown" ? options[0] : options[options.length - 1]);
      }
    });
    menu.addEventListener("keydown", (event) => {
      const current = options.indexOf(document.activeElement);
      if (event.key === "Tab") {
        closeMenu(true);
        return;
      }
      if (event.key === "Escape") {
        event.preventDefault();
        closeMenu(true);
        return;
      }
      const targets = {
        ArrowDown: (current + 1) % options.length,
        ArrowUp: (current + options.length - 1) % options.length,
        Home: 0,
        End: options.length - 1,
      };
      if (Object.hasOwn(targets, event.key)) {
        event.preventDefault();
        options[targets[event.key]].focus();
      }
    });
    options.forEach((option) => option.addEventListener("click", () => {
      preference = normalize(option.dataset.themeOption);
      try {
        localStorage.setItem(key, preference);
      } catch {
        // Keep the current selection for the lifetime of this document.
      }
      applyTheme();
      closeMenu(true);
    }));
    document.addEventListener("pointerdown", (event) => {
      if (!menu.hidden && !picker.contains(event.target)) closeMenu();
    });
    picker.addEventListener("focusout", (event) => {
      if (!menu.hidden && event.relatedTarget && !picker.contains(event.relatedTarget)) closeMenu();
    });
    picker.hidden = false;
  }

  applyTheme();
  document.addEventListener("DOMContentLoaded", () => {
    applyTheme();
    pickers().forEach(setupPicker);
  });
  system.addEventListener("change", applyTheme);
  window.addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) {
      preference = normalize(event.newValue);
      applyTheme();
    }
  });
})();
