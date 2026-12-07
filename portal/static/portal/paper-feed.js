(() => {
  "use strict";

  const batch = document.querySelector("[data-paper-batch]");
  const next = batch?.querySelector("[data-paper-next]");
  if (!next) return;

  const list = batch.querySelector(".paper-list");
  const status = batch.querySelector("[data-paper-feed-status]");
  const ids = new Set(Array.from(list.children, entry => entry.id));
  let loading = false;
  const observer = "IntersectionObserver" in window ? new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) loadNext();
  }, {rootMargin: "0px 0px 120px"}) : null;

  async function loadNext() {
    if (loading || next.hidden) return;
    loading = true;
    observer?.unobserve(next);
    status.textContent = "正在加载论文…";
    next.setAttribute("aria-disabled", "true");

    try {
      const url = new URL(next.href);
      url.searchParams.set("batch", "1");
      const response = await fetch(url);
      if (!response.ok) throw new Error("Cannot load papers");
      const parsed = new DOMParser().parseFromString(await response.text(), "text/html");
      const incoming = parsed.querySelector("[data-paper-batch] .paper-list");
      if (!incoming) throw new Error("Missing paper results");

      const entries = Array.from(incoming.children).filter(entry => {
        if (ids.has(entry.id)) return false;
        ids.add(entry.id);
        return true;
      });
      list.append(...entries);
      if (document.activeElement === next) entries[0]?.querySelector("h3 a")?.focus();

      const nextLink = parsed.querySelector("[data-paper-next]");
      if (nextLink) {
        next.href = nextLink.getAttribute("href");
        next.textContent = "加载更多论文";
        status.textContent = `已加载 ${entries.length} 篇论文。`;
        observer?.observe(next);
      } else {
        next.hidden = true;
        status.textContent = "已到列表末尾。";
      }
    } catch {
      status.textContent = "加载未完成，请重试。";
      next.textContent = "重试加载";
    } finally {
      loading = false;
      next.removeAttribute("aria-disabled");
    }
  }

  next.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    loadNext();
  });
  observer?.observe(next);
})();
