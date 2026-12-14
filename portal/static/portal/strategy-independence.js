(() => {
  const yuanPerWan = 10000;
  const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
  const rateNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3 });
  const balanceNumber = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const presets = {
    basic: { spending: 10000, income: 0, children: 0, childCost: 0, health: 0, major: 0, realRate: 2.5 },
    average: { spending: 2990, income: 0, children: 0, childCost: 0, health: 0, major: 0, realRate: 2.5 },
    childcare: { spending: 10000, income: 0, children: 2, childCost: 80, health: 0, major: 0, realRate: 2.5 },
    family: { spending: 15000, income: 0, children: 2, childCost: 150, health: 150, major: 700, realRate: 2.5 },
  };

  function money(yuan) {
    if (yuan >= yuanPerWan) return `${number.format(yuan / yuanPerWan)} 万元`;
    return `${number.format(yuan)} 元`;
  }

  function capitalFor(monthlyGap, rate) {
    return monthlyGap * 1200 / rate;
  }

  function bar(className = '') {
    const track = document.createElement('span');
    track.className = `fi-bar ${className}`.trim();
    track.setAttribute('aria-hidden', 'true');
    track.append(document.createElement('span'));
    return track;
  }

  function setBar(track, amount, max) {
    track.firstElementChild.style.setProperty('--fi-width', `${max > 0 ? amount / max * 100 : 0}%`);
  }

  function bindCalculator(panel) {
    const part = (name) => panel.querySelector(`[data-fi-${name}]`);
    const form = part('form');
    const fields = form.elements;
    const inputs = Object.keys(presets.basic).map((name) => fields[name]);
    const budgetInputs = inputs.filter((input) => input !== fields.realRate);
    const presetButtons = [...form.querySelectorAll('[data-fi-preset]')];
    const practiceButtons = [...panel.querySelectorAll('[data-fi-practice]')];

    function update() {
      const validBudget = budgetInputs.every((input) => input.validity.valid);
      const validRate = fields.realRate.validity.valid;
      const rate = Math.round(fields.realRate.valueAsNumber * 1000) / 1000;
      const income = fields.income.valueAsNumber;
      const gap = Math.max(0, fields.spending.valueAsNumber - income);
      const children = fields.children.valueAsNumber * Math.round(fields.childCost.valueAsNumber * yuanPerWan);
      const health = Math.round(fields.health.valueAsNumber * yuanPerWan);
      const major = Math.round(fields.major.valueAsNumber * yuanPerWan);
      const reserve = children + health + major;

      part('gap').textContent = validBudget ? money(gap) : '—';
      for (const [key, value] of Object.entries({ children, health, major })) {
        const amount = part(key);
        amount.textContent = validBudget ? money(value) : '—';
        amount.parentElement.hidden = !validBudget || value === 0;
      }
      let total = '—';
      let living = '—';
      let note = fields.spending.validity.valid && fields.income.validity.valid
        ? '请展开「加上大笔开支或调整回报」，检查金额和回报率。'
        : '请检查每月生活费和固定收入里是否有没填完或超出范围的数字。';
      if (validBudget && validRate) {
        if (gap > 0 && rate <= 0) {
          total = '靠收益无法覆盖';
          living = '—';
          note = `实际回报率为 ${rateNumber.format(rate)}%，购买力没有增加。要补上生活费的差额，就得动用本金或找其他收入。另需留 ${money(reserve)} 给大笔开支。`;
        } else {
          const principal = gap === 0 ? 0 : capitalFor(gap, rate);
          total = money(principal + reserve);
          living = money(principal);
          note = gap === 0
            ? '固定收入已经够付生活费，这个金额只算另留的大笔开支。'
            : `一年要补 ${money(gap * 12)}，按每年购买力增加 ${rateNumber.format(rate)}% 估算。`;
        }
      }
      part('total').textContent = total;
      part('living').textContent = living;
      part('total-note').textContent = note;
      const status = validBudget && validRate && (gap === 0 || rate > 0) ? `预计要攒 ${total}。${note}` : note;
      if (part('announce').textContent !== status) part('announce').textContent = status;

      for (const button of presetButtons) {
        const values = presets[button.dataset.fiPreset];
        const matches = inputs.every((input) => input.validity.valid && input.valueAsNumber === values[input.name]);
        button.setAttribute('aria-pressed', String(matches));
      }
    }

    function fillBudget(values) {
      for (const input of inputs) input.value = values[input.name];
      update();
    }

    for (const button of presetButtons) {
      button.addEventListener('click', () => {
        fillBudget(presets[button.dataset.fiPreset]);
      });
    }
    for (const button of practiceButtons) {
      button.hidden = false;
      button.previousElementSibling.hidden = true;
      button.addEventListener('click', () => {
        const [spending, childCost, children, health, major] = button.dataset.fiPractice.split(',').map(Number);
        fillBudget({ spending, income: 0, children, childCost, health, major, realRate: 2.5 });
        panel.querySelector('[data-fi-family-result]').focus();
      });
    }
    part('practice-guide').hidden = false;
    for (const input of inputs) input.addEventListener('input', update);
    form.addEventListener('submit', (event) => event.preventDefault());
    form.hidden = false;
    update();
    return fields.realRate;
  }

  function bindConverter(panel, familyRate) {
    const nominal = panel.querySelector('[data-fi-nominal]');
    const inflation = panel.querySelector('[data-fi-inflation]');
    const result = panel.querySelector('[data-fi-conversion]');
    const note = panel.querySelector('[data-fi-conversion-note]');
    const applied = panel.querySelector('[data-fi-rate-applied]');
    const applyRate = panel.querySelector('[data-fi-use-rate]');
    const options = [...panel.querySelectorAll('[data-fi-conversion-preset]')].map((button) => ({
      button, values: button.dataset.fiConversionPreset.split(',').map(Number),
    }));

    function update() {
      applied.textContent = '';
      const valid = nominal.validity.valid && inflation.validity.valid;
      const net = nominal.valueAsNumber;
      const prices = inflation.valueAsNumber;
      for (const { button, values } of options) {
        button.setAttribute('aria-pressed', String(valid && net === values[0] && prices === values[1]));
      }
      if (!valid) {
        result.textContent = '—';
        note.textContent = '请填写有效的收益率和物价涨幅。';
        applyRate.disabled = true;
        return null;
      }
      const real = (net - prices) * 100 / (100 + prices);
      const rate = Math.round(real * 1000) / 1000;
      const inRange = rate >= Number(familyRate.min) && rate <= Number(familyRate.max);
      const purchasingPower = 1000000 * (1 + real / 100);
      result.textContent = `约 ${rateNumber.format(rate)}%`;
      note.textContent = `扣除物价变化后，年末相当于今天的 ${money(purchasingPower)}。`;
      applyRate.disabled = !inRange;
      if (!inRange) applied.textContent = '该回报率超出家庭试算可输入的范围。';
      return inRange ? rate : null;
    }

    for (const input of [nominal, inflation]) input.addEventListener('input', update);
    for (const { button, values } of options) {
      button.addEventListener('click', () => {
        [nominal.value, inflation.value] = values;
        update();
      });
    }
    applyRate.addEventListener('click', () => {
      const rate = update();
      if (rate === null) return;
      familyRate.value = rate;
      familyRate.dispatchEvent(new Event('input'));
      applied.textContent = '已带入家庭预算。';
    });
    panel.querySelector('[data-fi-conversion-controls]').hidden = false;
    update();
  }

  function bindMultiplier(panel) {
    const monthly = panel.querySelector('[data-fi-monthly-gap]');
    const result = panel.querySelector('[data-fi-multiplier-total]');
    const note = panel.querySelector('[data-fi-multiplier-note]');
    const rates = panel.querySelector('[data-fi-sensitivity]');
    const gapButtons = [...panel.querySelectorAll('[data-fi-gap-preset]')];
    let selectedRate = 2.5;

    const scenarios = [1, 2, 2.5, 3, 4].map((rate) => {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'fi-rate-row';
      const label = document.createElement('span');
      label.textContent = `${rate}%`;
      const track = bar();
      const amount = document.createElement('span');
      amount.className = 'fi-rate-value';
      button.append(label, track, amount);
      rates.append(button);
      button.addEventListener('click', () => {
        selectedRate = rate;
        update();
      });
      return { rate, track, amount, button };
    });

    function update() {
      const valid = monthly.validity.valid;
      const gap = valid ? monthly.valueAsNumber : 0;
      const total = money(capitalFor(gap, selectedRate));
      const max = capitalFor(gap, scenarios[0].rate);
      for (const { rate, track, amount, button } of scenarios) {
        const capital = capitalFor(gap, rate);
        amount.textContent = valid ? money(capital) : '—';
        button.disabled = !valid;
        button.setAttribute('aria-pressed', String(rate === selectedRate));
        setBar(track, capital, max);
      }
      for (const button of gapButtons) {
        button.setAttribute('aria-pressed', String(valid && Number(button.dataset.fiGapPreset) === gap));
      }
      result.textContent = valid ? total : '—';
      note.textContent = valid
        ? `一年差 ${money(gap * 12)}，除以 ${selectedRate}%，相当于月差额的 ${number.format(1200 / selectedRate)} 倍。`
        : '请填写有效的每月开支差额。';
    }

    for (const button of gapButtons) {
      button.addEventListener('click', () => {
        monthly.value = button.dataset.fiGapPreset;
        update();
      });
    }
    monthly.addEventListener('input', update);
    panel.querySelector('[data-fi-multiplier-controls]').hidden = false;
    rates.hidden = false;
    update();
  }

  function bindReverse(panel) {
    const part = (name) => panel.querySelector(`[data-fi-${name}]`);
    const inputs = ['assets', 'reverse-rate', 'reverse-child', 'reverse-health', 'reverse-major', 'reverse-income'].map(part);
    const result = part('monthly');
    const note = part('reverse-note');
    const examples = { child: [600, 2.5, 70, 50, 0, 0], home: [600, 2.5, 0, 50, 120, 0] };
    const options = [...panel.querySelectorAll('[data-fi-reverse-preset]')];

    function update() {
      const valid = inputs.every((input) => input.validity.valid);
      const values = inputs.map((input) => input.valueAsNumber);
      for (const button of options) {
        const example = examples[button.dataset.fiReversePreset];
        button.setAttribute('aria-pressed', String(valid && example.every((value, index) => value === values[index])));
      }
      if (!valid) {
        result.textContent = '—';
        note.textContent = '请检查已有资产、回报率和预算金额。';
        return;
      }
      const [assets, rate, child, health, major, income] = values;
      const reserve = Math.round(child * yuanPerWan) + Math.round(health * yuanPerWan) + Math.round(major * yuanPerWan);
      const remaining = Math.round(assets * yuanPerWan) - reserve;
      if (remaining < 0) {
        result.textContent = '—';
        note.textContent = `大笔开支还差 ${money(-remaining)}。请先留足专款，再算每月可花的金额。`;
        return;
      }
      const monthly = remaining * Math.max(0, rate) / 1200;
      result.textContent = `${number.format(monthly + income)} 元`;
      note.textContent = rate > 0
        ? `先留 ${money(reserve)}，剩余 ${money(remaining)}。每月约可用 ${number.format(monthly)} 元收益，再加 ${number.format(income)} 元固定收入。`
        : `按 ${rateNumber.format(rate)}% 的实际回报估算，生活费只按固定收入计算。`;
    }

    for (const button of options) {
      button.addEventListener('click', () => {
        const values = examples[button.dataset.fiReversePreset];
        inputs.forEach((input, index) => { input.value = values[index]; });
        update();
      });
    }
    for (const input of inputs) input.addEventListener('input', update);
    part('reverse-controls').hidden = false;
    update();
  }

  function calculatePath(rates, draw) {
    let balance = 100;
    return rates.map((rate) => {
      const available = balance * (1 + rate / 100);
      const shortfall = Math.max(0, draw - available);
      balance = Math.max(0, available - draw);
      return { balance, shortfall, rate };
    });
  }

  function bindSequence(panel) {
    const part = (name) => panel.querySelector(`[data-fi-${name}]`);
    const chart = part('sequence-bars');
    const table = part('sequence-table');
    const slider = panel.querySelector('#fi-draw');
    const buttons = [...panel.querySelectorAll('[data-fi-draw]')];
    const earlyRates = [-20, -10, 8, 15, 25];
    const lateRates = [...earlyRates].reverse();
    const tracks = earlyRates.map((_, index) => {
      const row = document.createElement('div');
      row.className = 'fi-sequence-row';
      const label = document.createElement('span');
      label.textContent = `第 ${index + 1} 年`;
      const pair = document.createElement('div');
      pair.className = 'fi-sequence-pair';
      const earlyBar = bar('fi-series-early');
      const lateBar = bar();
      pair.append(earlyBar, lateBar);
      row.append(label, pair);
      chart.append(row);
      return { earlyBar, lateBar };
    });

    const describeShortfall = (path, name) => {
      const index = path.findIndex((year) => year.shortfall > 1e-8);
      return index === -1 ? '' : `${name}第 ${index + 1} 年首次未能取足。`;
    };
    const formatReturn = (rate) => `${rate < 0 ? '−' : '＋'}${Math.abs(rate)}%`;
    function update() {
      const draw = slider.valueAsNumber;
      const early = calculatePath(earlyRates, draw);
      const late = calculatePath(lateRates, draw);
      const max = Math.max(100, ...early.map(({ balance }) => balance), ...late.map(({ balance }) => balance));
      const earlyEnd = early.at(-1).balance;
      const lateEnd = late.at(-1).balance;
      const difference = lateEnd - earlyEnd;
      const comparison = difference >= 0.005
        ? `先涨的路径在第五年末多留下约 ${balanceNumber.format(difference)} 万元。`
        : '两条路径第五年末的余额相同。';
      const shortfalls = describeShortfall(early, '先跌路径') + describeShortfall(late, '先涨路径');
      slider.setAttribute('aria-valuetext', `每年 ${draw} 万元`);
      part('draw-value').textContent = `${draw} 万元`;
      part('early').textContent = `${balanceNumber.format(earlyEnd)} 万元`;
      part('late').textContent = `${balanceNumber.format(lateEnd)} 万元`;
      part('sequence-note').textContent = `${comparison}${shortfalls}`;
      for (const [index, row] of [...table.rows].entries()) {
        const a = early[index];
        const b = late[index];
        setBar(tracks[index].earlyBar, a.balance, max);
        setBar(tracks[index].lateBar, b.balance, max);
        row.cells[1].textContent = formatReturn(a.rate);
        row.cells[2].textContent = balanceNumber.format(a.balance);
        row.cells[3].textContent = formatReturn(b.rate);
        row.cells[4].textContent = balanceNumber.format(b.balance);
      }
      for (const button of buttons) button.setAttribute('aria-pressed', String(Number(button.dataset.fiDraw) === draw));
    }

    slider.addEventListener('input', update);
    for (const button of buttons) {
      button.addEventListener('click', () => {
        slider.value = button.dataset.fiDraw;
        update();
      });
    }
    part('sequence-controls').hidden = false;
    chart.hidden = false;
    update();
  }

  const article = document.querySelector('.fi-article');
  if (!article) return;
  const familyRate = bindCalculator(article.querySelector('[data-fi-calculator]'));
  bindConverter(article.querySelector('[data-fi-converter]'), familyRate);
  bindMultiplier(article.querySelector('[data-fi-multiplier]'));
  bindReverse(article.querySelector('[data-fi-reverse]'));
  bindSequence(article.querySelector('[data-fi-sequence]'));
  const chapters = Array.from(article.querySelectorAll('.fi-toc a'), (link) => ({
    link, section: document.getElementById(link.hash.slice(1)),
  }));
  let active;
  let frame;

  function updateToc() {
    frame = undefined;
    const readingLine = Math.min(window.innerHeight / 4, 160);
    const atBottom = document.documentElement.scrollHeight - window.innerHeight - window.scrollY <= 2;
    const chapter = atBottom ? chapters.at(-1) : chapters.findLast(({ section }) => section.getBoundingClientRect().top <= readingLine);
    const next = (chapter ?? chapters[0]).link;
    if (next === active) return;
    active?.removeAttribute('aria-current');
    next.setAttribute('aria-current', 'location');
    active = next;
  }

  function scheduleTocUpdate() {
    frame ??= window.requestAnimationFrame(updateToc);
  }

  window.addEventListener('scroll', scheduleTocUpdate, { passive: true });
  window.addEventListener('resize', scheduleTocUpdate);
  window.addEventListener('hashchange', scheduleTocUpdate);
  window.addEventListener('pageshow', scheduleTocUpdate);
  new ResizeObserver(scheduleTocUpdate).observe(article);
  updateToc();
})();
