(() => {
  "use strict";

  const batch = document.querySelector("[data-feed]");
  const next = batch?.querySelector("[data-feed-next]");
  if (!next) return;

  const list = batch.querySelector("[data-feed-items]");
  const status = batch.querySelector("[data-feed-status]");
  const sentinel = batch.querySelector("[data-feed-sentinel]");
  const trigger = sentinel || next;
  const ids = new Set(Array.from(list.children, entry => entry.id));
  let loading = false;
  let hasNext = true;
  const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver(entries => {
    if (entries.some(entry => entry.isIntersecting)) loadNext();
  }, {rootMargin: "0px 0px 120px"}) : null;

  function watchNext() {
    if (!observer) return;
    if (sentinel) {
      sentinel.hidden = false;
      next.hidden = true;
    }
    observer.observe(trigger);
  }

  async function loadNext() {
    if (loading || !hasNext) return;
    loading = true;
    observer?.unobserve(trigger);
    status.textContent = "";
    list.setAttribute("aria-busy", "true");
    next.setAttribute("aria-disabled", "true");

    try {
      const url = new URL(next.href);
      url.searchParams.set("batch", "1");
      const response = await fetch(url);
      if (!response.ok) throw new Error("Cannot load next batch");
      const parsed = new DOMParser().parseFromString(await response.text(), "text/html");
      const incoming = parsed.querySelector("[data-feed] [data-feed-items]");
      if (!incoming) throw new Error("Missing list results");

      const entries = Array.from(incoming.children).filter(entry => {
        if (ids.has(entry.id)) return false;
        ids.add(entry.id);
        return true;
      });
      list.append(...entries);
      if (document.activeElement === next) entries[0]?.querySelector("a, button")?.focus();

      const nextLink = parsed.querySelector("[data-feed-next]");
      if (nextLink) {
        next.href = nextLink.getAttribute("href");
        next.textContent = "继续加载";
        watchNext();
      } else {
        hasNext = false;
        next.hidden = true;
        if (sentinel) {
          sentinel.hidden = true;
        } else {
          status.textContent = "已到列表末尾。";
        }
      }
    } catch {
      if (sentinel) sentinel.hidden = true;
      status.textContent = "加载未完成，请重试。";
      next.textContent = "重试加载";
      next.hidden = false;
    } finally {
      loading = false;
      list.removeAttribute("aria-busy");
      next.removeAttribute("aria-disabled");
    }
  }

  next.addEventListener("click", event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    loadNext();
  });
  watchNext();
})();
