(() => {
  "use strict";
  async function copyText(text, button) {
    if (navigator.clipboard && window.isSecureContext) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        // Some browsers disable clipboard access in embedded previews.
      }
    }
    const field = document.createElement("textarea");
    field.className = "sr-only";
    field.value = text;
    document.body.append(field);
    field.select();
    try {
      return document.execCommand("copy");
    } finally {
      field.remove();
      button.focus();
    }
  }

  document.addEventListener("DOMContentLoaded", () => {
    document.querySelectorAll("[data-copy-id]").forEach((button) => {
      const source = document.getElementById(button.dataset.copyId);
      if (!source) return;
      button.addEventListener("click", async () => {
        let copied = false;
        try {
          copied = await copyText(source.textContent, button);
        } catch {
          // Select the example below if both clipboard mechanisms are unavailable.
        }
        if (copied) {
          button.textContent = "已复制";
        } else {
          const selection = window.getSelection();
          if (selection) {
            const range = document.createRange();
            range.selectNodeContents(source);
            selection.removeAllRanges();
            selection.addRange(range);
          }
          button.textContent = "请手动复制";
        }
      });
    });
  });
})();
