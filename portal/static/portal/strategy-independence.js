(() => {
  const yuanPerWan = 10000;
  const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2 });
  const rateNumber = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 3 });
  const balanceNumber = new Intl.NumberFormat('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const presets = {
    basic: { spending: 10000, income: 0, children: 0, childCost: 0, health: 0, major: 0, realRate: 2.5 },
    average: { spending: 2990, income: 0, children: 0, childCost: 0, health: 0, major: 0, realRate: 2.5 },
    family: { spending: 15000, income: 0, children: 2, childCost: 150, health: 150, major: 700, realRate: 2.5 },
  };

  function money(yuan) {
    if (yuan >= yuanPerWan) return `${number.format(yuan / yuanPerWan)} 万元`;
    return `${number.format(yuan)} 元`;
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
    const reverseInputs = inputs.filter((input) => input !== fields.spending && input !== fields.realRate);
    const assetInput = part('assets');
    const presetButtons = [...form.querySelectorAll('[data-fi-preset]')];
    const applyRate = part('use-rate');
    const sensitivity = part('sensitivity');
    sensitivity.classList.add('fi-rate-options');
    sensitivity.setAttribute('role', 'group');
    sensitivity.setAttribute('aria-label', '按年实际回报率试算');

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
      sensitivity.append(button);
      button.addEventListener('click', () => {
        fields.realRate.value = rate;
        update();
      });
      return { rate, track, amount, button };
    });

    function showReverse(valid, rate, reserve, income) {
      const output = part('monthly');
      if (!valid || !assetInput.validity.valid) {
        output.textContent = '请填写有效的收入、专项预算、回报率和可用资产。';
        return;
      }
      const remaining = Math.round(assetInput.valueAsNumber * yuanPerWan) - reserve;
      if (remaining < 0) {
        output.textContent = `专项预算还差 ${money(-remaining)}。留足专款后才能反推月预算。`;
        return;
      }
      const monthly = remaining * Math.max(0, rate) / 1200 + income;
      output.textContent = rate > 0 || remaining === 0
        ? `预计每月可支出 ${number.format(monthly)} 元。`
        : `按长期税后收入每月可支出 ${number.format(income)} 元。当前回报假设下，投资本金无法提供可提领的正实际收益。`;
    }

    function update() {
      const validReverse = reverseInputs.every((input) => input.validity.valid);
      const validBudget = validReverse && fields.spending.validity.valid;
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
          const principal = gap === 0 ? 0 : gap * 1200 / rate;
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

      const maximum = gap * 1200 / scenarios[0].rate + reserve;
      for (const scenario of scenarios) {
        const amount = validBudget ? gap * 1200 / scenario.rate + reserve : 0;
        scenario.amount.textContent = validBudget ? money(amount) : '—';
        scenario.button.disabled = !validBudget;
        scenario.button.setAttribute('aria-pressed', String(validRate && rate === scenario.rate));
        setBar(scenario.track, amount, validBudget ? maximum : 0);
      }
      for (const button of presetButtons) {
        const values = presets[button.dataset.fiPreset];
        const matches = inputs.every((input) => input.validity.valid && input.valueAsNumber === values[input.name]);
        button.setAttribute('aria-pressed', String(matches));
      }
      showReverse(validReverse && validRate, rate, reserve, income);
    }

    function conversion() {
      if (!fields.nominalRate.validity.valid || !fields.inflation.validity.valid) {
        part('conversion').textContent = '请填写有效的名义回报率和通胀率。';
        applyRate.disabled = true;
        return null;
      }
      const nominal = fields.nominalRate.valueAsNumber;
      const inflation = fields.inflation.valueAsNumber;
      const real = (nominal - inflation) * 100 / (100 + inflation);
      const rate = Number(real.toFixed(3));
      const inRange = rate >= Number(fields.realRate.min) && rate <= Number(fields.realRate.max);
      const suffix = inRange ? '。' : '，超出试算可输入的区间。';
      part('conversion').textContent = `换算结果约为 ${rateNumber.format(rate)}%${suffix}`;
      applyRate.disabled = !inRange;
      return inRange ? rate : null;
    }

    for (const button of presetButtons) {
      button.addEventListener('click', () => {
        const values = presets[button.dataset.fiPreset];
        for (const input of inputs) input.value = values[input.name];
        update();
      });
    }
    for (const input of inputs) input.addEventListener('input', update);
    for (const input of [fields.nominalRate, fields.inflation]) input.addEventListener('input', conversion);
    assetInput.addEventListener('input', update);
    form.addEventListener('submit', (event) => event.preventDefault());
    applyRate.addEventListener('click', () => {
      const rate = conversion();
      if (rate === null) return;
      fields.realRate.value = rate;
      update();
    });
    part('sensitivity-fallback').hidden = true;
    part('sensitivity-guide').hidden = false;
    part('reverse').hidden = false;
    sensitivity.hidden = false;
    form.hidden = false;
    conversion();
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
  bindCalculator(article.querySelector('[data-fi-calculator]'));
  bindSequence(article.querySelector('[data-fi-sequence]'));
  const links = article.querySelectorAll('.fi-toc a');
  const updateToc = () => {
    for (const link of links) {
      if (link.hash === location.hash) link.setAttribute('aria-current', 'location');
      else link.removeAttribute('aria-current');
    }
  };
  window.addEventListener('hashchange', updateToc);
  updateToc();
})();
