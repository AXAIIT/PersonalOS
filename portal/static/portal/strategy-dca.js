(() => {
  "use strict";

  const article = document.querySelector(".dca-article");
  if (!article) return;

  const indexNames = {csi: "沪深300", sh: "上证指数", chinext: "创业板指", hsi: "恒生指数",
    nikkei: "日经225", sp: "标普500", ndx: "纳斯达克100"};
  const monthly = 1000;
  const epsilon = 1e-10;
  const integer = new Intl.NumberFormat("zh-CN", {maximumFractionDigits: 0});
  const decimal = new Intl.NumberFormat("zh-CN", {minimumFractionDigits: 2, maximumFractionDigits: 2});
  const percent = (value, digits = 1) => (100 * value).toFixed(digits) + "%";
  const signed = (value, digits = 1) => (value > epsilon ? "+" : "") + percent(Math.abs(value) < epsilon ? 0 : value, digits);
  const yuan = value => integer.format(value) + " 元";
  const find = (root, name) => root.querySelector("[data-" + name + "]");
  const element = (tag, className, label = "") => {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = label;
    return node;
  };
  const css = name => getComputedStyle(article).getPropertyValue(name).trim();
  const observeTheme = update => new MutationObserver(update)
    .observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});

  function initContents() {
    const chapters = Array.from(article.querySelectorAll(".dca-toc a"), link => ({
      link, section: document.getElementById(link.hash.slice(1)),
    }));
    let active;
    let frame;
    function update() {
      frame = undefined;
      const readingLine = Math.min(window.innerHeight / 4, 160);
      const bottom = document.documentElement.scrollHeight - window.innerHeight - window.scrollY <= 2;
      const chapter = bottom ? chapters.at(-1) : chapters.findLast(({section}) => section.getBoundingClientRect().top <= readingLine);
      const next = (chapter ?? chapters[0]).link;
      if (next === active) return;
      active?.removeAttribute("aria-current");
      next.setAttribute("aria-current", "location");
      active = next;
    }
    function scheduleUpdate() {
      frame ??= window.requestAnimationFrame(update);
    }
    window.addEventListener("scroll", scheduleUpdate, {passive: true});
    window.addEventListener("resize", scheduleUpdate);
    window.addEventListener("hashchange", scheduleUpdate);
    new ResizeObserver(scheduleUpdate).observe(article);
    update();
  }

  function setRangeValue(input, value, label) {
    input.value = value;
    input.setAttribute("aria-valuetext", label);
    const span = Number(input.max) - Number(input.min);
    const progress = span > 0 ? (Number(input.value) - Number(input.min)) / span : 0;
    input.style.setProperty("--dca-progress", progress * 100 + "%");
  }

  function fillSelect(select, options, selected) {
    select.replaceChildren(...options.map(([value, label]) => new Option(label, value)));
    select.value = selected;
  }

  function renderBars(root, items, {signedAxis = false, max = 1, onSelect, selected} = {}) {
    root.replaceChildren(...items.map(({id, name, value, label, color}) => {
      const row = element(onSelect ? "button" : "div", "dca-bar-row");
      const track = element("span", signedAxis ? "dca-bar-track is-signed" : "dca-bar-track");
      track.setAttribute("aria-hidden", "true");
      const fill = document.createElement("i");
      const width = Math.abs(value) / max * (signedAxis ? 50 : 100);
      fill.style.width = width + "%";
      fill.style.left = (signedAxis ? 50 - (value < 0 ? width : 0) : 0) + "%";
      fill.style.background = "var(" + (color || (value < 0 ? "--dca-negative" : "--dca-first")) + ")";
      track.append(fill);
      row.append(element("span", "", name), track, element("span", "dca-bar-value", label));
      if (onSelect) {
        row.type = "button";
        row.value = id;
        row.setAttribute("aria-pressed", String(id === selected));
        row.addEventListener("click", () => onSelect(id));
      }
      return row;
    }));
  }

  function renderKey(root, entries, reset) {
    root.replaceChildren(...entries.map(([label, color, dashed]) => {
      const swatch = element("i", "dca-swatch" + (dashed ? " is-dashed" : ""));
      swatch.style.setProperty("--dca-swatch", "var(" + color + ")");
      swatch.setAttribute("aria-hidden", "true");
      const key = document.createElement("span");
      key.append(swatch, label);
      return key;
    }));
    if (reset) {
      const button = element("button", "button dca-reset", "恢复全览");
      button.type = "button";
      button.addEventListener("click", reset);
      root.append(button);
    }
  }

  function makePlot(container, priceFormatter, timeFormatter, tickMarkFormatter = null) {
    const theme = () => ({
      layout: {background: {color: css("--surface")}, textColor: css("--ink")},
      grid: {vertLines: {color: css("--line")}, horzLines: {color: css("--line")}},
      rightPriceScale: {borderColor: css("--line")},
      timeScale: {borderColor: css("--line"), ...(tickMarkFormatter ? {tickMarkFormatter} : {})},
    });
    container.hidden = false;
    const chart = window.LightweightCharts.createChart(container, {
      autoSize: true, ...theme(),
      localization: {locale: "zh-CN", priceFormatter, timeFormatter},
      handleScroll: {vertTouchDrag: false, pressedMouseMove: true},
    });
    observeTheme(() => chart.applyOptions(theme()));
    return chart;
  }

  const formatMonth = time => typeof time === "string" ? time.slice(0, 7)
    : time.year + "-" + String(time.month).padStart(2, "0");
  const timeKey = time => typeof time === "string" ? time
    : formatMonth(time) + "-" + String(time.day).padStart(2, "0");
  const snapshot = (time, value) => ({time, value});

  function comparisonLines(chart) {
    const lib = window.LightweightCharts;
    const options = {lineWidth: 2, priceLineVisible: false, lastValueVisible: false};
    const first = chart.addSeries(lib.LineSeries, options);
    const second = chart.addSeries(lib.LineSeries, {...options, lineStyle: lib.LineStyle.Dashed});
    const updateColors = () => {
      first.applyOptions({color: css("--dca-first")});
      second.applyOptions({color: css("--dca-second")});
    };
    updateColors();
    observeTheme(updateColors);
    return [first, second];
  }

  function initCost(root, dataset) {
    const prices = dataset.chinext.filter(([date]) => date >= "2026-06-30" && date <= "2026-11-13");
    if (!prices.length) return;
    const rows = historyRows(prices, prices[0][0]);
    const pointsPerYuan = 100;
    const input = find(root, "cost-month");
    const date = find(root, "cost-date");
    const readout = find(root, "cost-readout");
    const tickLabel = time => formatMonth(time).slice(5) + " 月";
    const chart = window.LightweightCharts && makePlot(find(root, "cost-plot"), value => decimal.format(value) + " 元",
      timeKey, tickLabel);
    let priceLine;
    if (chart) {
      const [price, cost] = comparisonLines(chart);
      priceLine = price;
      price.setData(rows.map(row => snapshot(row.time, row.close / pointsPerYuan)));
      cost.setData(rows.map(row => snapshot(row.time, row.cost / pointsPerYuan)));
      renderKey(find(root, "cost-key"), [["模拟价格", "--dca-first"], ["平均买入成本", "--dca-second", true]]);
    }

    function update(moveCursor) {
      const row = rows[Number(input.value)];
      date.textContent = row.time;
      setRangeValue(input, Number(input.value), row.time);
      readout.textContent = row.time + " 买到约 " + decimal.format(monthly / row.close * pointsPerYuan)
        + " 份，累计约 " + decimal.format(row.units * pointsPerYuan) + " 份。平均成本 "
        + decimal.format(row.cost / pointsPerYuan) + " 元，累计投入 " + yuan(row.principal)
        + "，市值约 " + yuan(row.value) + "，账面收益 " + signed(row.gain) + "。";
      if (chart && moveCursor) chart.setCrosshairPosition(row.close / pointsPerYuan, row.time, priceLine);
    }
    find(root, "cost-controls").hidden = false;
    input.max = rows.length - 1;
    input.value = input.max;
    input.addEventListener("input", () => update(true));
    chart?.timeScale().fitContent();
    update(false);
  }

  function historyRows(prices, date) {
    const from = prices.findIndex(([time]) => time === date);
    const base = prices[from][1];
    let units = 0;
    let losses = 0;
    let worst = 0;
    return prices.slice(from).map(([time, close], i) => {
      const principal = monthly * (i + 1);
      units += monthly / close;
      const value = units * close;
      const gain = value / principal - 1;
      if (gain < -epsilon) losses++;
      worst = Math.min(worst, gain);
      return {time, close, units, cost: principal / units, principal, value, gain, lump: close / base - 1, losses, worst};
    });
  }

  function initHistory(root, dataset) {
    const select = find(root, "history-index");
    const start = find(root, "history-start");
    const mode = find(root, "history-view");
    const time = find(root, "history-time");
    const peaks = root.querySelectorAll("[data-peak]");
    const milestones = find(root, "history-milestones");
    const caseMonths = {
      "csi,2007-10": [["2008-10", "2008 年大跌"], ["2009-06", "2009 年反弹"], ["2015-05", "2015 年牛市"]],
      "nikkei,1989-12": [["1996-01", "1996 年首次回本"], ["2003-04", "2003 年账面低点"], ["2024-02", "2024 年指数收复起点"]],
      "ndx,2000-03": [["2002-09", "2002 年账面低点"], ["2014-08", "2014 年指数收复起点"]],
      "chinext,2026-06": [["2026-06", "2026 年 6 月起投"], ["2026-10", "2026 年 10 月低点"]],
      "csi,2005-01": [["2007-09", "2007 年牛市"]],
    };
    const views = {
      return: {keys: ["gain", "lump"], labels: ["定投累计收益", "一次性买入收益"], format: signed},
      cost: {keys: ["close", "cost"], labels: ["指数收盘点位", "定投平均成本"], format: decimal.format},
      value: {keys: ["value", "principal"], labels: ["账户市值", "累计投入"], format: yuan},
    };
    let rows, positions;
    const chart = makePlot(find(root, "history-plot"), value => views[mode.value].format(value), formatMonth);
    const [first, second] = comparisonLines(chart);

    function readRow(index, moveCursor = false) {
      const row = rows[index];
      setRangeValue(time, index, row.time);
      find(root, "history-date").textContent = row.time;
      find(root, "history-principal").textContent = yuan(row.principal);
      find(root, "history-value").textContent = yuan(row.value);
      find(root, "history-dca").textContent = signed(row.gain);
      find(root, "history-lump").textContent = signed(row.lump);
      find(root, "history-close").textContent = decimal.format(row.close) + " 点";
      find(root, "history-cost").textContent = decimal.format(row.cost) + " 点";
      find(root, "history-loss").textContent = row.losses + " / " + (index + 1);
      find(root, "history-worst").textContent = signed(row.worst);
      for (const button of milestones.children) {
        button.setAttribute("aria-pressed", String(button.dataset.historyMonth === row.time.slice(0, 7)));
      }
      if (moveCursor) {
        const range = chart.timeScale().getVisibleLogicalRange();
        if (range && (index < range.from || index > range.to)) chart.timeScale().fitContent();
        chart.setCrosshairPosition(row[views[mode.value].keys[0]], row.time, first);
      }
    }

    function draw(resetDate) {
      const view = views[mode.value];
      const index = resetDate ? rows.length - 1 : Number(time.value);
      time.max = rows.length - 1;
      time.disabled = rows.length < 2;
      [first, second].forEach((series, i) => series.setData(rows.map(row => snapshot(row.time, row[view.keys[i]]))));
      chart.applyOptions({localization: {priceFormatter: value => view.format(value)}});
      chart.timeScale().fitContent();
      renderKey(find(root, "history-key"), [[view.labels[0], "--dca-first"], [view.labels[1], "--dca-second", true]],
        () => chart.timeScale().fitContent());
      readRow(index, !resetDate);
    }

    function changeStart() {
      rows = historyRows(dataset[select.value], start.value);
      positions = new Map(rows.map(({time: date}, i) => [date, i]));
      const tag = select.value + "," + start.value.slice(0, 7);
      const dates = caseMonths[tag];
      milestones.replaceChildren();
      milestones.hidden = !dates;
      if (dates) {
        for (const [month, label] of [...dates, [rows.at(-1).time.slice(0, 7), "样本截止"]]) {
          const index = rows.findIndex(({time: date}) => date.startsWith(month));
          if (index < 0) continue;
          const button = element("button", "button", label);
          button.type = "button";
          button.dataset.historyMonth = month;
          button.addEventListener("click", () => readRow(index, true));
          milestones.append(button);
        }
      }
      peaks.forEach(button => button.setAttribute("aria-pressed", String(button.dataset.peak === tag)));
      draw(true);
    }
    function chooseIndex(id, month) {
      select.value = id;
      const options = dataset[id].map(([date]) => [date, date.slice(0, 7)]);
      const selected = options.find(([, label]) => label === month) || options[0];
      fillSelect(start, options, selected[0]);
      changeStart();
    }

    fillSelect(select, Object.entries(indexNames), "csi");
    chooseIndex("csi", "2007-10");
    select.addEventListener("change", () => chooseIndex(select.value));
    start.addEventListener("change", changeStart);
    mode.addEventListener("change", () => draw(false));
    time.addEventListener("input", () => readRow(Number(time.value), true));
    peaks.forEach(button => button.addEventListener("click", () => chooseIndex(...button.dataset.peak.split(","))));
    chart.subscribeCrosshairMove(({time: date, sourceEvent}) => {
      if (!date || !sourceEvent) return;
      const index = positions.get(timeKey(date));
      if (index !== undefined) readRow(index);
    });
    find(root, "history-controls").hidden = false;
    find(root, "history-metrics").hidden = false;
    find(root, "history-status").textContent = "每月投入 1,000 元。选择关键月份，或滑动、指向曲线查看该月数值。";
  }

  function rollingRows(prices, months) {
    const reciprocal = prices.reduce((prefix, [, close]) => {
      prefix.push(prefix.at(-1) + 1 / close);
      return prefix;
    }, [0]);
    return prices.slice(months).map(([end, close], i) => {
      const [time, startingPrice] = prices[i];
      const dca = close * (reciprocal[i + months] - reciprocal[i]) / months - 1;
      const lump = close / startingPrice - 1;
      return {time, end, dca, lump, value: dca - lump};
    });
  }

  function initRolling(root, dataset) {
    const years = find(root, "rolling-years");
    const metric = find(root, "rolling-metric");
    const start = find(root, "rolling-start");
    const bars = find(root, "rolling-bars");
    const readout = find(root, "rolling-readout");
    const plot = find(root, "rolling-plot");
    const metrics = {
      loss: {key: "dca", format: value => percent(value, 0), title: "逐个起点的定投期末收益",
        labels: ["定投盈利或持平", "定投亏损"]},
      wins: {key: "value", format: value => (value * 100).toFixed(0) + " 个百分点", title: "逐个起点的定投与一次性买入收益差",
        labels: ["定投领先或持平", "一次性买入领先"]},
    };
    const chart = makePlot(plot, value => metrics[metric.value].format(value), formatMonth);
    const series = chart.addSeries(window.LightweightCharts.HistogramSeries, {
      base: 0, priceLineVisible: false, lastValueVisible: false,
    });
    let selected = "csi";
    let indexRows = {};
    let position;

    function readWindow(row) {
      const comparison = (row.value >= 0 ? "定投领先 " : "定投落后 ") + (Math.abs(row.value) * 100).toFixed(1) + " 个百分点";
      readout.textContent = indexNames[selected] + " · " + formatMonth(row.time) + " 至 " + formatMonth(row.end)
        + " · 定投 " + signed(row.dca) + " · 一次性买入 " + signed(row.lump)
        + " · " + (Math.abs(row.value) <= epsilon ? "两种买法持平" : comparison) + "。";
    }

    function readSelectedWindow() {
      chart.clearCrosshairPosition();
      readWindow(position.get(start.value));
    }

    function renderDetail() {
      const rows = indexRows[selected];
      const view = metrics[metric.value];
      const month = start.value ? formatMonth(start.value) : "2007-10";
      const current = rows.find(row => formatMonth(row.time) === month) ?? rows[0];
      position = new Map(rows.map(row => [row.time, row]));
      fillSelect(start, rows.map(({time}) => [time, formatMonth(time)]), current.time);
      plot.setAttribute("aria-label", view.title);
      chart.applyOptions({localization: {priceFormatter: view.format}});
      series.setData(rows.map(row => ({time: row.time, value: row[view.key],
        color: css(row[view.key] >= 0 ? "--dca-first" : "--dca-negative")})));
      chart.timeScale().fitContent();
      renderKey(find(root, "rolling-key"), [[view.labels[0], "--dca-first"], [view.labels[1], "--dca-negative"]],
        () => chart.timeScale().fitContent());
      readSelectedWindow();
    }

    function renderSummary() {
      const months = Number(years.value) * 12;
      indexRows = Object.fromEntries(Object.keys(indexNames).map(id => [id, rollingRows(dataset[id], months)]));
      const selectIndex = id => {
        selected = id;
        for (const button of bars.querySelectorAll("button")) {
          button.setAttribute("aria-pressed", String(button.value === selected));
        }
        renderDetail();
      };
      if (metric.value === "wins") {
        const table = element("table", "dca-exit-table dca-outcome-table");
        table.createCaption().textContent = "各指数的胜负比例与次数";
        const headings = table.createTHead().insertRow();
        for (const name of ["指数", "定投胜出", "一次性买入胜出", "持平"]) {
          const cell = element("th", "", name);
          cell.scope = "col";
          headings.append(cell);
        }
        const body = table.createTBody();
        for (const [id, name] of Object.entries(indexNames)) {
          const rows = indexRows[id];
          const win = rows.filter(row => row.value > epsilon).length;
          const lose = rows.filter(row => row.value < -epsilon).length;
          const row = body.insertRow();
          const heading = element("th", "");
          heading.scope = "row";
          const button = element("button", "button", name);
          button.type = "button";
          button.value = id;
          button.setAttribute("aria-pressed", String(id === selected));
          button.addEventListener("click", () => selectIndex(id));
          heading.append(button);
          row.append(heading);
          for (const count of [win, lose, rows.length - win - lose]) {
            const cell = row.insertCell();
            cell.append(percent(count / rows.length), element("small", "", count + "/" + rows.length));
          }
        }
        bars.replaceChildren(table);
        renderDetail();
        return;
      }
      const summary = Object.entries(indexNames).map(([id, name]) => {
        const rows = indexRows[id];
        const count = rows.filter(row => row.dca < -epsilon).length;
        const value = rows.length ? count / rows.length : 0;
        return {id, name, value, label: percent(value) + " · " + count + "/" + rows.length};
      });
      renderBars(bars, summary, {selected, onSelect: selectIndex});
      renderDetail();
    }
    chart.subscribeCrosshairMove(({time, sourceEvent}) => {
      if (!time || !sourceEvent || !position) return;
      const row = position.get(timeKey(time));
      if (row) readWindow(row);
    });
    plot.addEventListener("pointerleave", readSelectedWindow);
    observeTheme(renderDetail);
    years.addEventListener("change", renderSummary);
    metric.addEventListener("change", renderSummary);
    start.addEventListener("change", readSelectedWindow);
    renderSummary();
    find(root, "rolling-controls").hidden = false;
    find(root, "rolling-window").hidden = false;
  }

  function initDilution(root) {
    const slider = find(root, "dilution-time");
    const presets = root.querySelectorAll("[data-dilution-preset]");
    const date = month => ({year: 2000 + Math.floor((month - 1) / 12), month: (month - 1) % 12 + 1, day: 1});
    const monthAt = time => (time.year - 2000) * 12 + time.month;
    const timeLabel = time => "第 " + monthAt(time) + " 次";
    const chart = makePlot(find(root, "dilution-plot"), value => percent(value, value < .1 ? 1 : 0), timeLabel, timeLabel);
    const series = chart.addSeries(window.LightweightCharts.LineSeries, {lineWidth: 2,
      lastValueVisible: false, priceLineVisible: false});
    const updateColor = () => series.applyOptions({color: css("--dca-first")});
    updateColor();
    observeTheme(updateColor);
    series.setData(Array.from({length: 240}, (_, i) => snapshot(date(i + 1), 1 / (i + 1))));
    chart.timeScale().fitContent();

    function update(month, moveCursor = false) {
      const label = "第 " + month + " 次";
      setRangeValue(slider, month, label);
      presets.forEach(button => button.setAttribute("aria-pressed", String(Number(button.dataset.dilutionPreset) === month)));
      find(root, "dilution-month").textContent = label;
      find(root, "dilution-readout").textContent = "第 " + month + " 次定投，最新一笔占累计本金的 " + percent(1 / month, 2) + "。";
      if (moveCursor) chart.setCrosshairPosition(1 / month, date(month), series);
    }
    slider.addEventListener("input", () => update(Number(slider.value), true));
    presets.forEach(button => button.addEventListener("click", () => {
      chart.timeScale().fitContent();
      update(Number(button.dataset.dilutionPreset), true);
    }));
    chart.subscribeCrosshairMove(({time, sourceEvent}) => {
      if (time && sourceEvent) update(monthAt(time));
    });
    update(Number(slider.value));
    find(root, "dilution-controls").hidden = false;
  }

  function initExits(root) {
    const results = {
      csi: [[21, 1.9], [-25, -3.1], [41, 3.4]],
      chinext: [[13, 2.2], [-40, -9.6], [43, 6.1]],
      sp: [[340, 9.9], [258, 8.6], [62, 3.5]],
    };
    const names = ["一直投", "割肉后回来", "到目标止盈"];
    const index = find(root, "exit-index");
    const metric = find(root, "exit-metric");
    function update() {
      const field = Number(metric.value);
      const items = results[index.value].map((row, i) => ({
        name: names[i], value: row[field], label: signed(row[field] / 100, field),
      }));
      renderBars(find(root, "exit-bars"), items, {max: Math.max(...items.map(row => Math.abs(row.value))), signedAxis: true});
    }
    index.addEventListener("change", update);
    metric.addEventListener("change", update);
    update();
    find(root, "exit-controls").hidden = false;
  }

  initContents();
  initExits(find(article, "dca-exits"));
  const history = find(article, "dca-history");
  const rolling = find(article, "dca-rolling");
  if (window.LightweightCharts) initDilution(find(article, "dca-dilution"));
  fetch(history.dataset.source).then(response => {
    if (!response.ok) throw new Error("无法读取月度数据");
    return response.json();
  }).then(dataset => {
    initCost(find(article, "dca-cost"), dataset);
    initHistory(history, dataset);
    initRolling(rolling, dataset);
  }).catch(() => {
    find(history, "history-status").textContent = "暂时无法加载历史回放，可从文末下载月度数据。";
    find(rolling, "rolling-readout").textContent = "暂时无法加载滚动图表，正文保留了主要结果。";
  });
})();
