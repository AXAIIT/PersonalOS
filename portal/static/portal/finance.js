(() => {
  "use strict";
  const root = document.querySelector("[data-finance]");
  const find = selector => root.querySelector(selector);
  const api = "/finance/api/v1/";
  const market = root.dataset.market;
  const original = market === "tradfi";
  let assetLogos = JSON.parse(find("#finance-asset-logos").textContent);
  const logoRoot = find("[data-asset-logo-root]").dataset.url;
  const entity = original ? "标的" : "交易对";
  const favoritesKey = "personalos.finance.favorites" + (market === "spot" ? "" : "." + market);
  const empty = "—";
  const formatTime = value => new Date(value).toLocaleTimeString("zh-CN", {hour12: false});
  const marketUrl = symbol => "/finance/market/" + market + "/" + encodeURIComponent(symbol) + "/";
  const marketsUrl = () => "markets/?" + new URLSearchParams({market, ...(root.dataset.directoryRegion ? {
    region: root.dataset.directoryRegion, type: root.dataset.directoryType, directory: "1"
  } : {})});
  const stateText = {
    unavailable: "数据暂不可用", restricted: "数据源限制访问", limited: "数据源暂时限流"
  };
  const utcDay = () => Math.floor(Date.now() / 86400000) * 86400000;
  const dailyChange = (day, open, close) => day === utcDay() && Number(open) > 0 && Number(close) > 0
    ? (Number(close) - Number(open)) / Number(open) * 100 : null;
  const barChange = (open, close) => Number(open) > 0 && Number(close) > 0
    ? (Number(close) - Number(open)) / Number(open) * 100 : null;
  const sessionChange = ticker => barChange(ticker?.sessionOpen, ticker?.price);
  const changeText = value => value == null ? empty : (Number(value) > 0 ? "+" : "") + Number(value).toFixed(2) + "%";
  const decimalDisplay = value => value == null ? empty : String(value).replace(/(\.\d*?[1-9])0+$|\.0+$/, "$1");
  const compactVolume = new Intl.NumberFormat("zh-CN", {notation: "compact", maximumFractionDigits: 1});
  const compactPrice = new Intl.NumberFormat("zh-CN", {maximumSignificantDigits: 6, useGrouping: false});
  const tinyPrice = new Intl.NumberFormat("zh-CN", {notation: "scientific", maximumSignificantDigits: 3});
  const quotedPrice = new Intl.NumberFormat("zh-CN", {maximumSignificantDigits: 7, useGrouping: false});
  const up = value => Number(value) >= 0 ? "finance-up" : "finance-down";
  const favorites = new Set(market === "spot" ? ["BTCUSDT", "ETHUSDT", "BNBUSDT"] : []);
  try {
    const saved = JSON.parse(localStorage.getItem(favoritesKey));
    if (Array.isArray(saved)) {
      const aliases = original ? JSON.parse(find("#finance-original-aliases").textContent) : {};
      favorites.clear();
      saved.filter(value => typeof value === "string").forEach(value =>
        favorites.add(Object.hasOwn(aliases, value) ? aliases[value] : value));
      if (original && saved.some(value => !favorites.has(value))) {
        localStorage.setItem(favoritesKey, JSON.stringify([...favorites]));
      }
    }
  } catch { /* Use defaults when browser storage is unavailable. */ }

  async function read(url, signal) {
    const timeout = AbortSignal.timeout(20000);
    const res = await fetch(api + url, {
      headers: {"X-Requested-With": "XMLHttpRequest"},
      signal: signal ? AbortSignal.any([timeout, signal]) : timeout
    });
    const result = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(result.error || (res.status === 404 ? "该交易对不可用" : "行情请求失败"));
      error.status = res.status;
      throw error;
    }
    return result;
  }

  function assetLabel(code, name) {
    return name && name.toUpperCase() !== code.toUpperCase() ? code + "（" + name + "）" : code;
  }

  const pairLabel = pair => assetLabel(pair.base, pair.displayName ?? pair.name) + (original ? "" : "/" + pair.quote);
  // Some bundled SVGs have absolute dimensions and no viewBox. Scaling the
  // intrinsic image, not its SVG viewport, keeps the whole wordmark visible.
  const logoSizes = new ResizeObserver(entries => {
    for (const {target, contentRect} of entries) {
      const image = target.querySelector("img");
      if (image) image.style.setProperty("--logo-scale", contentRect.width / Math.max(image.naturalWidth, image.naturalHeight));
    }
  });
  function assetLogo(pair) {
    const logo = document.createElement("span");
    logo.className = "finance-asset-logo";
    logo.setAttribute("aria-hidden", "true");
    if (!original) logo.textContent = pair.base.slice(0, 3);
    function missingOriginal() {
      logo.classList.add("finance-asset-logo-unverified");
      logo.title = "未核验官方原图";
    }
    const logoKey = original ? pair.symbol : pair.base;
    if (Object.hasOwn(assetLogos, logoKey)) {
      const image = document.createElement("img");
      const asset = assetLogos[logoKey];
      image.alt = "";
      const filename = typeof asset === "string" ? asset : asset.file;
      if (asset.legacy) logo.title = "旧图标映射（未核验原图）";
      if (asset.issuer) logo.title = "第三方发行人标志";
      if (filename ? filename.endsWith(".svg") : asset.svg) {
        image.className = "finance-vector-logo";
        if (asset.inset) logo.classList.add("finance-asset-logo-inset");
        image.addEventListener("load", () => {
          // viewBox-only SVGs otherwise shrink to the container before scaling.
          image.style.width = image.naturalWidth + "px";
          image.style.height = image.naturalHeight + "px";
          logoSizes.observe(logo);
        }, {once: true});
      }
      image.decoding = "async";
      image.addEventListener("error", () => {
        image.remove();
        if (original) missingOriginal();
      }, {once: true});
      image.src = filename ? logoRoot + filename : asset.url;
      logo.append(image);
    } else if (original) missingOriginal();
    return logo;
  }
  const searchKey = value => value.toUpperCase().replace(/[\s/_.()（）-]/g, "");

  function toggleFavorite(symbol) {
    if (favorites.has(symbol)) favorites.delete(symbol);
    else favorites.add(symbol);
    try { localStorage.setItem(favoritesKey, JSON.stringify([...favorites])); } catch { /* Session only. */ }
  }

  function marketTicker(message) {
    return {price: message.c, change: message.P, value: message.q, high: message.h, low: message.l,
      volume: message.v, trades: message.n, time: message.E};
  }

  function cell(row, value, className = "") {
    const el = row.insertCell();
    el.textContent = value;
    el.className = className;
    return el;
  }

  function note(text) {
    const status = find("[data-status]");
    if (status.textContent !== text) status.textContent = text;
  }

  function report(snapshot, connected, notify = note) {
    if (!snapshot) return;
    const label = snapshot.state === "ok" ? (connected ? "实时连接" : "行情快照") : stateText[snapshot.state];
    notify(label + (snapshot.stale ? " · 上次数据" : "") +
      (snapshot.time ? " · " + formatTime(snapshot.time) : ""));
  }

  function live(onMessage, onState, refresh, missingSnapshot, periodicSnapshot) {
    const backoff = [1000, 2000, 4000, 8000, 16000, 30000];
    let socket, reconnect, offline, hidden, generation = 0, attempt = 0;
    let desired = new Set();
    let subscribed = new Set();
    let nextId = 0;
    let lastSend = 0;
    let sendTimer;
    let ready = false, lastPulse = 0, deadline;
    let lastPoll = performance.now(), quickAttempts = 0;
    function sync() {
      clearTimeout(sendTimer);
      if (socket?.readyState !== WebSocket.OPEN || document.hidden) return;
      const remove = [...subscribed].filter(stream => !desired.has(stream));
      const add = [...desired].filter(stream => !subscribed.has(stream));
      const params = remove.length ? remove : add;
      if (!params.length) return;
      sendTimer = setTimeout(() => {
        if (socket?.readyState !== WebSocket.OPEN || document.hidden) return;
        socket.send(JSON.stringify({method: remove.length ? "UNSUBSCRIBE" : "SUBSCRIBE", params, id: ++nextId}));
        for (const stream of params) {
          if (remove.length) subscribed.delete(stream);
          else subscribed.add(stream);
        }
        lastSend = performance.now();
        sync();
      }, Math.max(0, 300 - (performance.now() - lastSend)));
    }
    function start() {
      if (document.hidden || !navigator.onLine || !desired.size || socket) return;
      const current = ++generation;
      const active = new WebSocket("wss://data-stream.binance.vision/stream");
      socket = active;
      subscribed = new Set();
      lastPulse = performance.now();
      clearInterval(deadline);
      deadline = setInterval(() => {
        if (!document.hidden && performance.now() - lastPulse > 12000) active.close();
      }, 2000);
      active.addEventListener("open", () => {
        if (current !== generation) return;
        sync();
      });
      active.addEventListener("message", ({data}) => {
        if (current !== generation || document.hidden) return;
        let packet;
        try { packet = JSON.parse(data); } catch { return; }
        if (!desired.has(packet.stream) || !packet.data) return;
        lastPulse = performance.now();
        if (!ready) {
          ready = true;
          attempt = 0;
          onState(true);
        }
        onMessage(packet.stream, packet.data);
      });
      active.addEventListener("close", () => {
        if (current !== generation) return;
        ready = false;
        clearInterval(deadline);
        socket = null;
        onState(false);
        if (!document.hidden) retry();
      });
    }
    function retry() {
      clearTimeout(reconnect);
      reconnect = setTimeout(async () => {
        await refresh();
        start();
      }, backoff[Math.min(attempt++, backoff.length - 1)] * (1 + Math.random() * .2));
    }
    function stop() {
      generation++;
      ready = false;
      clearTimeout(reconnect);
      clearTimeout(sendTimer);
      clearInterval(deadline);
      socket?.close();
      socket = null;
      onState(false);
    }
    function poll() {
      if (document.hidden) return;
      const incomplete = missingSnapshot();
      if (!incomplete) quickAttempts = 0;
      if (ready && !incomplete && !periodicSnapshot()) return;
      const quick = incomplete && quickAttempts < 2;
      const now = performance.now();
      if (now - lastPoll < (quick ? 4000 : 15000)) return;
      lastPoll = now;
      if (quick) quickAttempts++;
      refresh();
    }
    document.addEventListener("visibilitychange", () => {
      clearTimeout(hidden);
      if (document.hidden) {
        clearTimeout(reconnect);
        hidden = setTimeout(stop, 30000);
      } else {
        refresh().then(() => {
          if (socket) sync();
          else start();
        });
      }
    });
    offline = setInterval(poll, 1000);
    window.addEventListener("pagehide", () => {
      clearTimeout(hidden);
      clearInterval(offline);
      stop();
    });
    window.addEventListener("offline", stop);
    window.addEventListener("online", () => { refresh().then(start); });
    window.addEventListener("pageshow", event => {
      if (!event.persisted) return;
      offline = setInterval(poll, 1000);
      refresh().then(start);
    });
    return streams => {
      desired = new Set(streams);
      if (socket) sync();
      else if (generation === 0) start();
    };
  }

  // Price snapshots are overlays only. They never create historical candles
  // or change daily volume, range or percentage statistics.
  const liveNote = find("[data-live-quote]");
  const localAlpacaOnly = liveNote?.hasAttribute("data-local-alpaca-only");
  const prints = new Map();
  let printTimer, printRequest, printStatus = "";
  function latestPrint(symbol, ticker) {
    const trade = prints.get(symbol);
    if (!trade || ticker?.time > trade.time || ticker?.quotedAt > trade.quotedAt) return;
    // Prefer a completed close to a stale print from the same trading day.
    if (ticker?.time === trade.time && !ticker.quotedAt && !freshPrint(trade) && trade.feed === "iex") return;
    return trade;
  }
  function freshPrint(trade) {
    const age = Date.now() - trade.quotedAt;
    return trade.session === "recent" && age >= 0 && age < 60000;
  }
  function printMarker(trade) {
    if (Date.now() - trade.quotedAt >= 86400000) {
      const hk = ["xhkg", "yahoo_hk", "tencent_hk"].includes(trade.feed);
      const date = new Date(trade.quotedAt).toLocaleDateString("zh-CN", {
        timeZone: hk ? "Asia/Hong_Kong" : "America/New_York",
        year: "2-digit", month: "2-digit", day: "2-digit"
      });
      return (trade.feed === "tencent_hk" ? "参考 " : "上次 ") + date;
    }
    if (trade.feed === "tencent_hk") return "参考";
    return ["yahoo_hk", "delayed_sip"].includes(trade.feed) ? "延迟" :
      freshPrint(trade) ? trade.feed.toUpperCase() : "上次";
  }
  function printLabel(trade) {
    const hk = ["xhkg", "yahoo_hk", "tencent_hk"].includes(trade.feed);
    const stamp = new Date(trade.quotedAt).toLocaleString("zh-CN", {
      timeZone: hk ? "Asia/Hong_Kong" : "America/New_York", hour12: false
    });
    const source = trade.feed === "tencent_hk" ? "腾讯证券港股参考报价" :
      trade.feed === "yahoo_hk" ? "Yahoo Finance 港股延迟行情" :
      trade.feed === "delayed_sip" ? "Alpaca 美股综合延迟成交" : "Alpaca " + (hk ? "XHKG" : "IEX 单一场所");
    return [source, trade.feed === "tencent_hk" ? "参考价（可能延迟，非成交价）" :
      freshPrint(trade) ? "最近成交" : "上次价格（非实时）",
      stamp + (hk ? "（香港时间）" : "（纽约时间）")].join(" · ");
  }
  function stopPrints() {
    clearTimeout(printTimer);
    printRequest?.abort();
  }
  function queuePrints(delay = 300) {
    if (!liveNote) return;
    stopPrints();
    if (!document.hidden && navigator.onLine) printTimer = setTimeout(refreshPrints, delay);
  }
  function acceptPrint(code, trade) {
    const validSource = /^\d+$/.test(code) ?
      (trade?.feed === "xhkg" && trade.source === "Alpaca") ||
        (trade?.feed === "yahoo_hk" && trade.source === "Yahoo Finance") ||
        (trade?.feed === "tencent_hk" && trade.source === "腾讯证券") :
      ["iex", "delayed_sip"].includes(trade?.feed) && trade.source === "Alpaca";
    if (!validSource ||
        !Number.isFinite(trade.quotedAt) || trade.quotedAt <= 0 || !Number.isFinite(trade.time) ||
        !Number.isFinite(Number(trade.price)) || Number(trade.price) <= 0 ||
        !(trade.feed === "tencent_hk" ? trade.session === "reference" :
          ["recent", "delayed"].includes(trade.session))) return false;
    if (prints.get(code)?.quotedAt > trade.quotedAt) return false;
    prints.set(code, trade);
    return true;
  }
  async function refreshPrints() {
    if (document.hidden || !navigator.onLine || !selectedSymbol) return;
    const codes = [...new Set([selectedSymbol, ...(marketList?.visibleCodes() || [])])].slice(0, 30);
    const controller = new AbortController();
    printRequest = controller;
    let result;
    try {
      result = await read("markets/?" + new URLSearchParams({market, quotes: codes.join(",")}), controller.signal);
    } catch (error) {
      result = {state: [401, 403, 404].includes(error.status) ? "access" : "unavailable"};
    }
    if (controller.signal.aborted) return;
    const hk = result.feed === "xhkg";
    const messages = {
      access: "行情请求被拒绝，请从本机 127.0.0.1 直连；页面将稍后重试。",
      restricted: "Alpaca 拒绝了成交查询，请核对密钥和 " + (hk ? "XHKG" : "IEX") + " 行情权限；页面将稍后重试。",
      unconfigured: "未读到完整的 Alpaca 密钥。Windows 可用 .\\启动PersonalOS.cmd -SaveAlpaca 保存后重启；页面将稍后重试。",
      disabled: "港股在线成交未启用。确认已订阅 XHKG 后，设置 ALPACA_HK_LIVE=1 并重启；页面将稍后重试。",
      limited: "最新报价查询受限流，稍后自动重试。", unavailable: "暂未取得有效价格，稍后自动重试。",
      unsupported: "当前标的不支持批量报价查询。"
    };
    const disabled = ["access", "restricted", "unconfigured", "disabled"].includes(result.state);
    printStatus = result.state === "ok" ? "" : messages[result.state] ?? messages.unavailable;
    for (const code of codes) {
      const trade = result.data?.[code];
      const previous = prints.get(code);
      if (disabled) prints.delete(code);
      else if (result.state !== "ok" || (trade?.feed !== result.feed &&
          !(result.feed === "iex" && trade?.feed === "delayed_sip") &&
          !(result.feed === "yahoo_hk" && trade?.feed === "tencent_hk")) || !acceptPrint(code, trade)) {
        if (previous) prints.set(code, {...previous, session: "delayed"});
        if (code === selectedSymbol && result.state === "ok") printStatus = "本次未取得更新的价格";
      }
      marketList?.redrawPrice(code);
    }
    watch.redrawPrice();
    const pollingDelay = ["ok", "unavailable"].includes(result.state) ? 15000 : 60000;
    if (result.state !== "unsupported") queuePrints(disabled ? 300000 : pollingDelay);
  }
  if (liveNote) {
    document.addEventListener("visibilitychange", () => queuePrints(0));
    window.addEventListener("offline", () => {
      stopPrints();
      printStatus = "网络离线，暂停更新";
      for (const [code, trade] of prints) {
        trade.session = "delayed";
        marketList?.redrawPrice(code);
      }
      watch.redrawPrice();
    });
    window.addEventListener("online", () => queuePrints(0));
    window.addEventListener("pagehide", stopPrints);
    window.addEventListener("pageshow", event => { if (event.persisted) queuePrints(0); });
    window.addEventListener("resize", () => queuePrints());
  }

  function overview() {
    const body = find("[data-markets]");
    const search = find("[data-search]");
    const quote = find("[data-quote]");
    const sortButtons = [...root.querySelectorAll("[data-sort-key]")];
    const sortStatus = find("[data-sort-status]");
    let sortKey = "", direction = "";
    const only = find("[data-only-favorites]");
    const scroller = body.closest(".finance-table-scroll");
    const count = find("[data-list-count]");
    const bookmarkIcon = find("[data-bookmark-icon]");
    const marketLoading = find("[data-market-loading]");
    const marketLoadingText = find("[data-market-loading-text]");
    const marketCacheKey = "personalos.finance.market-snapshot.v1:" + market;
    let marketCacheWriteAt = 0;
    let pairs = [], matches = [], prices = {}, priceState, connected = false, loading = false;
    let emptyDirectory = "暂未取得" + entity + "目录";
    const size = 30;
    let selectionTimer, directoryRequest, settledDirectory;
    const summary = find(".finance-summary");
    const workspace = find(".finance-workspace");
    const splitter = find("[data-workspace-splitter]");
    if (splitter && workspace) {
      const preferenceKey = "personalos-finance-list-width:" + market;
      let preferredRatio = .25;
      try {
        const saved = Number(localStorage.getItem(preferenceKey));
        if (Number.isFinite(saved) && saved > 0 && saved < .8) preferredRatio = saved;
      } catch { /* The default split remains available when storage is disabled. */ }
      function splitBounds() {
        const rect = workspace.getBoundingClientRect();
        const style = getComputedStyle(workspace);
        const rem = parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
        const minRem = parseFloat(style.getPropertyValue("--finance-list-min")) || 19;
        const min = Math.ceil(minRem * rem);
        const gap = parseFloat(style.columnGap) || 0;
        const handle = splitter.getBoundingClientRect().width || rem;
        const rightMin = Math.max(rem * 20, rect.width * .32);
        const max = Math.max(min, Math.min(rect.width * .55, rect.width - rightMin - gap * 2 - handle));
        return {rect, min, max};
      }
      function setSplitWidth(width, persist = false) {
        const {rect, min, max} = splitBounds();
        const actual = Math.round(Math.min(max, Math.max(min, width)));
        workspace.style.setProperty("--finance-list-width", actual + "px");
        preferredRatio = rect.width ? actual / rect.width : .25;
        splitter.setAttribute("aria-valuemin", String(min));
        splitter.setAttribute("aria-valuemax", String(Math.round(max)));
        splitter.setAttribute("aria-valuenow", String(actual));
        splitter.setAttribute("aria-valuetext", "左侧列表约占 " + Math.round(preferredRatio * 100) + "%");
        if (persist) {
          try { localStorage.setItem(preferenceKey, String(preferredRatio)); }
          catch { /* Resizing works for this visit without persistent storage. */ }
        }
        return actual;
      }
      function restoreSplit() {
        if (!window.matchMedia("(min-width: 78rem)").matches) return;
        const {rect} = splitBounds();
        setSplitWidth(rect.width * preferredRatio);
      }
      restoreSplit();
      let dragging = false, dragOffset = 0;
      splitter.addEventListener("pointerdown", event => {
        if (event.button !== 0 || !window.matchMedia("(min-width: 78rem)").matches) return;
        event.preventDefault();
        dragging = true;
        dragOffset = event.clientX - find(".finance-market-list").getBoundingClientRect().right;
        splitter.setPointerCapture(event.pointerId);
        workspace.dataset.resizing = "";
      });
      splitter.addEventListener("pointermove", event => {
        if (dragging && splitter.hasPointerCapture(event.pointerId)) {
          setSplitWidth(event.clientX - workspace.getBoundingClientRect().left - dragOffset);
        }
      });
      function finishResize() {
        if (!dragging) return;
        dragging = false;
        delete workspace.dataset.resizing;
        setSplitWidth(workspace.getBoundingClientRect().width * preferredRatio, true);
      }
      splitter.addEventListener("pointerup", finishResize);
      splitter.addEventListener("pointercancel", finishResize);
      splitter.addEventListener("keydown", event => {
        const {rect, min, max} = splitBounds();
        const step = event.shiftKey ? 64 : 16;
        const rtl = getComputedStyle(workspace).direction === "rtl";
        const current = rect.width * preferredRatio;
        let next;
        if (event.key === "ArrowLeft") next = current + (rtl ? step : -step);
        else if (event.key === "ArrowRight") next = current + (rtl ? -step : step);
        else if (event.key === "Home") next = min;
        else if (event.key === "End") next = max;
        else return;
        event.preventDefault();
        setSplitWidth(next, true);
      });
      splitter.addEventListener("dblclick", () => setSplitWidth(workspace.getBoundingClientRect().width * .25, true));
      window.addEventListener("resize", restoreSplit);
    }
    function setMarketLoading(active, cached = false, message = "正在加载交易对和行情…") {
      if (!marketLoading) return;
      marketLoading.hidden = !active;
      if (cached) marketLoading.dataset.cached = "";
      else delete marketLoading.dataset.cached;
      if (marketLoadingText) marketLoadingText.textContent = message;
      body.setAttribute("aria-busy", String(active));
    }
    function readMarketCache() {
      if (market !== "spot") return null;
      try {
        const value = JSON.parse(localStorage.getItem(marketCacheKey));
        const age = Date.now() - Number(value?.savedAt);
        if (value?.schema !== 1 || !Number.isFinite(age) || age < -300000 || age > 7 * 86400000 ||
            !Array.isArray(value.pairs) || value.pairs.length > 10000 || !Array.isArray(value.quoteCurrencies) ||
            !value.prices || typeof value.prices !== "object") return null;
        return value;
      } catch { return null; }
    }
    function setQuoteOptions(values) {
      if (!quote) return;
      const current = quote.value;
      const choices = [...new Set(values)].filter(value => typeof value === "string" && value).sort();
      const existing = Array.from(quote.options).slice(1).map(option => option.value);
      if (choices.length !== existing.length || choices.some((value, index) => value !== existing[index])) {
        quote.replaceChildren(new Option("全部", ""), ...choices.map(value => new Option(value, value)));
      }
      quote.value = current === "" || choices.includes(current) ? current : choices.includes("USDT") ? "USDT" : "";
    }
    function applyMarketCache(cache) {
      pairs = cache.pairs;
      prices = Date.now() - Number(cache.savedAt) <= 5 * 60000 ? cache.prices : {};
      setQuoteOptions(cache.quoteCurrencies);
      draw(true);
      setMarketLoading(true, true, Object.keys(prices).length
        ? "正在刷新本机缓存行情…" : "目录已从本机缓存载入，行情刷新中…");
    }
    function saveMarketCache(result) {
      if (market !== "spot" || result.catalog?.state !== "ok" || result.ticker?.state !== "ok" ||
          !result.catalog.data || !result.ticker.data || Date.now() - marketCacheWriteAt < 60000) return;
      const quoteCurrencies = [...new Set(pairs.map(pair => pair.quote))].sort();
      const payload = JSON.stringify({schema: 1, savedAt: Date.now(), quoteCurrencies, pairs, prices});
      if (payload.length > 2500000) return;
      try {
        localStorage.setItem(marketCacheKey, payload);
        marketCacheWriteAt = Date.now();
      } catch { /* Keep rendering when browser storage is full or disabled. */ }
    }
    const scopeControls = [...root.querySelectorAll("[data-directory-axis] a")].map(link => {
      const axis = link.closest("[data-directory-axis]").dataset.directoryAxis;
      const value = new URL(link.href).searchParams.get(axis);
      return {link, axis, value};
    });
    const rows = new Map();
    const liveDaily = new Map();
    function onEvent(stream, data) {
      if (data.e === "24hrTicker") {
        const old = prices[data.s];
        if (!old || old.time <= data.E) prices[data.s] = {...old, ...marketTicker(data)};
      } else if (data.e === "kline" && data.k.i === "1d") {
        const k = data.k;
        const previous = liveDaily.get(data.s);
        if (!previous || previous.time <= data.E) {
          liveDaily.set(data.s, {day: k.t, open: k.o, close: k.c, time: data.E});
          if (prices[data.s] && k.t === utcDay()) Object.assign(prices[data.s], {dailyOpen: k.o, dailyDate: k.t, dailyClose: k.c});
        }
      } else return;
      const item = rows.get(data.s);
      if (item) updateRow(item);
    }
    function onState(value) {
      connected = value;
      if (!value) liveDaily.clear();
      report(priceState, connected);
    }
    function listChange(symbol) {
      const value = prices[symbol];
      if (original) return sessionChange(value);
      const live = liveDaily.get(symbol);
      if (live?.day === utcDay() && Date.now() - live.time < 10000) return dailyChange(live.day, live.open, live.close);
      const close = value?.dailyClose ?? (value?.time >= utcDay() ? value.price : null);
      return dailyChange(value?.dailyDate, value?.dailyOpen, close);
    }
    function syncSelection() {
      for (const item of rows.values()) {
        if (item.symbol === selectedSymbol) item.link.setAttribute("aria-current", "true");
        else item.link.removeAttribute("aria-current");
        item.button.setAttribute("aria-pressed", favorites.has(item.symbol));
      }
    }
    function numeric(value) {
      if (value == null || String(value).trim() === "") return null;
      return Number.isFinite(Number(value)) ? Number(value) : null;
    }
    function metric(ticker, key) {
      // The original archive's value is share volume, not monetary turnover.
      if (key === "turnover") return numeric(original ? ticker?.turnover : ticker?.value);
      return numeric(ticker?.[key]);
    }
    function compare(a, b) {
      if (!sortKey && original) return 0; // The directory already carries the source order.
      if (sortKey === "name") {
        const order = (original ? a.base.localeCompare(b.base) : 0) || a.symbol.localeCompare(b.symbol);
        return direction === "ascending" ? order : -order;
      }
      const key = sortKey || "turnover";
      const value = code => key === "price" ? latestPrint(code, prices[code]) || prices[code] : prices[code];
      const left = key === "change" ? numeric(listChange(a.symbol)) : metric(value(a.symbol), key);
      const right = key === "change" ? numeric(listChange(b.symbol)) : metric(value(b.symbol), key);
      // Spot prices and turnover are comparable only within a quote currency.
      if (!original && key !== "change" && a.quote !== b.quote) return a.quote.localeCompare(b.quote);
      if (left == null || right == null) return Number(left == null) - Number(right == null);
      return direction === "ascending" ? left - right : right - left;
    }
    function nextDirection(key) {
      if (key !== sortKey) return "descending";
      return direction === "descending" ? "ascending" : "";
    }
    const sortLabels = {ascending: "升序", descending: "降序"};
    const noTurnover = "当前目录暂无成交额数据";
    function showSort() {
      const hasAmount = !original || pairs.some(pair => metric(prices[pair.symbol], "turnover") != null);
      if (!hasAmount && sortKey === "turnover") sortKey = direction = "";
      let status = "默认排序";
      scroller.querySelector("th[aria-sort]")?.removeAttribute("aria-sort");
      for (const button of sortButtons) {
        const key = button.dataset.sortKey;
        const label = button.textContent.trim();
        const header = button.closest("th");
        const disabled = key === "turnover" && !hasAmount;
        button.setAttribute("aria-disabled", disabled);
        if (sortKey === key) {
          header.setAttribute("aria-sort", direction);
          button.dataset.direction = direction;
          status = label + sortLabels[direction];
        } else delete button.dataset.direction;
        const next = sortLabels[nextDirection(key)];
        const action = next ? "按" + label + next : "恢复默认排序";
        let context = "";
        if (original && key === "price") context = liveNote ?
          "已授权时更新可见行和所选标的，其他为上次成交、收盘价或参考价。" : "当前显示本地收盘价或参考价，非实时。";
        if (key === "change") context = original ? "当日涨跌。" : "UTC 00:00 开盘以来的涨跌。";
        if (key === "turnover") context = (original ? "当日" : "24 小时") + label + "。";
        if (!original && (key === "price" || key === "turnover")) context += "同一计价币内排序。";
        button.title = disabled ? noTurnover + "，成交量不等于成交额" : context + action;
        button.setAttribute("aria-label", label + "，" + button.title);
      }
      sortStatus.classList.add("sr-only");
      if (sortStatus.textContent !== status) sortStatus.textContent = status;
    }
    for (const button of sortButtons) {
      button.append(find("[data-sort-arrows]").content.cloneNode(true));
      button.addEventListener("click", () => {
        if (button.getAttribute("aria-disabled") === "true") {
          sortStatus.textContent = noTurnover;
          sortStatus.classList.remove("sr-only");
          return;
        }
        direction = nextDirection(button.dataset.sortKey);
        sortKey = direction ? button.dataset.sortKey : "";
        draw(true);
      });
    }
    function updateRow(item) {
      const value = prices[item.symbol];
      const trade = latestPrint(item.symbol, value);
      const current = trade?.price ?? value?.price;
      const price = decimalDisplay(current);
      item.price.textContent = price.length <= 8 ? price :
        (Number(current) < .0001 ? tinyPrice : compactPrice).format(current);
      if (original && item.currency && current != null) {
        const unit = document.createElement("span");
        unit.className = "finance-pair-name";
        const marker = trade ? printMarker(trade) : "";
        const oldDate = marker.startsWith("上次 ") || marker.startsWith("参考 ") ? marker.slice(3) : "";
        unit.textContent = item.currency + (trade ? " · " + (oldDate ? marker.slice(0, 2) : marker) : "");
        item.price.append(unit);
        if (oldDate) {
          const date = document.createElement("span");
          date.className = "finance-pair-name";
          date.textContent = oldDate;
          item.price.append(date);
        }
      }
      const change = listChange(item.symbol);
      item.change.textContent = changeText(change);
      item.change.className = change != null ? up(change) : "";
      const amount = metric(value, "turnover");
      const volumeOnly = original && amount == null;
      const quantity = volumeOnly ? numeric(value?.value) : amount;
      const unit = volumeOnly ? "股" : (original ? item.currency : item.quote);
      item.value.textContent = quantity == null ? "" :
        (volumeOnly ? "量 " : "") + compactVolume.format(quantity) + " " + unit;
      item.price.title = value?.price ?? "";
      item.change.title = change != null ? change + "%" : "";
      item.value.title = quantity == null ? "" :
        (volumeOnly ? "成交量 " : "成交额 ") + decimalDisplay(quantity) + " " + unit;
      if (original) item.price.title = [value?.price, item.coverage?.unit || item.currency, item.venue,
        value?.time && new Date(value.time).toISOString().slice(0, 10), value?.source || "本地档案"].filter(Boolean).join(" · ");
      if (trade) item.price.title = trade.price + " " + item.currency + " · " + printLabel(trade);
    }
    function draw(reset = false) {
      const position = reset ? 0 : scroller.scrollTop;
      const limit = reset ? size : Math.max(size, rows.size);
      const term = searchKey(search.value);
      matches = pairs.filter(pair => [pair.symbol, pair.exchangeCode, pair.binanceSymbol, pair.name, pair.fullName,
        pair.shortName, pair.chineseName, pair.quote_name, pair.venue, pairLabel(pair)].some(value =>
        value && searchKey(value).includes(term)) &&
        (!quote?.value || pair.quote === quote.value) &&
        (!only.checked || favorites.has(pair.symbol)));
      // Most US names contain "Class", so CL is easily buried under partial
      // hits. Keep an exact visible, snapshot or qualified ticker at the top.
      const exact = new Set(original && term && root.dataset.directoryRegion === "us" ? matches.filter(pair =>
        [pair.base, pair.symbol, pair.binanceSymbol].some(value => value && searchKey(value) === term)) : []);
      matches.sort((a, b) => {
        const exactFirst = Number(exact.has(b)) - Number(exact.has(a));
        return exactFirst || compare(a, b);
      });
      showSort();
      rows.clear();
      body.replaceChildren();
      appendRows(limit);
      if (!matches.length) {
        const noFavorites = original && only.checked && !term;
        const message = noFavorites ? "当前目录中暂无自选标的" : "没有符合条件的" + entity;
        cell(body.insertRow(), pairs.length ? message : emptyDirectory).colSpan = 4;
      }
      scroller.scrollTop = position;
      count.textContent = original || matches.length ? matches.length + " 个" + entity : "";
      syncVisibleTickers();
    }
    function appendRows(limit) {
      for (const pair of matches.slice(rows.size, limit)) {
        const row = body.insertRow();
        const button = document.createElement("button");
        button.type = "button";
        button.append(bookmarkIcon.content.cloneNode(true));
        button.setAttribute("aria-label", "自选 " + (original ? pair.base : pair.symbol));
        button.setAttribute("aria-pressed", favorites.has(pair.symbol));
        button.addEventListener("click", () => {
          toggleFavorite(pair.symbol);
          refreshFavorites();
        });
        row.insertCell().append(button);
        const link = document.createElement("a");
        link.href = marketUrl(pair.symbol);
        link.className = "finance-asset-link";
        const label = document.createElement("span");
        label.textContent = original ? pair.base : pair.base + "/" + pair.quote;
        link.title = pairLabel(pair);
        if (Object.hasOwn(pair, "displayName")) {
          label.className = "finance-pair-compact";
          if (link.title !== label.textContent) {
            label.append(document.createElement("wbr"), link.title.slice(label.textContent.length));
          }
        } else if (pair.name && link.title !== label.textContent) {
          const name = document.createElement("span");
          name.className = "finance-pair-name";
          name.textContent = pair.name;
          label.append(name);
        }
        link.setAttribute("aria-label", link.title);
        link.append(assetLogo(pair), label);
        row.classList.add("finance-asset-row");
        row.addEventListener("click", event => {
          if (event.target.closest("button") || event.button !== 0 || event.ctrlKey || event.metaKey ||
              event.shiftKey || event.altKey || (event.detail < 2 && window.getSelection()?.toString())) return;
          if (selectedSymbol === pair.symbol) {
            // A real link preserves Enter, context menus and modified clicks.
            if (!event.target.closest("a")) location.assign(link.href);
            return;
          }
          event.preventDefault();
          clearTimeout(selectionTimer);
          // The desktop summary sits above the table. Its loading state and
          // variable-length labels must not move a row between the two clicks.
          if (matchMedia("(min-width: 78rem)").matches) {
            summary.style.height = summary.getBoundingClientRect().height + "px";
            summary.style.overflow = "clip";
            selectionTimer = setTimeout(() => {
              summary.style.height = summary.style.overflow = "";
            }, 600);
          } else {
            summary.style.height = summary.style.overflow = "";
            find('[data-panel-target="chart"]')?.click();
            selectionTimer = setTimeout(() => summary.scrollIntoView({block: "start"}), 500);
          }
          chooseSymbol(pair.symbol, pair.base);
        });
        const value = document.createElement("span");
        value.className = "finance-row-value";
        row.insertCell().append(link, value);
        const item = {...pair, link, button, value, price: cell(row, empty), change: cell(row, empty)};
        rows.set(pair.symbol, item);
        updateRow(item);
      }
      syncSelection();
    }
    function visibleCodes() {
      // Variable row heights make scrollTop / firstRowHeight inaccurate.
      const {top, bottom} = scroller.getBoundingClientRect();
      const items = body.rows;
      let lo = 0, hi = rows.size;
      while (lo < hi) {
        const mid = (lo + hi) >> 1;
        if (items[mid].getBoundingClientRect().bottom > top) hi = mid;
        else lo = mid + 1;
      }
      const codes = [];
      for (let i = lo; i < rows.size && codes.length < 30; i++) {
        if (items[i].getBoundingClientRect().top >= bottom) break;
        if (!matches[i].catalogOnly) codes.push(matches[i].symbol);
      }
      return codes;
    }
    function syncVisibleTickers() {
      if (original) return queuePrints();
      if (market !== "spot") return;
      const rowHeight = body.rows[0]?.offsetHeight || 30;
      const start = Math.max(0, Math.floor(scroller.scrollTop / rowHeight) - 2);
      const visible = matches.slice(start, Math.min(start + size, rows.size));
      const codes = new Set(visible.map(pair => pair.symbol));
      for (const code of liveDaily.keys()) if (!codes.has(code) && code !== selectedSymbol) liveDaily.delete(code);
      setStreams("list", visible.flatMap(pair => [pair.symbol.toLowerCase() + "@ticker", pair.symbol.toLowerCase() + "@kline_1d"]));
    }
    function refreshFavorites() {
      if (only.checked) draw();
      else syncSelection();
      watch.syncFavorite();
    }
    async function refresh() {
      const scoped = scopeControls.length > 0;
      const key = marketsUrl();
      if (!scoped && loading) return;
      if (scoped && directoryRequest?.key === key) return;
      if (!scoped && market === "spot" && !pairs.length) {
        const cached = readMarketCache();
        if (cached) applyMarketCache(cached);
      }
      directoryRequest?.controller.abort();
      const controller = new AbortController();
      if (scoped) {
        directoryRequest = {controller, key};
        workspace.inert = true;
        workspace.setAttribute("aria-busy", "true");
        note("正在读取当前目录…");
      }
      loading = true;
      setMarketLoading(true, pairs.length > 0, pairs.length
        ? "正在更新币安交易对和行情…" : "正在读取币安目录和行情，首次载入可能需要几秒…");
      try {
        const result = await read(key, controller.signal);
        if (controller.signal.aborted) return;
        if (scoped && result.directory) {
          assetLogos = result.directory.logos;
          const merckNotice = find("[data-merck-logo-notice]");
          if (merckNotice) merckNotice.hidden = !assetLogos.MRK?.merckNotice;
          let changed = false;
          for (const old of [...favorites]) {
            const canonical = result.directory.aliases[old];
            if (typeof canonical !== "string" || canonical === old) continue;
            favorites.delete(old);
            favorites.add(canonical);
            changed = true;
          }
          if (changed) {
            try { localStorage.setItem(favoritesKey, JSON.stringify([...favorites])); } catch { /* Optional. */ }
          }
        }
        priceState = result.ticker || result.catalog;
        if (result.ticker?.data) {
          for (const [symbol, value] of Object.entries(result.ticker.data)) {
            const previous = prices[symbol];
            if (!original && value.dailyOpen == null && previous?.dailyDate === utcDay()) {
              value.dailyOpen = previous.dailyOpen;
              value.dailyDate = previous.dailyDate;
              value.dailyClose = previous.dailyClose;
            }
            if (!previous || previous.time < value.time || (!original && previous.time === value.time)) prices[symbol] = value;
            else if (!original && value.dailyOpen != null) {
              prices[symbol].dailyOpen = value.dailyOpen;
              prices[symbol].dailyDate = value.dailyDate;
              prices[symbol].dailyClose = value.dailyClose;
            }
          }
        }
        if (result.catalog.data) {
          pairs = Object.values(result.catalog.data);
          if (original) {
            // Numeric-looking HK object keys may be reordered by JSON.parse.
            const rank = pair => Number.isSafeInteger(pair.defaultRank) && pair.defaultRank > 0
              ? pair.defaultRank : Number.MAX_SAFE_INTEGER;
            pairs.sort((a, b) => rank(a) - rank(b));
          }
          if (quote) setQuoteOptions(pairs.map(pair => pair.quote));
          if (!selectedSymbol || (scoped && !Object.hasOwn(result.catalog.data, selectedSymbol))) {
            const first = result.directory?.symbol || pairs[0]?.symbol || "";
            chooseSymbol(first, result.catalog.data[first]?.base);
          }
        }
        if (original) {
          // Count the displayed catalogue, not the backing archive or stored favourites.
          if (pairs.length) {
            const histories = pairs.filter(item => Object.hasOwn(result.ticker?.data || {}, item.symbol)).length;
            const snapshot = root.dataset.directoryRegion === "hk"
              ? ["hk_parameters", "reviewed_us_and_hk_parameters"].includes(result.catalog.coverage)
              : result.catalog.coverage === "reviewed_us_and_hk_parameters";
            const catalogueScope = snapshot ? "币安目录快照，非实时交易状态" : "已核对目录，非实时交易状态";
            note("收录 " + pairs.length + " 个标的 · " + catalogueScope + " · 本地历史 " + histories);
          } else {
            emptyDirectory = result.catalog.state === "ok" ? "暂无可展示的标的" : "暂未取得标的目录";
            note(emptyDirectory);
          }
        } else report(priceState, connected);
        if (!selectedSymbol) watch.showMarketStatus(result.catalog.state);
        draw(scoped && settledDirectory !== key);
        saveMarketCache(result);
        settledDirectory = key;
      } catch {
        if (controller.signal.aborted) return;
        note(scoped ? "目录暂不可用，再点当前分类重试。" :
          pairs.length ? "保留本机缓存，当前网络行情暂不可用。" : "暂时无法取得行情");
        if (!selectedSymbol) watch.showMarketStatus("unavailable");
        if (scoped) {
          settledDirectory = undefined;
          pairs = [];
          chooseSymbol("");
          emptyDirectory = "暂时无法取得当前目录";
          watch.showMarketStatus("unavailable");
          draw(true);
        }
      } finally {
        if (scoped && directoryRequest?.controller === controller) {
          directoryRequest = undefined;
          workspace.inert = false;
          workspace.removeAttribute("aria-busy");
        }
        loading = false;
        setMarketLoading(false);
      }
    }

    if (scopeControls.length) {
      const official = find("[data-directory-official]");
      function showDirectory(url, push = false) {
        const params = url.searchParams;
        const region = params.get("region") === "hk" ? "hk" : "us";
        const type = params.get("type") === "etf" ? "etf" : "stock";
        const changed = region !== root.dataset.directoryRegion || type !== root.dataset.directoryType;
        if (changed) {
          if (push) history.pushState(null, "", url.href);
          root.dataset.directoryRegion = region;
          root.dataset.directoryType = type;
          search.value = "";
          sortKey = direction = "";
          clearTimeout(selectionTimer);
          summary.style.height = summary.style.overflow = "";
          const values = {region, type};
          for (const {link, axis, value} of scopeControls) {
            const href = new URL(link.href);
            for (const key of ["region", "type"]) href.searchParams.set(key, key === axis ? value : values[key]);
            link.href = href.href;
            if (values[axis] === value) link.setAttribute("aria-current", "page");
            else link.removeAttribute("aria-current");
          }
          official.href = "https://www.binance.com/zh-CN/markets/tradfi-" +
            region.toUpperCase() + "-" + (type === "etf" ? "ETFs" : "Stocks");
        }
        if (settledDirectory !== marketsUrl() || directoryRequest) refresh();
      }

      for (const {link} of scopeControls) {
        link.addEventListener("click", event => {
          if (event.defaultPrevented || event.button !== 0 || event.ctrlKey || event.metaKey ||
              event.shiftKey || event.altKey) return;
          event.preventDefault();
          showDirectory(new URL(link.href), true);
        });
      }
      window.addEventListener("popstate", () => showDirectory(new URL(location.href)));
    }
    for (const input of [search, quote, only].filter(Boolean)) {
      input.addEventListener(input === search ? "input" : "change", () => draw(true));
    }
    scroller.addEventListener("scroll", () => {
      if (rows.size < matches.length && scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 110) {
        appendRows(rows.size + size);
      }
      syncVisibleTickers();
    }, {passive: true});
    function updateQuote(code, ticker, reset = false) {
      if (!reset && prices[code]?.time > ticker.time) return;
      if (ticker) prices[code] = ticker;
      else delete prices[code];
      if (rows.has(code)) updateRow(rows.get(code));
    }
    return {refresh, onEvent, onState, syncSelection, refreshFavorites, updateQuote, visibleCodes,
      redrawPrice(code) { if (rows.has(code)) updateRow(rows.get(code)); },
      missingSnapshot: () => !priceState || priceState.state === "unavailable"};
  }

  function detail() {
    let symbol = "", lower = "";
    const interval = find("[data-interval]");
    const favorite = find("[data-favorite]");
    const watchTitle = find("[data-pair-title]");
    const watchLogo = find("[data-pair-logo]");
    const watchBody = find("[data-watch-body]");
    const watchStats = find("[data-watch-stats]");
    const chartPanel = find("#finance-chart-panel");
    const chartModeButtons = [...root.querySelectorAll("button[data-chart-mode]")];
    const tradingTools = find("[data-tradingview-tools]");
    const chartExpand = find("[data-chart-expand]");
    const depthView = find("[data-depth-view]");
    const depthCanvasMain = find("[data-depth-chart-main]");
    const depthViewState = find("[data-depth-view-state]");
    const spotTabs = [...root.querySelectorAll("[data-instrument-tab]")];
    const spotPanes = [...root.querySelectorAll("[data-instrument-pane]")];
    let spotStats, statsRequest, statsReadAt = 0, statsAttemptAt = 0, selectedTab = "quote";
    let profileRequest, profileReadAt = 0;
    let flowRequest, flowReadAt = 0, flowPeriod = "DAY_1";
    const watchStatus = find("[data-watch-status]");
    const fallback = find("[data-market-fallback]");
    const chartRoot = find("[data-chart]");
    const periodMenu = find("[data-period-menu]");
    const indicatorMenu = find("[data-indicators]");
    const checkIcon = find("[data-check-icon]");
    const chartLegend = find("[data-chart-legend]");
    const historyStatus = find("[data-history-status]");
    const store = {trades: [], depth: null, ticker: null, candles: new Map()};
    let chart, candleSeries, lineSeries, volumeSeries, pair, connected = false, last, loading = false, revision = 0, request;
    let historyState, historySeries, dailyCandle, dailyLiveTime = 0;
    let olderRequest, historyCursor, earliest, historyEnded = false, historyError = "", fromCache = "";
    let historyTimer, historyFailures = 0, latestTime = 0, liveCandle;
    let quoteTimer, quoteRequest;
    let centeredBook = false;
    let threshold = null, previousPrice = null;
    const alertMessage = find("[data-alert-message]");
    const indicatorOptions = [
      ["MA5", 5, "ma", "#a46d27"], ["MA10", 10, "ma", "#7c75dc"], ["MA20", 20, "ma", "#b37b37"],
      ["MA60", 60, "ma", "#2d949c"], ["MA120", 120, "ma", "#b85686"],
      ["EMA12", 12, "ema", "#4793db"], ["EMA26", 26, "ema", "#d27842"],
      ["BOLL20", 20, "boll", "#597abd"], ["Donchian20", 20, "donchian", "#9176b9"]
    ];
    const indicatorSeries = new Map();
    const selectedIndicators = new Set();
    const depthCanvas = find("[data-depth-chart]");
    const depthInfo = find("[data-depth-info]");
    let chartMode = "basic", drawingTool = "cursor", pendingTrendPoint = null;
    const drawingPriceLines = [], drawingSeries = [];
    const sourceLink = find("[data-original-source]");
    const onlineSource = find("[data-online-source]");
    let onlineRows = [], archiveTicker, intradaySeries, hasOnlineDaily = false;
    let sessionRows = [], sessionSource, onlineDailyRows = [], sessionRange = 30, sessionRequestedAt = 0;
    const originalCoverage = find("[data-original-coverage]");
    const dailyAudit = find("[data-daily-audit]");
    const dailySourceToggle = find("[data-daily-source-toggle]");
    let separateDaily, useSeparateDaily = false;
    let fullBook, waitingDepth = [], bookRevision = 0, bookLoading = false, bookRetry = 0;
    const names = {group: "资产类别", markPrice: "标记价", indexPrice: "指数价",
      lastFundingRate: "资金费率", nextFundingTime: "下次结算"};
    const nativePeriod = () => interval.selectedOptions[0].dataset.native;
    const periodicSnapshot = () => interval.value !== "line" && nativePeriod() !== interval.value;
    const streams = () => [lower + "@ticker", lower + "@depth20@100ms", lower + "@trade", lower + "@kline_1d",
      ...(periodicSnapshot() || nativePeriod() === "1d" ? [] : [lower + "@kline_" + nativePeriod()]),
      ...(depthCanvas.parentElement.open || chartMode === "depth" ? [lower + "@depth@100ms"] : [])];
    function watchNote(text) { watchStatus.textContent = text; }
    function showWatchStatus() {
      if (last?.state === "ok") watchNote("");
      else report(last, connected, watchNote);
    }
    function onState(value) {
      if (value) return;
      connected = false;
      dailyLiveTime = 0;
      previousPrice = null;
      resetDepthBook();
      showWatchStatus();
    }
    function syncFavorite() { favorite.setAttribute("aria-pressed", favorites.has(symbol)); }
    function showMarketStatus(state) {
      watchNote(stateText[state] || (original ? "暂无可展示的标的" : "选择" + entity + "查看行情。"));
      // TradFi links refer to a specific archive and cannot be shown without a pair.
      fallback.hidden = original || state === "ok";
    }
    function setSymbol(next, display = next) {
      if (next === symbol) return;
      symbol = next;
      lower = next.toLowerCase();
      revision++;
      request?.abort();
      setStreams("watch", []);
      pair = last = store.depth = store.ticker = archiveTicker = dailyCandle = null;
      dailyLiveTime = 0;
      statsRequest?.abort();
      statsRequest = spotStats = undefined;
      statsReadAt = statsAttemptAt = 0;
      profileRequest?.abort(); flowRequest?.abort();
      profileRequest = flowRequest = undefined;
      profileReadAt = flowReadAt = 0;
      historyState = undefined;
      connected = centeredBook = false;
      store.trades = [];
      store.candles.clear();
      if (original) {
        hasOnlineDaily = false;
        interval.value = "1d";
        updatePeriod();
        originalCoverage.hidden = true;
        dailyAudit.hidden = true;
        dailyAudit.open = false;
      }
      resetHistory();
      if (chart) {
        clearTradingDrawings();
        drawCandles(false);
      }
      threshold = previousPrice = null;
      if (alertMessage) {
        find("[data-threshold]").value = "";
        alertMessage.textContent = "页面打开时检测价格跨越。";
      }
      if (!original) {
        find("[data-depth]").replaceChildren();
        find("[data-trades]").replaceChildren();
        depthCanvas.width = depthCanvas.width;
        depthInfo.textContent = "";
        if (depthCanvasMain) depthCanvasMain.width = depthCanvasMain.width;
        if (depthViewState) depthViewState.textContent = next && chartMode === "depth" ? "正在读取盘口深度…" : "";
      }
      find("[data-extra]").hidden = true;
      for (const stat of root.querySelectorAll("[data-stat]")) {
        stat.className = "";
        stat.removeAttribute("title");
        stat.textContent = empty;
      }
      for (const status of root.querySelectorAll("[data-state]")) status.textContent = "正在读取…";
      if (!original) resetDepthBook();
      watchTitle.textContent = display || "看盘";
      watchLogo.replaceChildren();
      watchBody.hidden = !next;
      watchStats.hidden = favorite.hidden = fallback.hidden = true;
      if (!original && find("[data-original]")) find("[data-original]").href = "https://www.binance.com/zh-CN";
      syncFavorite();
      if (next) {
        watchNote("正在读取 " + display + " 行情…");
        refresh();
      } else {
        watchNote("选择" + entity + "查看行情。");
      }
    }
    function chartTheme() {
      const css = getComputedStyle(root);
      return {layout: {background: {color: css.getPropertyValue("--surface").trim()}, textColor: css.getPropertyValue("--ink").trim()},
        grid: {vertLines: {color: css.getPropertyValue("--line").trim()}, horzLines: {color: css.getPropertyValue("--line").trim()}}};
    }
    function prepareChart() {
      if (chart || !window.LightweightCharts) return;
      const lib = window.LightweightCharts;
      chart = lib.createChart(chartRoot, {...chartTheme(), autoSize: true,
        timeScale: {timeVisible: !original || nativePeriod() !== "1d", secondsVisible: false,
          lockVisibleTimeRangeOnResize: true, tickMarkFormatter: (time, type) => {
            if (!original || type < lib.TickMarkType.Time || !pair?.timezone || nativePeriod() === "1d") return null;
            return new Date(time * 1000).toLocaleTimeString("zh-CN", {
              timeZone: pair.timezone, hour: "2-digit", minute: "2-digit", hour12: false});
          }},
        localization: {locale: "zh-CN", timeFormatter: time => original
          ? originalDate(time * 1000) : new Date(time * 1000).toLocaleString("zh-CN", {hour12: false})}});
      candleSeries = chart.addSeries(lib.CandlestickSeries, {upColor: "#16805b", downColor: "#c34751",
        borderVisible: false, wickUpColor: "#16805b", wickDownColor: "#c34751"});
      lineSeries = chart.addSeries(lib.LineSeries, {color: "#4788bc", lineWidth: 2, visible: false});
      volumeSeries = chart.addSeries(lib.HistogramSeries, {priceScaleId: "", priceFormat: {type: "volume"}});
      volumeSeries.priceScale().applyOptions({scaleMargins: {top: .8, bottom: 0}});
      new MutationObserver(() => chart.applyOptions(chartTheme())).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});
      chart.timeScale().subscribeVisibleLogicalRangeChange(range => {
        if (range && range.from < 40) queueHistory();
      });
    }
    function asCandle(row) {
      const [time, open, high, low, close, volume] = row.map(Number);
      return [{time: time / 1000, open, high, low, close}, {time: time / 1000, value: volume,
        color: close >= open ? "#16805b80" : "#c3475180"}];
    }
    function currentDailyCandle() {
      return dailyCandle?.[0] === utcDay() ? dailyCandle : null;
    }
    function drawTicker() {
      const trade = latestPrint(symbol, store.ticker);
      if (original) {
        let kind = "最新/参考价";
        if (trade) kind = trade.feed === "tencent_hk" ? "参考报价" : trade.feed === "yahoo_hk" ? "上次价格" :
          freshPrint(trade) ? "最近成交" : "上次成交";
        else if (store.ticker && store.ticker === archiveTicker) kind = "档案价（非实时）";
        else if (store.ticker?.feed && !store.ticker.quotedAt) kind = "日终价（非实时）";
        find("[data-price-kind]").textContent = kind;
      }
      if (liveNote) {
        const info = [trade && printLabel(trade), printStatus];
        if (!trade && prints.has(symbol) && !printStatus) info.push("价格不比已有报价新，保留原价。");
        if (trade && store.ticker?.time && !store.ticker.quotedAt) {
          info.push("其余统计按 " + new Date(store.ticker.time).toISOString().slice(0, 10) + " 日线");
        }
        liveNote.textContent = info.filter(Boolean).join(" · ");
        liveNote.hidden = !liveNote.textContent;
      }
      for (const el of root.querySelectorAll("[data-stat]")) {
        const field = el.dataset.stat;
        let value = field === "price" && trade ? trade.price : store.ticker?.[field];
        if (field === "change" && original) value = sessionChange(store.ticker);
        let price = original && !(field === "price" && trade) && pair.coverage?.source === "Yahoo Finance" && value != null
          ? quotedPrice.format(value) : decimalDisplay(value);
        if (field === "price" && spotTabs.length) price = price.replace(/^\d+/, integer => integer.replace(/\B(?=(\d{3})+(?!\d))/g, ","));
        el.textContent = field === "change" ? changeText(value) : (field === "value" || field === "volume") && value != null
          ? compactVolume.format(value) + (original ? "" : " " + (field === "volume" ? pair?.base || "" : pair?.quote || ""))
          : price + (original && field === "price" && value != null ? " " + (pair.coverage?.unit || pair.currency) : "");
        if (original && spotTabs.length && field === "price" && value != null) {
          const unit = document.createElement("span");
          unit.className = "finance-price-unit";
          unit.textContent = pair.coverage?.unit || pair.currency;
          el.replaceChildren(price, " ", unit);
        }
        el.title = (field === "value" || field === "volume") && value != null ? decimalDisplay(value) +
          (original ? "" : " " + (field === "volume" ? pair?.base || "" : pair?.quote || "")) : value ?? "";
        if (field === "change" && !original) {
          el.title = "币安 ticker/24hr 滚动24小时涨跌幅";
        }
        if (field === "change" && original && value != null) {
          el.title = new Date(store.ticker.time).toISOString().slice(0, 10) + " · 日 K 开盘至收盘";
        }
        el.className = field === "change" && value != null ? up(value) : "";
      }
      if (original) {
        if (spotTabs.length) drawSessionData();
      } else if (spotTabs.length) {
        drawSpotData();
        if (selectedTab === "info" && !find('[data-coin-content="profile"]').hidden) refreshAssetProfile();
        if (selectedTab === "data") refreshSpotFlow();
      }
    }
    function setSpotStatus(message) {
      for (const el of root.querySelectorAll("[data-statistics-status]")) el.textContent = message;
    }
    function showSpotIdentity() {
      if (original || !spotTabs.length || !pair) return;
      const rules = pair.rules || {};
      const values = {
        base: pair.base, name: pair.name, pair: pair.base + "/" + pair.quote,
        baseAsset: assetLabel(pair.base, pair.name), quoteAsset: assetLabel(pair.quote, pair.quote_name),
        status: "币安目录在列", ...rules,
        orderTypes: rules.orderTypes?.join("、"),
      };
      for (const el of root.querySelectorAll("[data-info]")) {
        const value = values[el.dataset.info];
        el.textContent = value == null || value === "" ? empty : (typeof value === "string" && /^\d+\.\d+$/.test(value) ? decimalDisplay(value) : value);
      }
      find("[data-base-unit]").textContent = "(" + pair.base + ")";
    }
    function profileValue(key, value, unit) {
      if (value == null || value === "") return empty;
      if (key.endsWith("Date")) return String(value).slice(0, 10);
      if (key === "rank") return "No. " + value;
      if (["dominance", "volumeRatio"].includes(key)) return Number(value).toFixed(key === "dominance" ? 4 : 2) + "%";
      if (["marketCap", "fullyDiluted", "volume"].includes(key)) return "$" + compactVolume.format(value);
      if (["circulating", "maxSupply", "totalSupply"].includes(key)) {
        const grouped = decimalDisplay(value).replace(/^\d+/, integer => integer.replace(/\B(?=(\d{3})+(?!\d))/g, ","));
        return grouped + " " + (unit || "");
      }
      if (["high", "low", "issuePrice"].includes(key)) return "$" + decimalDisplay(value);
      return decimalDisplay(value);
    }
    async function refreshAssetProfile() {
      if (!symbol || profileRequest || Date.now() - profileReadAt < 60000) return;
      const controller = new AbortController();
      profileRequest = controller;
      profileReadAt = Date.now();
      const code = symbol, status = find("[data-profile-status]");
      status.textContent = "正在读取…";
      try {
        const data = await read("market/spot/" + encodeURIComponent(code) + "/?part=info", controller.signal);
        if (code !== symbol || controller.signal.aborted) return;
        const profile = data.profile;
        find("[data-profile-name]").textContent = profile.name || data.pair.base;
        for (const el of root.querySelectorAll("[data-profile]")) {
          const value = profile[el.dataset.profile];
          el.textContent = el.dataset.profile === "maxSupply" && profile.infiniteSupply ? "∞ " + profile.unit :
            profileValue(el.dataset.profile, value, profile.unit);
          el.title = value == null ? "" : String(value);
        }
        const supply = Number(profile.circulating), maximum = Number(profile.maxSupply ?? profile.totalSupply);
        find("[data-supply-meter]").style.width = maximum > 0 && supply > 0 ? Math.min(supply / maximum * 100, 100) + "%" : "0%";
        find("[data-profile-intro]").textContent = profile.introduction || "暂无已核对的中文介绍";
        status.textContent = profile.stale ? "上次可用数据" : profile.marketCap == null ? "部分资料暂不可用" :
          profile.time ? "更新于 " + new Date(profile.time).toLocaleString("zh-CN", {hour12: false}) : "";
        profileReadAt = Date.now();
      } catch {
        if (!controller.signal.aborted) status.textContent = "资料暂不可用，切换页面后可重试。";
      } finally {
        if (profileRequest === controller) profileRequest = undefined;
      }
    }
    for (const button of root.querySelectorAll("[data-coin-subtab]")) {
      button.addEventListener("click", () => {
        const selected = button.dataset.coinSubtab;
        for (const item of root.querySelectorAll("[data-coin-subtab]")) item.setAttribute("aria-pressed", String(item === button));
        for (const pane of root.querySelectorAll("[data-coin-content]")) pane.hidden = pane.dataset.coinContent !== selected;
        if (selected === "profile") refreshAssetProfile();
      });
    }
    function appendSquareImages(target, urls) {
      target.replaceChildren();
      for (const url of urls || []) {
        const img = document.createElement("img");
        img.src = url;
        img.alt = "帖子附图";
        img.loading = "lazy";
        img.referrerPolicy = "no-referrer";
        img.addEventListener("error", () => img.remove(), {once: true});
        target.append(img);
      }
      target.hidden = !target.childElementCount;
    }
    function squareDate(value) {
      if (!value) return "";
      const date = new Date(Number(value) < 1e12 ? Number(value) * 1000 : Number(value));
      return Number.isFinite(date.valueOf()) ? date.toLocaleString("zh-CN", {hour12: false}) : "";
    }
    function squareCard(post) {
      const card = document.createElement("article"), author = document.createElement("div");
      card.className = "finance-panel finance-square-post";
      author.className = "finance-square-author";
      const name = document.createElement("strong"), date = document.createElement("time");
      name.textContent = post.author || "广场用户";
      date.textContent = squareDate(post.date);
      author.append(name);
      if (post.verified) {
        const verified = document.createElement("span");
        verified.textContent = "已认证";
        author.append(verified);
      }
      author.append(date);
      card.append(author);
      if (post.title) {
        const title = document.createElement("h3");
        title.textContent = post.title;
        card.append(title);
      }
      const body = document.createElement("div"), pictures = document.createElement("div");
      body.className = "finance-square-text";
      const preview = post.text?.length > 300 ? post.text.slice(0, 300) + "…" : post.text || "";
      body.textContent = preview;
      if (original) {
        if (preview) card.append(body);
        if (post.url?.startsWith("https://")) {
          const link = document.createElement("a");
          link.href = post.url;
          link.target = "_blank";
          link.rel = "noopener noreferrer";
          link.textContent = "查看原文";
          card.append(link);
        }
        return card;
      }
      pictures.className = "finance-square-image-row";
      appendSquareImages(pictures, post.images?.slice(0, 3));
      card.append(body, pictures);
      const more = document.createElement("button");
      more.type = "button";
      more.className = "button finance-square-expand";
      more.textContent = "查看全文";
      let fullPost, expanded = false;
      more.addEventListener("click", async () => {
        if (expanded) {
          body.textContent = preview;
          appendSquareImages(pictures, post.images?.slice(0, 3));
          more.textContent = "查看全文";
          expanded = false;
          return;
        }
        more.disabled = true;
        more.textContent = "加载中…";
        try {
          if (!fullPost) {
            const result = await read("square/?post=" + encodeURIComponent(post.id));
            fullPost = result.post;
          }
          body.textContent = fullPost.text || post.text || "暂无正文";
          appendSquareImages(pictures, fullPost.images?.length ? fullPost.images : post.images);
          more.textContent = "收起";
          more.disabled = false;
          expanded = true;
        } catch {
          more.textContent = "重新读取全文";
          more.disabled = false;
        }
      });
      card.append(more);
      const metrics = document.createElement("div");
      metrics.className = "finance-square-metrics";
      for (const [label, key] of [["浏览", "views"], ["点赞", "likes"], ["评论", "comments"], ["分享", "shares"]]) {
        if (post[key] == null) continue;
        const item = document.createElement("span");
        item.textContent = label + " " + compactVolume.format(post[key]);
        metrics.append(item);
      }
      card.append(metrics);
      return card;
    }

    function initSquare() {
      const feed = find("[data-square-feed]");
      if (!feed) return;
      const status = find("[data-square-status]"), footer = find("[data-square-pagination]");
      const more = find("[data-square-more]");
      const streams = new Map(), cacheKey = original ? "personalos.finance.tradfi-news.v1." : "personalos.finance.square.v1.";
      const itemName = original ? "资讯" : "帖子";
      const buttons = [...root.querySelectorAll("[data-square-kind]")];
      const lifetime = 180000;
      let selected = "latest";
      function addPosts(stream, posts, prepend = false) {
        const cards = document.createDocumentFragment();
        for (const post of posts) {
          if (!post || typeof post.id !== "string" || stream.seen.has(post.id)) continue;
          cards.append(squareCard(post));
          stream.seen.add(post.id);
        }
        if (prepend) stream.grid.prepend(cards);
        else stream.grid.append(cards);
      }
      function streamFor(kind) {
        if (streams.has(kind)) return streams.get(kind);
        const grid = document.createElement("div");
        grid.className = "finance-square-grid";
        const stream = {grid, seen: new Set(), next: 0, refreshed: 0, attempted: 0, error: false};
        streams.set(kind, stream);
        try {
          const cached = JSON.parse(sessionStorage.getItem(cacheKey + kind));
          if (Array.isArray(cached?.posts) && Date.now() - cached.saved < 86400000) {
            addPosts(stream, cached.posts);
            stream.next = cached.nextPage ?? null;
            stream.refreshed = cached.saved;
          }
        } catch { /* Storage is optional. */ }
        return stream;
      }
      function update(stream) {
        status.textContent = stream.error
          ? stream.seen.size ? "暂未取得新" + itemName + "，已保留现有内容。" : "广场暂不可用。"
          : stream.seen.size ? "" : stream.loading ? "正在读取" + itemName + "…" : "暂无" + itemName;
        footer.hidden = !stream.error && (stream.next == null || !stream.seen.size);
        more.textContent = stream.error ? "重试" : "加载更多";
        more.disabled = Boolean(stream.loading);
        observer?.disconnect();
        if (!footer.hidden && !stream.loading && !stream.error) observer?.observe(footer);
      }
      async function load(kind, page) {
        const stream = streamFor(kind);
        if (stream.loading) return;
        stream.loading = true;
        stream.error = false;
        if (page === 0) stream.attempted = Date.now();
        if (kind === selected && selectedTab === "square") update(stream);
        try {
          const data = await read("square/?kind=" + kind + "&page=" + page + (original ? "&market=tradfi" : ""));
          if (data.state !== "ok" || !Array.isArray(data.posts)) throw new Error("Public feed unavailable");
          if (page === 0) {
            addPosts(stream, data.posts, true);
            if (stream.next === 0 || stream.next === 1) stream.next = data.nextPage ?? null;
            stream.refreshed = Date.now();
            if (!data.stale) {
              try {
                sessionStorage.setItem(cacheKey + kind, JSON.stringify({
                  posts: data.posts, nextPage: data.nextPage, saved: stream.refreshed,
                }));
              } catch { /* Storage is optional. */ }
            }
          } else {
            addPosts(stream, data.posts);
            stream.next = data.nextPage ?? null;
          }
        } catch {
          stream.error = true;
          stream.retryPage = page;
        } finally {
          stream.loading = false;
          if (kind === selected && selectedTab === "square") update(stream);
        }
      }
      function morePosts() {
        const stream = streamFor(selected);
        const page = stream.error ? stream.retryPage : stream.next;
        if (page != null) load(selected, page);
      }
      const observer = typeof IntersectionObserver === "function" ? new IntersectionObserver(entries => {
        if (selectedTab === "square" && entries.some(entry => entry.isIntersecting) && !streamFor(selected).error) morePosts();
      }, {rootMargin: "0px 0px 600px 0px"}) : null;
      function show() {
        const stream = streamFor(selected);
        if (feed.firstChild !== stream.grid) feed.replaceChildren(stream.grid);
        if (!stream.loading && Date.now() - stream.refreshed >= lifetime && Date.now() - stream.attempted >= 20000) {
          load(selected, 0);
        } else {
          update(stream);
        }
      }
      for (const button of buttons) {
        button.addEventListener("click", () => {
          selected = button.dataset.squareKind;
          for (const item of buttons) item.setAttribute("aria-pressed", String(item === button));
          show();
        });
      }
      more.addEventListener("click", morePosts);
      setTimeout(() => {
        const latest = streamFor("latest");
        if (!document.hidden && !latest.attempted && Date.now() - latest.refreshed >= lifetime) load("latest", 0);
      }, 1500);
      return show;
    }
    const showSquare = initSquare();
    const flowPeriods = {MINUTE_15: "15 分钟", HOUR_1: "1 小时", HOUR_4: "4 小时", DAY_1: "日线"};
    const flowSizes = {big: "大单", medium: "中单", small: "小单", total: "合计"};
    function drawFlowBuckets(flow) {
      const rows = flow?.rows || [], total = rows.find(row => row.size === "total");
      for (const el of root.querySelectorAll("[data-flow]")) {
        const value = total?.[el.dataset.flow];
        el.textContent = value == null ? empty : compactVolume.format(value);
        el.title = value == null ? "" : decimalDisplay(value);
        el.className = value == null ? "" : el.dataset.flow === "sell" ? "finance-down" : up(value);
      }
      const volume = Number(total?.buy) + Number(total?.sell);
      find("[data-buy-bar]").style.width = volume > 0 ? Number(total.buy) / volume * 100 + "%" : "0%";
      find("[data-sell-bar]").style.width = volume > 0 ? Number(total.sell) / volume * 100 + "%" : "0%";
      const table = find("[data-flow-buckets]");
      table.replaceChildren();
      for (const item of rows) {
        const row = table.insertRow();
        cell(row, flowSizes[item.size]);
        cell(row, decimalDisplay(item.buy), "finance-up");
        cell(row, decimalDisplay(item.sell), "finance-down");
        cell(row, decimalDisplay(item.net), up(item.net));
      }
    }
    async function refreshSpotFlow() {
      if (!symbol || flowRequest || Date.now() - flowReadAt < 30000) return;
      const controller = new AbortController();
      flowRequest = controller;
      flowReadAt = Date.now();
      const status = find("[data-flow-status]"), code = symbol, period = flowPeriod;
      const historyStatus = find("[data-flow-history-status]");
      if (!find("[data-flow-buckets]").rows.length) status.textContent = "正在读取资金流向…";
      try {
        const result = await read("market/spot/" + encodeURIComponent(code) + "/?part=flow&period=" + period, controller.signal);
        if (code !== symbol || period !== flowPeriod || controller.signal.aborted) return;
        const flow = result.capitalFlow, rows = result.flow.data || [];
        find("[data-flow-unit]").textContent = pair?.base || "";
        drawFlowBuckets(flow);
        const table = find("[data-flow-rows]");
        table.replaceChildren();
        for (const item of [...rows].reverse()) {
          const row = table.insertRow();
          cell(row, new Date(item.time).toISOString().slice(0, period === "DAY_1" ? 10 : 16).replace("T", " "));
          cell(row, decimalDisplay(item.buy), "finance-up");
          cell(row, decimalDisplay(item.sell), "finance-down");
          cell(row, decimalDisplay(item.net), up(item.net));
        }
        status.textContent = flow ? (flow.stale ? "上次可用数据 · " : "") + "更新于 " + squareDate(flow.time) :
          "该周期暂未取得订单分档数据。";
        historyStatus.textContent = rows.length ? (result.flow.stale ? "上次可用周期数据" : "") : "该周期的历史统计暂不可用。";
      } catch {
        if (!controller.signal.aborted) status.textContent = "资金流向暂不可用";
      } finally {
        if (flowRequest === controller) flowRequest = undefined;
      }
    }
    for (const button of root.querySelectorAll("[data-flow-period]")) {
      button.addEventListener("click", () => {
        const period = button.dataset.flowPeriod;
        if (flowPeriod === period && flowRequest) return;
        if (flowPeriod !== period) {
          drawFlowBuckets(null);
          find("[data-flow-rows]").replaceChildren();
          find("[data-flow-history-status]").textContent = "";
        }
        find("[data-flow-history-title]").textContent = "最近 7 根" + flowPeriods[period] + " K 线统计（UTC）";
        flowPeriod = period;
        for (const item of root.querySelectorAll("[data-flow-period]")) item.setAttribute("aria-pressed", String(item === button));
        flowRequest?.abort();
        flowRequest = undefined;
        flowReadAt = 0;
        refreshSpotFlow();
      });
    }
    function drawSessionData() {
      const target = find("[data-session-rows]");
      if (!target) return;
      const byDate = new Map(sessionRows.map(row => [row[0], row]));
      for (const row of onlineDailyRows) byDate.set(row[0], row);
      const rows = [...byDate.values()].sort((a, b) => b[0] - a[0]);
      const latest = rows[0];
      const ticker = store.ticker;
      for (const el of root.querySelectorAll("[data-return]")) {
        const days = Number(el.dataset.return);
        const reference = days && latest && rows.find(row => row[0] <= latest[0] - days * 86400000);
        const change = days ? barChange(reference?.[4], latest?.[4]) : sessionChange(ticker);
        el.textContent = changeText(change);
        el.className = change == null ? "" : up(change);
      }
      // Providers can have a more recent daily quote than the verified archive.
      // Use a single source for each displayed OHLCV row.
      const daily = ticker?.sessionOpen && (!latest || ticker.time >= latest[0])
        ? [ticker.time, ticker.sessionOpen, ticker.high, ticker.low, ticker.price, ticker.value] : latest;
      find("[data-session-date]").textContent = daily ? new Date(daily[0]).toISOString().slice(0, 10) : "";
      for (const el of root.querySelectorAll("[data-session-value]")) {
        el.textContent = decimalDisplay(daily?.[el.dataset.sessionValue]);
      }
      if (selectedTab !== "data") return;
      target.replaceChildren();
      for (const [date, open, high, low, close, volume] of rows.slice(0, sessionRange)) {
        const row = target.insertRow();
        cell(row, new Date(date).toISOString().slice(0, 10));
        for (const value of [open, high, low, close, volume]) cell(row, decimalDisplay(value));
        const change = barChange(open, close);
        cell(row, changeText(change), change == null ? "" : up(change));
      }
      const status = find("[data-session-status]");
      if (rows.length) status.textContent = [sessionSource, onlineDailyRows.length ? "含已核对的在线日线" : "",
        rows.length < sessionRange ? "可用 " + rows.length + " 个交易日" : ""].filter(Boolean).join(" · ");
    }
    async function refreshSessionData() {
      if (!symbol || Date.now() - sessionRequestedAt < 60000) return;
      sessionRequestedAt = Date.now();
      const status = find("[data-session-status]");
      if (!sessionRows.length) status.textContent = "正在读取日线…";
      try {
        const data = await read("market/tradfi/" + encodeURIComponent(symbol) + "/?part=statistics");
        if (!Array.isArray(data.rows)) throw new Error("Daily history unavailable");
        sessionRows = data.rows;
        sessionSource = data.source;
        status.textContent = sessionRows.length || onlineDailyRows.length ? "" : "暂无可用日线。";
        drawSessionData();
      } catch {
        status.textContent = sessionRows.length ? "日线暂未更新。" : "日线暂不可用，稍后重试。";
      }
    }
    for (const button of root.querySelectorAll("[data-session-range]")) {
      button.addEventListener("click", () => {
        sessionRange = Number(button.dataset.sessionRange);
        for (const option of root.querySelectorAll("[data-session-range]")) {
          option.setAttribute("aria-pressed", String(option === button));
        }
        drawSessionData();
      });
    }
    function drawSpotData() {
      const row = currentDailyCandle();
      const reference = spotStats?.date === utcDay() ? spotStats.references : {};
      for (const el of root.querySelectorAll("[data-return]")) {
        const open = el.dataset.return === "0" ? row?.[1] : reference?.[el.dataset.return];
        const value = row ? dailyChange(row[0], open, row[4]) : null;
        el.textContent = changeText(value);
        el.className = value == null ? "" : up(value);
      }
      const daily = {open: row?.[1], high: row?.[2], low: row?.[3], close: row?.[4], volume: row?.[5]};
      for (const el of root.querySelectorAll("[data-daily]")) {
        const field = el.dataset.daily, value = daily[field];
        el.textContent = value == null ? empty : decimalDisplay(value) + (field === "volume" ? " " + (pair?.base || "") : "");
      }
      for (const el of root.querySelectorAll("[data-ticker-data]")) {
        const field = el.dataset.tickerData, value = store.ticker?.[field];
        el.textContent = field === "change" ? changeText(value) : value == null ? empty : decimalDisplay(value) +
          (field === "volume" ? " " + (pair?.base || "") : field === "value" ? " " + (pair?.quote || "") : "");
        el.className = field === "change" && value != null ? up(value) : "";
      }
    }
    function drawSpotHistory() {
      const target = find("[data-daily-rows]");
      if (!target) return;
      const data = new Map((spotStats?.days || []).map(row => [row[0], row]));
      const current = currentDailyCandle();
      if (current) data.set(current[0], current);
      target.replaceChildren();
      for (const [opened, open, high, low, close, volume] of [...data.values()].sort((a, b) => b[0] - a[0])) {
        const row = target.insertRow();
        cell(row, new Date(opened).toISOString().slice(0, 10));
        for (const value of [open, high, low, close, volume]) cell(row, decimalDisplay(value));
        const change = Number(open) > 0 ? (Number(close) - Number(open)) / Number(open) * 100 : null;
        cell(row, changeText(change), change == null ? "" : up(change));
      }
    }
    async function refreshSpotStats() {
      const now = Date.now();
      if (original || !spotTabs.length || !pair || statsRequest || now - statsAttemptAt < 30000 ||
          (spotStats?.date === utcDay() && now - statsReadAt < 60000)) return;
      statsAttemptAt = now;
      const controller = new AbortController();
      statsRequest = controller;
      const code = symbol;
      setSpotStatus("正在读取历史表现…");
      try {
        const data = await read("market/spot/" + encodeURIComponent(code) + "/?part=statistics", controller.signal);
        if (code !== symbol || controller.signal.aborted) return;
        spotStats = data.statistics;
        statsReadAt = Date.now();
        const known = Object.keys(spotStats.references || {}).length;
        setSpotStatus(known === 5 && !spotStats.stale ? "" : "仅显示有可靠日线依据的周期数据。");
        drawSpotData();
        drawSpotHistory();
      } catch {
        if (!controller.signal.aborted && code === symbol) setSpotStatus("历史表现暂不可用，稍后重试。");
      } finally {
        if (statsRequest === controller) statsRequest = undefined;
      }
    }
    function selectInstrumentTab(target) {
      selectedTab = target.dataset.instrumentTab;
      for (const tab of spotTabs) {
        const selected = tab === target;
        tab.setAttribute("aria-selected", String(selected));
        tab.tabIndex = selected ? 0 : -1;
      }
      for (const pane of spotPanes) pane.hidden = pane.dataset.instrumentPane !== selectedTab;
      if (original && (selectedTab === "quote" || selectedTab === "data")) {
        drawSessionData();
        refreshSessionData();
      } else if (!original && (selectedTab === "quote" || selectedTab === "data")) {
        refreshSpotStats();
        if (selectedTab === "data") { drawSpotHistory(); refreshSpotFlow(); }
      } else if (!original && selectedTab === "info") {
        if (!find('[data-coin-content="profile"]').hidden) refreshAssetProfile();
      } else if (selectedTab === "square") {
        showSquare?.();
      }
    }
    for (const [index, tab] of spotTabs.entries()) {
      tab.addEventListener("click", () => selectInstrumentTab(tab));
      tab.addEventListener("keydown", event => {
        const next = {ArrowLeft: (index + spotTabs.length - 1) % spotTabs.length,
          ArrowRight: (index + 1) % spotTabs.length, Home: 0, End: spotTabs.length - 1}[event.key];
        if (next === undefined) return;
        event.preventDefault();
        selectInstrumentTab(spotTabs[next]);
        spotTabs[next].focus();
      });
    }
    function drawExtra(data) {
      const target = find("[data-extra]");
      const values = Object.entries({...data.pair, ...data.extra?.data})
        .filter(([key, value]) => names[key] && value != null);
      if (data.interest?.data != null) values.push(["interest", data.interest.data]);
      target.hidden = !values.length;
      target.replaceChildren(...values.map(([key, value]) => {
        const item = document.createElement("div");
        const title = document.createElement("dt");
        const description = document.createElement("dd");
        title.textContent = names[key] || "未平仓量";
        description.textContent = key === "nextFundingTime" ? (value > 0 ? new Date(value).toLocaleString("zh-CN") : empty) :
          (key === "lastFundingRate" ? changeText(Number(value) * 100) : value);
        item.append(title, description);
        return item;
      }));
    }
    function drawDepth() {
      if (!store.depth) {
        if (chartMode === "depth" && depthViewState) depthViewState.textContent = "正在读取实时盘口深度…";
        return;
      }
      const target = find("[data-depth]");
      const scroller = target.closest(".finance-scroll");
      const position = scroller.scrollTop;
      const askCount = Math.min(20, store.depth.asks.length);
      const rows = [...store.depth.asks.slice(0, 20).reverse().map(row => ["卖", ...row]),
        ...store.depth.bids.slice(0, 20).map(row => ["买", ...row])];
      target.replaceChildren();
      for (const [side, price, quantity] of rows) {
        const row = target.insertRow();
        cell(row, side, side === "买" ? "finance-up" : "finance-down");
        cell(row, decimalDisplay(price));
        cell(row, decimalDisplay(quantity));
      }
      if (!centeredBook && scroller.clientHeight && target.rows[askCount]) {
        const spread = target.rows[askCount].getBoundingClientRect().top - scroller.getBoundingClientRect().top;
        scroller.scrollTop = position + spread - scroller.clientHeight / 2;
        centeredBook = true;
      } else {
        scroller.scrollTop = position;
      }
      drawDepthPlot();
    }
    function drawDepthPlot() {
      drawDepthCanvas(depthCanvas, depthInfo, depthCanvas.parentElement.open);
      drawDepthCanvas(depthCanvasMain, depthViewState, chartMode === "depth" && !depthView?.hidden);
    }
    function drawDepthCanvas(canvas, info, visible) {
      if (!canvas || !visible) return;
      const width = canvas.clientWidth;
      const height = canvas.clientHeight;
      if (!width || !height) return;
      if (!store.depth) {
        if (info) info.textContent = "正在读取实时盘口…";
        return;
      }
      const ratio = window.devicePixelRatio || 1;
      canvas.width = Math.round(width * ratio);
      canvas.height = Math.round(height * ratio);
      const ctx = canvas.getContext("2d");
      ctx.scale(ratio, ratio);
      const levelsForPlot = fullBook ? [
        [...fullBook.bids].sort(([a], [b]) => Number(b) - Number(a)).slice(0, 1000),
        [...fullBook.asks].sort(([a], [b]) => Number(a) - Number(b)).slice(0, 1000),
      ] : [store.depth.bids, store.depth.asks];
      const levels = levelsForPlot.map(side => {
        let cumulative = 0;
        return side.map(([price, amount]) => [Number(price), cumulative += Number(amount)]);
      });
      const points = levels.flat();
      if (!points.length) return;
      if (info) info.textContent = fullBook ? "实时累计深度 · 每侧最多 1,000 档" : "当前盘口档位";
      const min = Math.min(...points.map(([price]) => price));
      const max = Math.max(...points.map(([price]) => price));
      const volume = Math.max(...points.map(([, amount]) => amount));
      const yBase = height - 22;
      const toX = price => 5 + (width - 10) * (price - min) / (max - min || 1);
      const toY = quantity => yBase - (yBase - 5) * quantity / (volume || 1);
      for (const [index, side] of levels.entries()) {
        if (!side.length) continue;
        const color = index === 0 ? "#16805b" : "#c34751";
        ctx.beginPath();
        ctx.moveTo(toX(side[0][0]), yBase);
        for (const [price, quantity] of side) ctx.lineTo(toX(price), toY(quantity));
        ctx.lineTo(toX(side.at(-1)[0]), yBase);
        ctx.closePath();
        ctx.fillStyle = color + "30";
        ctx.strokeStyle = color;
        ctx.fill();
        ctx.stroke();
      }
      ctx.fillStyle = getComputedStyle(root).getPropertyValue("--muted").trim();
      ctx.font = "11px sans-serif";
      ctx.fillText(String(min), 4, height - 5);
      ctx.textAlign = "right";
      ctx.fillText(String(max), width - 4, height - 5);
    }
    function clearTradingDrawings() {
      for (const line of drawingPriceLines.splice(0)) candleSeries?.removePriceLine(line);
      for (const series of drawingSeries.splice(0)) chart?.removeSeries(series);
      pendingTrendPoint = null;
      if (chartRoot) chartRoot.dataset.drawingCount = "0";
      const status = find("[data-drawing-status]");
      if (status) status.textContent = "";
    }
    function setDrawingTool(tool) {
      drawingTool = tool;
      pendingTrendPoint = null;
      for (const button of root.querySelectorAll("[data-chart-tool]")) {
        button.setAttribute("aria-pressed", String(button.dataset.chartTool === tool));
      }
      if (chartRoot) chartRoot.dataset.chartTool = tool;
      const status = find("[data-drawing-status]");
      if (status) status.textContent = tool === "horizontal" ? "点击图表放置水平价位线。" :
        tool === "trend" ? "依次点击两个位置绘制趋势线。" : "拖动查看行情，滚轮缩放。";
    }
    function setChartMode(mode) {
      if (!chartModeButtons.length || !["basic", "tradingview", "depth"].includes(mode)) return;
      chartMode = mode;
      chartPanel.dataset.chartMode = mode;
      chartRoot.setAttribute("aria-label", mode === "depth" ? "买卖盘口累计深度" :
        mode === "tradingview" ? "Trading View 行情图表" : "价格 K 线与成交量");
      updatePeriod();
      chartRoot.hidden = mode === "depth";
      depthView.hidden = mode !== "depth";
      tradingTools.hidden = mode !== "tradingview";
      for (const button of chartModeButtons) {
        button.setAttribute("aria-pressed", String(button.dataset.chartMode === mode));
      }
      if (mode === "depth") {
        depthViewState.textContent = store.depth ? "" : "正在读取实时盘口深度…";
        drawDepth();
      } else {
        if (mode === "tradingview") chartRoot.dataset.chartStyle = "tradingview";
        else delete chartRoot.dataset.chartStyle;
        chartRoot.dataset.chartTool = drawingTool;
        requestAnimationFrame(() => {
          if (chart && chartRoot.clientWidth && chartRoot.clientHeight) {
            chart.applyOptions({width: chartRoot.clientWidth, height: chartRoot.clientHeight});
          }
          if (selectedIndicators.size) drawIndicators(candleRows());
        });
      }
      setStreams("watch", streams());
      if (mode === "depth") {
        resetDepthBook();
        syncDepthBook();
      }
    }
    function setChartExpanded(expanded) {
      chartPanel.dataset.expanded = String(expanded);
      chartExpand.setAttribute("aria-pressed", String(expanded));
      chartExpand.textContent = expanded ? "还原视图" : "放大视图";
      chartExpand.setAttribute("aria-label", expanded ? "还原图表尺寸" : "放大图表视图");
      requestAnimationFrame(() => {
        if (chart && chartRoot.clientWidth && chartRoot.clientHeight) {
          chart.applyOptions({width: chartRoot.clientWidth, height: chartRoot.clientHeight});
        }
        drawDepthPlot();
      });
    }
    for (const button of chartModeButtons) {
      button.addEventListener("click", () => setChartMode(button.dataset.chartMode));
    }
    for (const button of root.querySelectorAll("button[data-chart-tool]")) {
      button.addEventListener("click", () => setDrawingTool(button.dataset.chartTool));
    }
    root.querySelector("[data-chart-clear]")?.addEventListener("click", clearTradingDrawings);
    chartExpand?.addEventListener("click", () => setChartExpanded(chartPanel.dataset.expanded !== "true"));
    document.addEventListener("keydown", event => {
      if (event.key === "Escape" && chartPanel?.dataset.expanded === "true") setChartExpanded(false);
    });
    chartRoot?.addEventListener("click", event => {
      if (chartMode !== "tradingview" || drawingTool === "cursor" || !chart || !candleSeries) return;
      const rect = chartRoot.getBoundingClientRect();
      const x = event.clientX - rect.left, y = event.clientY - rect.top;
      if (y < 0 || y > rect.height * .78) return;
      const price = candleSeries.coordinateToPrice(y);
      const time = chart.timeScale().coordinateToTime(x);
      if (price == null || time == null) return;
      if (drawingTool === "horizontal") {
        drawingPriceLines.push(candleSeries.createPriceLine({price, color: "#e4b44c", lineWidth: 1,
          lineStyle: window.LightweightCharts.LineStyle.Dashed, title: decimalDisplay(price)}));
      } else if (drawingTool === "trend") {
        if (!pendingTrendPoint) {
          pendingTrendPoint = {time, price};
          const status = find("[data-drawing-status]");
          if (status) status.textContent = "已标记起点，再点一次确定终点。";
          return;
        }
        if (pendingTrendPoint.time === time) return;
        const timeValue = value => typeof value === "number" ? value : typeof value === "string"
          ? Date.parse(value) : Date.UTC(value.year, value.month - 1, value.day);
        const points = [{time: pendingTrendPoint.time, value: pendingTrendPoint.price}, {time, value: price}]
          .sort((a, b) => timeValue(a.time) - timeValue(b.time));
        const series = chart.addSeries(window.LightweightCharts.LineSeries, {
          color: "#e4b44c", lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
          crosshairMarkerVisible: false,
        });
        series.setData(points);
        drawingSeries.push(series);
        pendingTrendPoint = null;
        const status = find("[data-drawing-status]");
        if (status) status.textContent = "趋势线已添加。";
      }
      chartRoot.dataset.drawingCount = String(drawingPriceLines.length + drawingSeries.length);
    });
    function drawTrades() {
      const target = find("[data-trades]");
      target.replaceChildren();
      for (const trade of store.trades) {
        const row = target.insertRow();
        cell(row, formatTime(trade.time));
        cell(row, decimalDisplay(trade.price), trade.sell ? "finance-down" : "finance-up");
        cell(row, decimalDisplay(trade.quantity));
      }
    }
    function mergeTrades(news) {
      const distinct = new Map([...store.trades, ...news].map(trade => [String(trade.id), trade]));
      store.trades = [...distinct.values()].sort((a, b) => {
        const left = String(a.id), right = String(b.id);
        return right.length - left.length || right.localeCompare(left);
      }).slice(0, 50);
    }
    let depthPending = false, tradesPending = false;
    function resetDepthBook() {
      bookRevision++;
      fullBook = null;
      waitingDepth = [];
      bookLoading = false;
      bookRetry = 0;
      drawDepthPlot();
    }
    function applyDepthEvent(book, event) {
      if (event.u <= book.sequence) return true;
      if (event.U > book.sequence + 1) return false;
      for (const [side, changes] of [[book.bids, event.b], [book.asks, event.a]]) {
        for (const [price, amount] of changes) {
          if (Number(amount) === 0) side.delete(price);
          else side.set(price, amount);
        }
      }
      book.sequence = event.u;
      return true;
    }
    async function syncDepthBook() {
      if (bookLoading || Date.now() < bookRetry) return;
      bookLoading = true;
      const requested = bookRevision;
      try {
        const response = await read("depth/" + encodeURIComponent(symbol) + "/");
        if (requested !== bookRevision) return;
        if (response.state !== "ok" || !response.data) return;
        const {sequence, bids, asks} = response.data;
        const book = {sequence, bids: new Map(bids), asks: new Map(asks)};
        if (waitingDepth.every(event => applyDepthEvent(book, event))) {
          fullBook = book;
          waitingDepth = [];
          drawDepthPlot();
        }
      } catch { /* Keep showing the smaller available book. */ }
      finally {
        if (requested === bookRevision) {
          bookLoading = false;
          bookRetry = Date.now() + 1000;
        }
      }
    }
    function depthEvent(event) {
      if (fullBook && applyDepthEvent(fullBook, event)) return;
      if (fullBook || waitingDepth.length >= 300) resetDepthBook();
      waitingDepth.push(event);
      syncDepthBook();
    }
    function checkAlert(text) {
      const price = Number(text);
      if (!Number.isFinite(price)) return;
      if (threshold !== null && previousPrice !== null &&
          ((previousPrice < threshold && price >= threshold) || (previousPrice > threshold && price <= threshold))) {
        alertMessage.textContent = formatTime(Date.now()) + " 已触及 " + threshold + "，最新价 " + text + "。";
      }
      previousPrice = price;
    }
    function onMarketEvent(stream, event) {
      if (!pair || !stream.startsWith(lower + "@")) return;
      if (!connected) {
        connected = true;
        showWatchStatus();
      }
      if (event.e === "24hrTicker") {
        if (!store.ticker || store.ticker.time <= event.E) {
          store.ticker = marketTicker(event);
          drawTicker();
        }
      } else if (event.e === "kline") {
        const k = event.k;
        const row = [k.t, k.o, k.h, k.l, k.c, k.v];
        if (k.i === "1d" && event.E >= dailyLiveTime) {
          dailyCandle = row;
          dailyLiveTime = event.E;
          drawTicker();
          if (spotTabs.length) {
            if (selectedTab === "data") drawSpotHistory();
            if (spotStats?.date !== utcDay()) refreshSpotStats();
          }
        }
        if (periodicSnapshot() || k.i !== nativePeriod() || !chart) return;
        if (k.t < latestTime) return;
        const advanced = k.t > latestTime;
        latestTime = k.t;
        liveCandle = row;
        store.candles.set(k.t, row);
        const [candle, volume] = asCandle(row);
        if (interval.value === "line") lineSeries.update({time: candle.time, value: candle.close});
        else candleSeries.update(candle);
        volumeSeries.update(volume);
        if (selectedIndicators.size) drawIndicators(candleRows());
        if (advanced) showHistory();
        find('[data-state="candles"]').textContent = "";
      } else if (event.lastUpdateId && (!store.depth || event.lastUpdateId >= store.depth.sequence)) {
        store.depth = {sequence: event.lastUpdateId, bids: event.bids, asks: event.asks};
        find('[data-state="depth"]').textContent = "";
        if (!depthPending) {
          depthPending = true;
          requestAnimationFrame(() => { depthPending = false; drawDepth(); });
        }
      } else if (event.e === "depthUpdate" && (depthCanvas.parentElement.open || chartMode === "depth")) {
        depthEvent(event);
      } else if (event.e === "trade") {
        checkAlert(event.p);
        mergeTrades([{id: event.t, price: event.p, quantity: event.q, time: event.T, sell: event.m}]);
        find('[data-state="trades"]').textContent = "";
        if (!tradesPending) {
          tradesPending = true;
          requestAnimationFrame(() => { tradesPending = false; drawTrades(); });
        }
      }
    }
    function candleRows() {
      if (intradaySeries) return intradaySeries.data;
      if (useSeparateDaily && separateDaily) return separateDaily.data;
      if (!onlineRows.length) return [...store.candles.values()];
      const combined = new Map(store.candles);
      for (const row of onlineRows) combined.set(row[0], row);
      return [...combined.values()].sort((a, b) => a[0] - b[0]);
    }
    function drawCandles(fit) {
      prepareChart();
      if (!chart) return;
      const rows = candleRows();
      const values = rows.map(asCandle);
      const reference = original && pair?.coverage?.kind === "reference";
      const isLine = interval.value === "line" || reference;
      latestTime = rows.at(-1)?.[0] || 0;
      chartRoot.setAttribute("aria-label", interval.value + (reference ? " 参考价，" + values.length + " 条" : " K 线和成交量，" + values.length + " 根"));
      candleSeries.applyOptions({visible: !isLine});
      lineSeries.applyOptions({visible: isLine});
      candleSeries.setData(isLine ? [] : values.map(value => value[0]));
      lineSeries.setData(isLine ? values.map(([candle]) => ({time: candle.time, value: candle.close})) : []);
      volumeSeries.setData(values.filter((_, index) => rows[index][5] != null).map(value => value[1]));
      if (selectedIndicators.size) drawIndicators(rows);
      if (fit && values.length) chart.timeScale().fitContent();
    }
    function indicatorValues(rows, period, kind) {
      const closes = rows.map(row => Number(row[4]));
      const outputs = Array.from({length: kind === "boll" || kind === "donchian" ? 3 : 1}, () => []);
      let sum = 0, squares = 0, ema;
      for (let i = 0; i < rows.length; i++) {
        const value = closes[i];
        sum += value;
        squares += value * value;
        if (i >= period) {
          sum -= closes[i - period];
          squares -= closes[i - period] ** 2;
        }
        if (i < period - 1) continue;
        const mean = sum / period;
        const time = rows[i][0] / 1000;
        let points = [mean];
        if (kind === "ema") {
          ema = ema === undefined ? mean : ema + (value - ema) * 2 / (period + 1);
          points = [ema];
        } else if (kind === "boll") {
          const spread = 2 * Math.sqrt(Math.max(0, squares / period - mean ** 2));
          points = [mean, mean + spread, mean - spread];
        } else if (kind === "donchian") {
          const window = rows.slice(i - period + 1, i + 1);
          const high = Math.max(...window.map(row => Number(row[2])));
          const low = Math.min(...window.map(row => Number(row[3])));
          points = [(high + low) / 2, high, low];
        }
        points.forEach((point, index) => outputs[index].push({time, value: point}));
      }
      return outputs;
    }
    function drawIndicators(rows) {
      if (!chart) return;
      const labels = [];
      for (const [name, period, kind, color] of indicatorOptions) {
        if (!selectedIndicators.has(name) || (kind === "donchian" && pair?.coverage?.kind === "reference")) {
          for (const series of indicatorSeries.get(name) || []) chart.removeSeries(series);
          indicatorSeries.delete(name);
          continue;
        }
        const data = indicatorValues(rows, period, kind);
        if (!indicatorSeries.has(name)) {
          indicatorSeries.set(name, data.map((_, index) => chart.addSeries(window.LightweightCharts.LineSeries, {
            color, lineWidth: index ? 1 : 2, lineStyle: index ? 2 : 0, priceLineVisible: false, lastValueVisible: false,
            crosshairMarkerVisible: false
          })));
        }
        indicatorSeries.get(name).forEach((series, index) => series.setData(data[index]));
        const label = document.createElement("span");
        label.style.setProperty("--indicator", color);
        label.textContent = name;
        labels.push(label);
      }
      chartLegend.replaceChildren(...labels);
      chartLegend.hidden = !labels.length;
    }
    function setOnlineRows(rows) {
      const fit = !onlineRows.length && !store.candles.size;
      if (!onlineRows.length && !rows.length) return;
      onlineRows = rows;
      drawCandles(fit);
      showHistory();
    }
    function resetHistory() {
      onlineRows = [];
      intradaySeries = undefined;
      if (onlineSource) onlineSource.hidden = true;
      if (dailyAudit) {
        dailyAudit.hidden = true;
        setSeparateDaily(null);
      }
      clearTimeout(quoteTimer);
      quoteRequest?.abort();
      quoteRequest = undefined;
      olderRequest?.abort();
      olderRequest = historyCursor = historySeries = earliest = liveCandle = undefined;
      clearTimeout(historyTimer);
      historyTimer = null;
      historyFailures = 0;
      historyEnded = false;
      historyError = fromCache = "";
      latestTime = 0;
      showHistory();
    }
    function showHistory() {
      if (intradaySeries) {
        const {data, chartThrough, partial} = intradaySeries;
        historyStatus.textContent = "Alpaca IEX · 单一场所，未复权 · " + originalDate(data[0][0]) +
          " 至 " + originalDate(chartThrough) + "（纽约时间，K 线起点）" +
          (partial ? " · 末根未收线" : "");
        return;
      }
      const text = [];
      const start = useSeparateDaily ? separateDaily?.data[0]?.[0] :
        store.candles.keys().next().value ?? onlineRows[0]?.[0];
      const intraday = ["s", "m", "h"].some(unit => nativePeriod().endsWith(unit));
      const date = value => original ? originalDate(value) : new Date(value).toISOString().slice(0, intraday ? 19 : 10).replace("T", " ");
      if (start != null && latestTime) text.push(date(start) + " 至 " + date(latestTime) + (original ? "" : " UTC"));
      if (useSeparateDaily) {
        historyStatus.textContent = [...text, separateDaily.source + " · 独立在线日线，未与档案拼接"].join(" · ");
        return;
      }
      if (historyEnded && earliest != null) text.push((original ? "档案最早记录 " : "币安该品种起点 ") + date(earliest));
      if (!original && interval.value === "1d" && historyEnded) {
        let previous, gaps = 0;
        for (const opened of store.candles.keys()) {
          if (previous !== undefined && opened - previous > 86400000) gaps++;
          previous = opened;
        }
        if (gaps) text.push("日线间隔 " + gaps + " 处");
      }
      if (fromCache === "local") text.push("本地历史");
      if (fromCache === "saved") text.push("历史已保存");
      if (fromCache === "unavailable") text.push("本地保存失败");
      if (fromCache === "pending_review") text.push("本地历史待复核");
      if (historyError) text.push(historyError);
      historyStatus.textContent = text.join(" · ");
    }
    function queueHistory() {
      if (intradaySeries || useSeparateDaily || !pair || !store.candles.size || olderRequest || historyTimer || historyEnded || document.hidden) return;
      const delay = historyFailures ? Math.min(60000, 3000 * 2 ** historyFailures) : 200;
      historyTimer = setTimeout(() => {
        historyTimer = null;
        if (!document.hidden) loadOlder();
      }, delay);
    }
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && (interval.value === "1d" || chart?.timeScale().getVisibleLogicalRange()?.from < 40)) queueHistory();
      if (original && !document.hidden && pair && !loading) refreshLatest();
    });
    async function loadOlder() {
      const controller = new AbortController();
      olderRequest = controller;
      historyError = "";
      showHistory();
      const url = "history/" + market + "/" + encodeURIComponent(symbol) + "/?interval=" + interval.value;
      const initialStart = store.candles.keys().next().value;
      let prepended = 0, changed = false;
      try {
        const before = historyCursor ?? store.candles.keys().next().value;
        const series = original && historySeries ? "&series=" + encodeURIComponent(historySeries) : "";
        const data = await read(url + "&before=" + before + series, controller.signal);
        if (controller.signal.aborted) return;
        if (data.state !== "ok" || (data.nextBefore != null && data.nextBefore >= before)) {
          throw new Error("无法验证历史数据，请重试");
        }
        earliest = data.earliest;
        if (data.cache) fromCache = data.cache;
        historyCursor = data.nextBefore;
        historyEnded = historyCursor == null;
        for (const row of data.data) {
          const previous = store.candles.get(row[0]);
          if (!previous && row[0] < initialStart) prepended++;
          if (!previous || previous.some((value, i) => value !== row[i])) {
            store.candles.set(row[0], row);
            changed = true;
          }
        }
        if (changed) store.candles = new Map([...store.candles].sort(([a], [b]) => a - b));
        historyFailures = 0;
      } catch (error) {
        if (!controller.signal.aborted) {
          if (original && error.message === "本地档案已切换，请刷新看盘") {
            historyEnded = true;
            historyError = error.message;
          } else {
            historyFailures++;
            historyError = "历史暂不可用，将自动重试";
          }
        }
      } finally {
        if (olderRequest === controller) {
          const range = chart?.timeScale().getVisibleLogicalRange();
          if (changed) {
            drawCandles(false);
            if (range) chart.timeScale().setVisibleLogicalRange({from: range.from + prepended, to: range.to + prepended});
          }
          olderRequest = undefined;
          showHistory();
          // Daily history fills in the background. Large intraday datasets are
          // paged only as the viewport approaches the left edge.
          if (interval.value === "1d" || historyFailures || (range && range.from + prepended < 40)) queueHistory();
        }
      }
    }
    function showPanelState(field, part) {
      const status = find('[data-state="' + field + '"]');
      status.textContent = part.state === "ok" ? "" :
        stateText[part.state] + (part.stale ? " · 上次数据 · " + formatTime(part.time) : "");
    }
    function originalDate(value) {
      if (nativePeriod() !== "1d" && pair?.timezone) {
        return new Date(value).toLocaleString("zh-CN", {timeZone: pair.timezone, hour12: false});
      }
      return new Date(value).toISOString().slice(0, 10);
    }
    function updatePeriod() {
      find("[data-period-label]").textContent = interval.selectedOptions[0].text;
      find("[data-chart-heading]").textContent = chartMode === "depth" ? "深度图" : interval.value === "line" ? "分时" :
        original && pair?.coverage?.kind === "reference" ? "参考价" : "K 线";
      if (original) chart?.applyOptions({timeScale: {timeVisible: nativePeriod() !== "1d"}});
      for (const button of periodMenu.querySelectorAll("[data-period]")) {
        button.setAttribute("aria-pressed", button.dataset.period === interval.value);
      }
    }
    function setAvailablePeriods(periods) {
      const valid = new Set(periods);
      if (liveNote && pair.intradayPeriods?.length) {
        for (const period of pair.intradayPeriods) valid.add(period);
        // Keep the daily route available even for listings without an archive.
        valid.add("1d");
        if (hasOnlineDaily) for (const period of ["1w", "1M", "3M"]) valid.add(period);
      }
      for (const option of interval.options) option.disabled = !valid.has(option.value);
      for (const button of periodMenu.querySelectorAll("[data-period]")) {
        button.disabled = !valid.has(button.dataset.period);
        button.title = button.disabled ? "暂无该周期原市场数据" : "";
      }
      updatePeriod();
    }
    function showOriginalCoverage(candles) {
      const hasData = candles.state === "ok";
      sourceLink.removeAttribute("href");
      setAvailablePeriods(pair.periods);
      const priceType = {stock: "股票历史成交价", etf: "ETF 份额历史成交价", reit: "REIT 份额历史成交价",
        leveraged_inverse_etp: "杠杆与反向 ETP 历史成交价", investment_company: "投资公司股份历史成交价",
        depositary_receipt: "存托凭证历史成交价"};
      const historyType = candles.kind === "reference" ? "历史参考价" : priceType[pair.assetType];
      const details = [pair.venue, candles.unit || pair.currency, hasData && historyType];
      if (pair.listed) details.push("上市 " + pair.listed);
      if (hasData) {
        details.push(candles.source, candles.basis, originalDate(candles.first) + " 至 " + originalDate(candles.last),
          candles.rows + (candles.kind === "reference" ? " 条参考价" : " 根原始周期记录"));
        if (candles.gaps) details.push("待核缺口 " + candles.gaps + " 个交易日");
        if (candles.missingVolume) details.push("缺成交量 " + candles.missingVolume + " 条");
        if (candles.url?.startsWith("https://")) {
          sourceLink.href = candles.url;
          fallback.hidden = false;
        }
      }
      originalCoverage.textContent = details.filter(Boolean).join(" · ");
      originalCoverage.hidden = false;
      if (candles.reusedArchive) originalCoverage.textContent += " · 复用原市场档案（未拼接）";
      watchNote(pair.catalogOnly ? "已收录证券目录，暂无核验行情，不使用同代码商品价格。" :
        candles.supplement ? "本机补充日线 · 非实时" : hasData ? "" : "暂无可用的原市场行情");
    }
    function describeSeparateToggle() {
      dailySourceToggle.hidden = !separateDaily;
      dailySourceToggle.setAttribute("aria-pressed", String(useSeparateDaily));
      dailySourceToggle.textContent = useSeparateDaily ? "返回本地档案" : "查看独立在线日线";
    }
    function setSeparateDaily(series) {
      const viewing = useSeparateDaily;
      separateDaily = series;
      if (!series) useSeparateDaily = false;
      describeSeparateToggle();
      if (viewing) {
        drawCandles(!series);
        showHistory();
      }
    }
    dailySourceToggle?.addEventListener("click", () => {
      if (!separateDaily) return;
      useSeparateDaily = !useSeparateDaily;
      describeSeparateToggle();
      drawCandles(true);
      showHistory();
    });
    function renderDailyAudit(audit) {
      dailyAudit.hidden = !audit;
      if (!audit) return;
      const summary = dailyAudit.querySelector("[data-daily-audit-summary]");
      const status = dailyAudit.querySelector("[data-daily-audit-status]");
      const dates = dailyAudit.querySelector("[data-daily-audit-dates]");
      const state = {
        verified: "重叠日开高低收核对通过", providerOnly: "无历史档案，仅用此来源的日线",
        unmatched: "重叠日不足 5 个或开高低收不符，未拼接",
        basisUnknown: "本地档案复权口径未知，未拼接",
        basisMismatch: "本地档案与在线复权口径不同，未拼接",
        archive: "当前只核对本地档案，未补在线日线",
        calendarUnknown: "此时间段的交易日历未核实，不判断缺口"
      };
      const missing = audit.missing || [];
      const pending = audit.pending || [];
      const sourceState = {unconfigured: "未配置来源密钥", restricted: "来源未授权",
        limited: "来源限流", unavailable: "来源暂不可用"};
      summary.textContent = audit.state === "calendarUnknown" ? "日线覆盖：日历待核" :
        "日线覆盖：" + (audit.lastObserved ? "最近有数据 " + audit.lastObserved : "无可核对日线") + (audit.tested ? " · 待核 " + missing.length + " 个交易日" : "");
      status.textContent = [audit.source, state[audit.state],
        audit.basisMismatch ? state.basisMismatch : "", audit.mismatch ? state.unmatched : "",
        sourceState[audit.sourceState],
        audit.windowStart && audit.windowEnd ? "核对 " + audit.windowStart + " 至 " + audit.windowEnd : "",
        audit.dueThrough ? "应发布至 " + audit.dueThrough : "",
        audit.contiguousThrough ? "连续覆盖至 " + audit.contiguousThrough : "",
        audit.backfilled ? "本次补齐 " + audit.backfilled + " 根" : ""].filter(Boolean).join(" · ");
      dates.textContent = [missing.length ? "待核日期（可能含未确认停牌）：" + missing.join("、") : "",
        pending.length ? "尚未到发布时间：" + pending.join("、") : ""].filter(Boolean).join("；");
      dates.hidden = !dates.textContent;
    }
    // A rolling IEX window is independent of local history and the header's
    // latest trade. Never splice raw IEX volume into another venue or price basis.
    function renderIntraday(result) {
      const rows = result.data;
      const valid = result.intraday && result.interval === interval.value && result.symbol === symbol &&
        result.feed === "iex" && result.source === "Alpaca" && result.adjustment === "raw" &&
        Array.isArray(rows) && rows.length && rows.at(-1)[0] === result.chartThrough &&
        (!intradaySeries || result.chartThrough >= intradaySeries.chartThrough);
      const state = result.state === "ok" && !valid ? "unavailable" : result.state;
      const disabled = ["unconfigured", "restricted", "unsupported", "access"].includes(state);
      const showing = Boolean(intradaySeries);
      if (state === "ok") {
        clearTimeout(historyTimer);
        historyTimer = null;
        olderRequest?.abort();
        olderRequest = undefined;
        intradaySeries = result;
      } else if (disabled) {
        intradaySeries = undefined;
      }
      if (state === "ok" || (showing && !intradaySeries)) drawCandles(!showing || !intradaySeries);
      originalCoverage.hidden = Boolean(intradaySeries);
      fallback.hidden = Boolean(intradaySeries) || !sourceLink.hasAttribute("href");
      const reason = {
        access: "仅支持本机直连", unconfigured: "未配置密钥", restricted: "未获授权",
        unsupported: "暂不支持该标的", limited: "请求限流", unavailable: "暂未取得有效数据"
      };
      const kept = intradaySeries ? "保留上次结果" : store.candles.size ? "仅显示本地档案" : "暂无可显示的 K 线";
      watchNote(state === "ok" ? "" : "IEX 分钟 / 小时线：" + (reason[state] || reason.unavailable) + " · " + kept);
      find('[data-state="candles"]').textContent = "";
      showHistory();
      return disabled ? 0 : state === "ok" ? 30000 : 60000;
    }
    async function refreshLatest() {
      if (quoteRequest || document.hidden || !pair || pair.catalogOnly) return;
      // The ticker is a trading date at UTC midnight, even on intraday charts.
      const archiveDate = archiveTicker?.time && new Date(archiveTicker.time).toISOString().slice(0, 10);
      if (!liveNote || (localAlpacaOnly && pair.timezone !== "America/New_York")) {
        watchNote(archiveDate ? "本地档案截至 " + archiveDate + " · 非实时" : "暂无本地日线报价");
        return;
      }
      const intraday = pair.intradayPeriods?.includes(interval.value);
      if (intraday && !intradaySeries && !store.candles.size) {
        find('[data-state="candles"]').textContent = "正在读取 Alpaca IEX K 线…";
      }
      clearTimeout(quoteTimer);
      const controller = new AbortController();
      quoteRequest = controller;
      let delay = 60000;
      const reason = {
        unconfigured: "在线日线补充未配置",
        unsupported: "该标的不支持在线日线补充", outdated: "在线数据早于本地档案",
        restricted: "日线源未授权", limited: "日线源限流", unavailable: "在线日线暂不可用"
      };
      const fallbackNote = why => {
        if (onlineRows.length) watchNote(why + " · 本次未更新，图表保留上次在线日线 " + originalDate(onlineRows.at(-1)[0]));
        else if (archiveDate && store.ticker === archiveTicker) watchNote(why + " · 本地档案截至 " + archiveDate);
        else watchNote(why + (store.ticker ?
          " · 上次数据 " + new Date(store.ticker.time).toISOString().slice(0, 10) : " · 暂无日线报价"));
      };
      try {
        const url = "market/tradfi/" + encodeURIComponent(symbol) + "/?part=latest&interval=" + interval.value;
        const latest = await read(url, controller.signal);
        if (controller.signal.aborted) return;
        if (intraday || latest.intraday) {
          delay = renderIntraday(latest);
          return;
        }
        if (latest.historyOnly) {
          // The independent trade poll does not require online chart history.
          delay = 0;
          if (latest.state === "archive") {
            watchNote(nativePeriod() === "1d" ? (pair.coverage?.supplement ? "本机补充日线 · 非实时" : "本地原市场档案 · 非实时") :
              "分时仅展示本地原市场档案");
          } else if (latest.state === "ok") {
            store.ticker = {...latest.ticker, source: latest.source, feed: latest.feed};
            drawTicker();
            historyEnded = true;
            hasOnlineDaily = true;
            setAvailablePeriods([...pair.periods, "1d", "1w", "1M", "3M"]);
            setOnlineRows(latest.data);
            find('[data-state="candles"]').textContent = "";
            const feed = latest.feed === "sip" ? "SIP 拆股调整日线" : "港交所拆股调整日线";
            watchNote([latest.source, feed, "已完成交易日 · 非实时", "数据至 " + originalDate(latest.chartThrough)].join(" · "));
          } else {
            if (onlineRows.length && ["unconfigured", "unsupported", "restricted"].includes(latest.state)) {
              setOnlineRows([]);
              hasOnlineDaily = false;
              setAvailablePeriods(pair.periods);
              store.ticker = archiveTicker || null;
              drawTicker();
              showPanelState("candles", {state: "unavailable"});
            }
            fallbackNote(latest.state === "unconfigured" ? "历史日线尚未配置授权来源" : reason[latest.state] || reason.unavailable);
          }
          return;
        }
        renderDailyAudit(latest.dailyAudit);
        setSeparateDaily(latest.separateDaily || null);
        if (latest.state !== "ok") {
          if (latest.dailyAudit) setOnlineRows([]);
          if (["unconfigured", "unsupported", "restricted"].includes(latest.state)) {
            delay = 0;
            onlineSource.hidden = true;
            setOnlineRows([]);
            store.ticker = archiveTicker || null;
            marketList?.updateQuote(symbol, store.ticker, true);
            drawTicker();
          }
          fallbackNote(reason[latest.state] || reason.unavailable);
          return;
        }
        const previous = store.ticker;
        const completedSIP = previous?.feed === "iex" && latest.feed === "sip" && latest.session === "eod";
        const older = latest.ticker && previous && (previous.time > latest.ticker.time ||
          (previous.time === latest.ticker.time && previous.quotedAt && !completedSIP &&
            (!latest.quotedAt || latest.quotedAt < previous.quotedAt)));
        const session = {recent: latest.feed === "iex" ? "近期成交" : "盘中报价",
          closed: "已休市", delayed: latest.feed === "iex" ? "上次成交（非实时）" : "延迟或时效未确认", eod: "日终数据"};
        const when = !latest.ticker ? "" : latest.quotedAt ? new Date(latest.quotedAt).toLocaleString("zh-CN", {
          timeZone: pair.timezone, hour12: false}) : originalDate(latest.ticker.time);
        if (["closed", "eod"].includes(latest.session) && latest.source !== "Alpaca") delay = 300000;
        const notes = [latest.source, latest.ticker ? session[latest.session] : "在线报价早于档案，保留档案报价",
          when ? when + "（交易所时间）" : ""].filter(Boolean);
        if (latest.feed === "iex") notes.push("IEX 单一交易场所，非全市场");
        else if (latest.feed === "sip") notes.push("SIP 全市场日线，非实时");
        else if (latest.feed === "krx-eod") notes.push("下一交易日 13:00 韩国时间后更新，非实时");
        else if (pair.timezone === "America/New_York") notes.push("部分场所行情，成交量非全市场");
        if (liveNote && latest.feed === "iex" && latest.ticker && !older) {
          // The pre-existing single-symbol route may also return a trade
          // alongside SIP bars. Do not let it erase the other daily fields.
          acceptPrint(symbol, {...latest.ticker, source: latest.source, feed: "iex",
            quotedAt: latest.quotedAt, session: latest.session});
          marketList?.redrawPrice(symbol);
          drawTicker();
          notes.length = 0;
        } else if (latest.ticker && !older) {
          store.ticker = {...latest.ticker, source: latest.source, feed: latest.feed, quotedAt: latest.quotedAt};
          marketList?.updateQuote(symbol, store.ticker);
          drawTicker();
        } else if (older) {
          const heldTime = previous.quotedAt ? new Date(previous.quotedAt).toLocaleString("zh-CN", {
            timeZone: pair.timezone, hour12: false}) : originalDate(previous.time);
          notes.splice(0, notes.length, "在线报价回退，保留 " +
            (previous.source || "本地档案") + " 上次数据 " + heldTime + "（交易所时间）");
        }
        onlineSource.hidden = latest.feed !== "krx-eod" && (!older || previous?.source !== onlineSource.dataset.source);
        if (latest.feed === "krx-eod") {
          onlineSource.dataset.source = latest.source;
          const url = symbol === "069500" ? "https://www.data.go.kr/data/15094806/openapi.do" :
            "https://www.data.go.kr/data/15094808/openapi.do";
          onlineSource.querySelector("a").href = url;
        }
        if (spotTabs.length && interval.value === "1d" && latest.chart === "extended" && latest.data?.length) {
          onlineDailyRows = latest.data;
          drawSessionData();
        }
        if (latest.chart === "extended") {
          if (!store.candles.size) {
            historyEnded = true;
            hasOnlineDaily = latest.historyFeed !== "krx-eod";
            setAvailablePeriods([...pair.periods, "1d",
              ...(latest.historyFeed === "krx-eod" ? [] : ["1w", "1M", "3M"])]);
          }
          setOnlineRows(latest.data);
          find('[data-state="candles"]').textContent = "";
          notes.push(latest.historyFeed === "krx-eod" ? "补充 KRX 原始日线" :
            latest.historyFeed === "sip" ? "补充 SIP 拆股调整日线" : "补充拆股调整日线");
          if (latest.chartThrough) notes.push("在线日线至 " + originalDate(latest.chartThrough));
        } else {
          setOnlineRows([]);
          if (latest.chart === "unmatched") notes.push("在线日线和本地档案未拼接");
          else if (nativePeriod() !== "1d") notes.push("分时图仅展示本地档案");
          else if (latest.historyFeed === "krx-eod" && interval.value !== "1d") notes.push("本周期仅展示本地档案");
          else if (latest.historyState && latest.historyState !== "ok") notes.push("在线日线暂不可用");
        }
        watchNote(notes.join(" · "));
      } catch (error) {
        if (controller.signal.aborted) return;
        if (intraday) delay = renderIntraday({state: [401, 403, 404].includes(error.status) ? "access" : "unavailable"});
        else fallbackNote(reason.unavailable);
      } finally {
        if (quoteRequest === controller) {
          quoteRequest = undefined;
          if (delay) quoteTimer = setTimeout(refreshLatest, delay);
        }
      }
    }
    async function refreshChart(url, signal, requested, closed = false) {
      try {
        const data = await read(url + "&part=chart" + (closed ? "&closed=1" : ""), signal);
        if (requested !== revision) return;
        pair = data.pair;
        showSpotIdentity();
        watchTitle.textContent = pairLabel(pair);
        if (watchLogo.dataset.asset !== pair.symbol || !watchLogo.firstChild) {
          watchLogo.replaceChildren(assetLogo(pair));
          watchLogo.dataset.asset = pair.symbol;
        }
        const wasHidden = watchBody.hidden;
        watchBody.hidden = watchStats.hidden = favorite.hidden = false;
        fallback.hidden = true;
        if (!original && find("[data-original]")) find("[data-original]").href = "https://www.binance.com/zh-CN/trade/" +
          encodeURIComponent(pair.base + "_" + pair.quote);
        if (!closed) {
          last = data.ticker;
          if (original) archiveTicker = data.ticker.data;
          showWatchStatus();
          if (data.ticker.data && (!store.ticker || store.ticker.time < data.ticker.data.time ||
              (!store.ticker.source && store.ticker.time === data.ticker.data.time))) store.ticker = data.ticker.data;
          if (!original && (!dailyLiveTime || !currentDailyCandle())) dailyCandle = data.dailyCandle;
          drawTicker();
          if (original && spotTabs.length) refreshSessionData();
          else refreshSpotStats();
          if (!original && spotTabs.length && selectedTab === "data") drawSpotHistory();
        }
        showPanelState("candles", data.candles);
        if (original) {
          if (historySeries && historySeries !== data.candles.historySeries) {
            resetHistory();
            store.candles.clear();
            drawCandles(false);
          }
          historySeries = data.candles.historySeries;
          showOriginalCoverage(data.candles);
          refreshLatest();
        }
        historyState = data.candles.state;
        if (data.candles.cache === "local" && !fromCache) fromCache = "local";
        if (data.candles.data) {
          if (original && !data.candles.more) {
            earliest = data.candles.first;
            historyEnded = true;
          }
          const fit = !store.candles.size;
          const combined = new Map(store.candles);
          data.candles.data.forEach(row => combined.set(row[0], row));
          if (connected && liveCandle) combined.set(liveCandle[0], liveCandle);
          if (!original && interval.value === "1d" && currentDailyCandle()) {
            combined.set(dailyCandle[0], dailyCandle);
          }
          store.candles = new Map([...combined].sort(([a], [b]) => a - b));
          drawCandles(fit);
          if (fit || interval.value === "1d") queueHistory();
        }
        showHistory();
        if (wasHidden && !chart) prepareChart();
        if (wasHidden && !original) drawDepth();
        if (market === "spot") setStreams("watch", streams());
      } catch (error) {
        if (!closed && requested === revision) {
          watchNote(error.message || "暂时无法取得行情");
          if (!original) fallback.hidden = false;
        }
      }
    }
    async function refreshActivity(url, signal, requested) {
      try {
        const data = await read(url + "&part=activity", signal);
        if (requested !== revision) return;
        drawExtra(data);
        if (!connected || !store.depth?.sequence) showPanelState("depth", data.depth);
        if (!connected || !store.trades.length) showPanelState("trades", data.trades);
        if (data.depth.data && (!store.depth || store.depth.sequence <= data.depth.data.sequence)) store.depth = data.depth.data;
        if (data.trades.data) mergeTrades(data.trades.data);
        if (!watchBody.hidden) drawDepth();
        drawTrades();
      } catch {
        if (requested !== revision) return;
        if (!store.depth) showPanelState("depth", {state: "unavailable"});
        if (!store.trades.length) showPanelState("trades", {state: "unavailable"});
      }
    }
    async function refresh() {
      if (!symbol || loading) return;
      loading = true;
      const requested = revision;
      request = new AbortController();
      const url = "market/" + market + "/" + encodeURIComponent(symbol) + "/?interval=" + interval.value;
      const signal = request.signal;
      try {
        if (original) await refreshChart(url, signal, requested);
        else {
          const local = nativePeriod() === "1d" && !store.candles.size ? refreshChart(url, signal, requested, true) : Promise.resolve();
          await Promise.all([local.then(() => refreshChart(url, signal, requested)), refreshActivity(url, signal, requested)]);
        }
      } finally {
        loading = false;
        if (requested !== revision) refresh();
      }
    }
    favorite.addEventListener("click", () => {
      toggleFavorite(symbol);
      if (marketList) marketList.refreshFavorites();
      else syncFavorite();
    });
    interval.addEventListener("change", () => {
      revision++;
      request?.abort();
      historyState = undefined;
      store.candles.clear();
      resetHistory();
      updatePeriod();
      drawCandles(false);
      if (pair && market === "spot") setStreams("watch", streams());
      refresh();
    });
    for (const button of periodMenu.querySelectorAll("[data-period]")) {
      button.addEventListener("click", () => {
        periodMenu.open = false;
        periodMenu.querySelector("summary").focus();
        if (interval.value === button.dataset.period) return;
        interval.value = button.dataset.period;
        interval.dispatchEvent(new Event("change"));
      });
    }
    for (const [name] of indicatorOptions) {
      const label = document.createElement("label");
      label.className = "finance-check";
      const input = document.createElement("input");
      input.type = "checkbox";
      const text = document.createElement("span");
      text.textContent = name;
      label.append(input, checkIcon.content.cloneNode(true), text);
      indicatorMenu.append(label);
      input.addEventListener("change", () => {
        if (input.checked) selectedIndicators.add(name);
        else selectedIndicators.delete(name);
        drawIndicators(candleRows());
      });
    }
    const menus = [...root.querySelectorAll(".finance-menu")];
    for (const menu of menus) {
      menu.addEventListener("toggle", () => {
        if (menu.open) menus.filter(other => other !== menu).forEach(other => { other.open = false; });
      });
      menu.addEventListener("keydown", event => {
        if (event.key !== "Escape" || !menu.open) return;
        menu.open = false;
        menu.querySelector("summary").focus();
      });
    }
    document.addEventListener("click", event => {
      for (const menu of menus) if (!menu.contains(event.target)) menu.open = false;
    });
    depthCanvas?.parentElement.addEventListener("toggle", () => {
      resetDepthBook();
      if (pair && market === "spot") setStreams("watch", streams());
    });
    find("[data-alert-form]")?.addEventListener("submit", event => {
      event.preventDefault();
      const target = Number(find("[data-threshold]").value);
      if (!Number.isFinite(target) || target <= 0) {
        alertMessage.textContent = "请输入大于 0 的目标价格。";
        return;
      }
      threshold = target;
      previousPrice = null;
      alertMessage.textContent = "正在监测 " + threshold + "。";
    });
    find("[data-clear-alert]")?.addEventListener("click", () => {
      threshold = previousPrice = null;
      find("[data-threshold]").value = "";
      alertMessage.textContent = "价格提醒已清除。";
    });
    for (const button of root.querySelectorAll("[data-panel-target]")) {
      button.addEventListener("click", () => {
        find("[data-visible-panel]").dataset.visiblePanel = button.dataset.panelTarget;
        for (const item of root.querySelectorAll("[data-panel-target]")) item.setAttribute("aria-pressed", item === button);
        if (button.dataset.panelTarget === "depth") drawDepth();
      });
    }
    return {refresh, onEvent: onMarketEvent, onState, setSymbol, syncFavorite, showMarketStatus,
      redrawPrice() { if (pair) drawTicker(); },
      missingSnapshot: () => Boolean(symbol && (!historyState || historyState === "unavailable" || (!original && !currentDailyCandle()))), periodicSnapshot};
  }

  let selectedSymbol = "";
  const subscriptionGroups = new Map();
  const marketList = root.hasAttribute("data-instrument-page") ? null : overview();
  const watch = detail();
  const subscribe = original ? null : live((stream, data) => {
    marketList?.onEvent(stream, data);
    watch.onEvent(stream, data);
  }, value => {
    marketList?.onState(value);
    watch.onState(value);
  }, () => Promise.all([marketList?.refresh(), watch.refresh()]),
  () => marketList?.missingSnapshot() || watch.missingSnapshot(), () => !!marketList || watch.periodicSnapshot());

  function setStreams(group, streams) {
    if (!subscribe) return;
    subscriptionGroups.set(group, streams);
    subscribe([...subscriptionGroups.values()].flat());
  }
  function chooseSymbol(symbol, display) {
    if (symbol !== selectedSymbol) {
      selectedSymbol = symbol;
      document.title = (symbol ? (original && display ? display : symbol) + " · " : "") + "币安 · 金融 · PersonalOS";
      marketList?.syncSelection();
      if (liveNote) {
        printStatus = "";
        liveNote.hidden = true;
        queuePrints(0);
      }
      watch.setSymbol(symbol, original ? display : symbol);
    }
  }
  chooseSymbol(root.dataset.symbol, root.dataset.displaySymbol);
  marketList?.refresh();
})();
