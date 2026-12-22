(() => {
  "use strict";
  const board = document.querySelector("[data-market-board]");
  const find = selector => board.querySelector(selector);
  const quote = find("[data-board-quote]"), search = find("[data-board-search]");
  const status = find("[data-board-status]"), count = find("[data-board-count]");
  const body = find("[data-board-rows]"), more = find("[data-board-more]");
  const empty = find("[data-board-empty]");
  const original = board.dataset.market === "tradfi";
  const cacheKey = "personalos.spot-market-board.v1";
  const compact = new Intl.NumberFormat("zh-CN", {notation: "compact", maximumFractionDigits: 2});
  let pairs = [], sort = "value", direction = -1, limit = 60, timer, pending;

  function metric(row, key) {
    if (original && key === "change") {
      const opening = Number(row.sessionOpen), close = Number(row.price);
      return opening > 0 && close > 0 ? (close - opening) / opening * 100 : null;
    }
    const value = row[key];
    if (value == null || !Number.isFinite(Number(value))) return null;
    if (!original && key === "change" && row.dailyDate !== Math.floor(Date.now() / 86400000) * 86400000) return null;
    return Number(value);
  }
  function compare(a, b, key, order) {
    const first = metric(a, key), second = metric(b, key);
    if (first == null) return second == null ? a.symbol.localeCompare(b.symbol) : 1;
    if (second == null) return -1;
    return (first - second) * order || a.symbol.localeCompare(b.symbol);
  }
  function link(row) {
    const el = document.createElement("a");
    el.href = "/finance/market/" + board.dataset.market + "/" + encodeURIComponent(row.symbol) + "/";
    el.textContent = original ? (row.displaySymbol || row.base || row.symbol) + " · " +
      (row.chineseName || row.shortName || row.name) : row.base + "/" + row.quote;
    return el;
  }
  function change(element, row) {
    const value = metric(row, "change");
    element.textContent = value == null ? "—" : (value > 0 ? "+" : "") + value.toFixed(2) + "%";
    element.className = value == null ? "" : value >= 0 ? "finance-up" : "finance-down";
    if (original && value != null && Number.isFinite(row.time)) element.title = new Date(row.time).toISOString().slice(0, 10);
  }
  function render() {
    const market = pairs.filter(row => (original ? row.currency : row.quote) === quote.value);
    const term = search.value.trim().toUpperCase().replace(/\s/g, "");
    const shown = market.filter(row => [row.symbol, row.displaySymbol, row.chineseName, row.name, row.base + "/" + row.quote]
      .some(value => String(value || "").toUpperCase().includes(term))).sort((a, b) => compare(a, b, sort, direction));
    const rankings = {
      gainers: market.filter(row => metric(row, "change") > 0).sort((a, b) => compare(a, b, "change", -1)),
      losers: market.filter(row => metric(row, "change") < 0).sort((a, b) => compare(a, b, "change", 1)),
      volume: market.filter(row => metric(row, "value") != null).sort((a, b) => compare(a, b, "value", -1)),
    };
    for (const list of board.querySelectorAll("[data-board-rank]")) {
      const key = list.dataset.boardRank;
      list.replaceChildren(...rankings[key].slice(0, 5).map(row => {
        const li = document.createElement("li"), value = document.createElement("span");
        if (key === "volume") value.textContent = compact.format(row.value);
        else change(value, row);
        li.append(link(row), value);
        return li;
      }));
    }
    const focused = body.contains(document.activeElement) ? document.activeElement.getAttribute("href") : null;
    const fragment = document.createDocumentFragment();
    for (const row of shown.slice(0, limit)) {
      const tr = document.createElement("tr");
      tr.insertCell().append(link(row));
      tr.insertCell().textContent = row.price == null ? "—" : row.price + (original ? " " + row.currency : "");
      change(tr.insertCell(), row);
      tr.insertCell().textContent = row.high ?? "—";
      tr.insertCell().textContent = row.low ?? "—";
      tr.insertCell().textContent = row.value == null ? "—" : compact.format(row.value) + (original ? "" : " " + row.quote);
      fragment.append(tr);
    }
    body.replaceChildren(fragment);
    if (focused) [...body.querySelectorAll("a")].find(item => item.getAttribute("href") === focused)?.focus({preventScroll: true});
    count.textContent = shown.length + (original ? " 个标的" : " 个交易对");
    more.hidden = shown.length <= limit;
    empty.hidden = shown.length > 0 || !pairs.length;
    empty.textContent = original ? "没有匹配的标的" : "没有匹配的交易对";
  }

  function apply(snapshot, previous = false) {
    const catalog = snapshot.catalog?.data, quotes = snapshot.ticker?.data;
    if (!catalog || !quotes || !Object.keys(catalog).length || (!original && !Object.keys(quotes).length)) return false;
    pairs = Object.values(catalog).map(row => ({...row, ...quotes[row.symbol]}));
    if (!original) {
      const selection = quote.value;
      const currencies = [...new Set(pairs.map(row => row.quote))].sort();
      if (currencies.join() !== [...quote.options].map(option => option.value).join()) {
        quote.replaceChildren(...currencies.map(code => new Option(code, code)));
      }
      quote.value = currencies.includes(selection) ? selection : currencies.includes("USDT") ? "USDT" : currencies[0];
    }
    const timestamp = Date.parse(snapshot.ticker.time);
    status.textContent = (previous || snapshot.ticker.stale ? "上次可用行情" : original ? "原市场最近可用日线" : "币安现货") +
      (Number.isFinite(timestamp) ? " · " + new Date(timestamp).toLocaleString("zh-CN", {hour12: false}) : "");
    render();
    return true;
  }
  async function refresh() {
    clearTimeout(timer);
    if (document.hidden || pending) return;
    pending = new AbortController();
    try {
      const result = await fetch(board.dataset.endpoint, {cache: "no-store",
        signal: AbortSignal.any([pending.signal, AbortSignal.timeout(20000)])});
      if (!result.ok) throw new Error("Market snapshot unavailable");
      const snapshot = await result.json();
      if (!apply(snapshot)) throw new Error("Market snapshot empty");
      if (!original) {
        try { sessionStorage.setItem(cacheKey, JSON.stringify(snapshot)); } catch { /* Storage is optional. */ }
      }
    } catch {
      status.textContent = pairs.length ? "行情暂未更新 · 保留上次数据" : "行情暂不可用，正在后台重试";
    } finally {
      pending = undefined;
      if (!document.hidden) timer = setTimeout(refresh, 15000);
    }
  }
  for (const button of board.querySelectorAll("[data-board-sort]")) {
    button.addEventListener("click", () => {
      const key = button.dataset.boardSort;
      direction = sort === key ? -direction : -1;
      sort = key;
      board.querySelector("[aria-sort]")?.removeAttribute("aria-sort");
      button.closest("th").setAttribute("aria-sort", direction > 0 ? "ascending" : "descending");
      render();
    });
  }
  for (const [control, event] of [[quote, "change"], [search, "input"]]) {
    control.addEventListener(event, () => { limit = 60; render(); });
  }
  function loadMore() {
    if (more.hidden) return;
    limit += 60;
    render();
  }
  more.addEventListener("click", loadMore);
  if (original && typeof IntersectionObserver === "function") {
    const observer = new IntersectionObserver(entries => {
      if (entries.some(entry => entry.isIntersecting)) loadMore();
    }, {rootMargin: "0px 0px 450px 0px"});
    observer.observe(more);
  }
  document.addEventListener("visibilitychange", refresh);
  window.addEventListener("pagehide", () => { clearTimeout(timer); pending?.abort(); });
  window.addEventListener("pageshow", event => { if (event.persisted) refresh(); });
  if (!original) {
    try { apply(JSON.parse(sessionStorage.getItem(cacheKey)) || {}, true); } catch { /* Storage is optional. */ }
  }
  refresh();
})();
