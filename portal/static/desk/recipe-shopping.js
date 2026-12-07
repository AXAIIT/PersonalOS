document.querySelector("[data-copy-shopping]")?.addEventListener("click", async () => {
  const text = document.querySelector("[data-shopping-text]");
  const status = document.querySelector("[data-copy-status]");
  try {
    await navigator.clipboard.writeText(text.value);
    status.textContent = "已复制。";
  } catch {
    text.closest("details").open = true;
    text.focus();
    text.select();
    status.textContent = "请复制已选中的文本。";
  }
});
