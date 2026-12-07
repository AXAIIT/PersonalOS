(() => {
  "use strict";
  const form = document.querySelector("[data-account]");
  const status = document.querySelector("[data-account-status]");
  const head = document.querySelector("[data-account-head]");
  const body = document.querySelector("[data-account-body]");
  const pageControls = document.querySelector("[data-account-pages]");
  const estimate = document.querySelector("[data-account-estimate]");
  const prev = document.querySelector("[data-account-prev]");
  const next = document.querySelector("[data-account-next]");
  let controller;
  let lastFetch = 0;
  let page = 1;

  function row(container, values, tag) {
    const tr = container.insertRow();
    for (const value of values) {
      const cell = document.createElement(tag);
      if (tag === "th") cell.scope = "col";
      cell.textContent = tag === "td" && typeof value === "number" && value >= 1e12 && tr.cells.length === values.length - 1
        ? new Date(value).toLocaleString("zh-CN", {hour12: false}) : value;
      tr.append(cell);
    }
  }

  async function refresh() {
    if (document.hidden) return;
    controller?.abort();
    const current = new AbortController();
    controller = current;
    lastFetch = Date.now();
    const view = form.elements.view.value;
    const symbol = form.elements.symbol.value.trim().toUpperCase();
    document.querySelector("[data-account-symbol]").hidden = !["orders", "trades"].includes(view);
    document.querySelector("[data-account-transfer]").hidden = view !== "transfers";
    pageControls.hidden = true;
    estimate.textContent = "";
    status.textContent = "正在读取币安账户…";
    head.replaceChildren();
    body.replaceChildren();
    try {
      const timeout = AbortSignal.timeout(15000);
      const query = new URLSearchParams({symbol, page, type: form.elements.type.value});
      const res = await fetch("/finance/api/v1/account/" + view + "/?" + query,
        {cache: "no-store", signal: AbortSignal.any([current.signal, timeout])});
      const data = await res.json();
      if (controller !== current) return;
      if (!res.ok) throw new Error(data.error || "账户暂不可用");
      row(head, data.columns, "th");
      data.rows.forEach(values => row(body, values, "td"));
      if (data.estimate) {
        const value = data.estimate;
        estimate.textContent = "现货估值 " + value.amount + " USDT · 按直接 USDT 交易对估算" +
          (value.missing ? " · " + value.missing + " 种资产无报价" : "") +
          (value.stale ? " · 行情已过期" : "") + (value.priceTime ? " · " + new Date(value.priceTime).toLocaleString("zh-CN") : "");
      }
      if (data.page) {
        pageControls.hidden = false;
        prev.disabled = data.page === 1;
        next.disabled = !data.more;
        document.querySelector("[data-account-page]").textContent = "第 " + data.page + " 页";
      }
      status.textContent = (data.rows.length ? "更新时间 " : "没有记录 · ") +
        new Date(data.time).toLocaleString("zh-CN", {hour12: false});
    } catch (error) {
      if (controller === current) status.textContent = error.message || "账户暂不可用";
    }
  }

  function firstPage() { page = 1; refresh(); }
  form.addEventListener("submit", event => { event.preventDefault(); firstPage(); });
  form.elements.view.addEventListener("change", firstPage);
  form.elements.type.addEventListener("change", firstPage);
  prev.addEventListener("click", () => { page--; refresh(); });
  next.addEventListener("click", () => { page++; refresh(); });
  const timer = setInterval(() => {
    if (form.elements.view.value === "balances" && Date.now() - lastFetch >= 30000) refresh();
  }, 30000);
  document.addEventListener("visibilitychange", () => {
    if (document.hidden) controller?.abort();
    else if (Date.now() - lastFetch >= 30000) refresh();
  });
  window.addEventListener("pagehide", () => {
    controller?.abort();
    clearInterval(timer);
    head.replaceChildren();
    body.replaceChildren();
    estimate.textContent = "";
  });
  window.addEventListener("pageshow", event => { if (event.persisted) refresh(); });
  refresh();
})();
