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
    pickers().forEach((picker) => { picker.value = preference; });
  }

  applyTheme();
  document.addEventListener("DOMContentLoaded", () => {
    applyTheme();
    pickers().forEach((picker) => {
      picker.closest(".theme-picker").hidden = false;
      picker.addEventListener("change", () => {
        preference = normalize(picker.value);
        try {
          localStorage.setItem(key, preference);
        } catch {
          // Keep the current selection for the lifetime of this document.
        }
        applyTheme();
      });
    });
  });
  system.addEventListener("change", applyTheme);
  window.addEventListener("storage", (event) => {
    if (event.key === key || event.key === null) {
      preference = normalize(event.newValue);
      applyTheme();
    }
  });
})();
