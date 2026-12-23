(() => {
  const account = document.querySelector('[data-binance-account]');
  if (!account) return;

  const visibility = account.querySelector('[data-account-visibility]');
  if (visibility) {
    const amounts = [...account.querySelectorAll('[data-account-amount]')];
    const values = amounts.map(amount => amount.textContent);
    function renderVisibility(hidden) {
      visibility.setAttribute('aria-pressed', String(hidden));
      visibility.textContent = hidden ? '显示金额' : '隐藏金额';
      amounts.forEach((amount, index) => {
        amount.textContent = hidden ? '••••' : values[index];
      });
    }
    try {
      renderVisibility(sessionStorage.getItem('personalos-binance-hidden') === 'true');
    } catch {
      renderVisibility(false);
    }
    visibility.addEventListener('click', () => {
      const hidden = visibility.getAttribute('aria-pressed') !== 'true';
      renderVisibility(hidden);
      try {
        sessionStorage.setItem('personalos-binance-hidden', String(hidden));
      } catch {
        // The current page still supports hiding balances when storage is unavailable.
      }
    });
  }

  const filters = account.querySelector('[data-account-filters]');
  const tabs = account.querySelectorAll('[data-account-tab]');
  const panes = account.querySelectorAll('[data-account-pane]');
  tabs.forEach(tab => tab.addEventListener('click', () => {
    const selected = tab.dataset.accountTab;
    tabs.forEach(item => item.setAttribute('aria-pressed', String(item === tab)));
    panes.forEach(pane => { pane.hidden = pane.dataset.accountPane !== selected; });
    filters.hidden = selected !== 'assets';
  }));

  const search = account.querySelector('[data-account-search]');
  const sort = account.querySelector('[data-account-sort]');
  const body = account.querySelector('[data-account-rows]');
  if (!body) return;
  const rows = [...body.querySelectorAll('[data-account-row]')];
  const noResults = body.querySelector('[data-account-no-results]');
  search.addEventListener('input', () => {
    const query = search.value.trim().toLowerCase();
    rows.forEach(row => { row.hidden = !row.dataset.asset.toLowerCase().includes(query); });
    noResults.hidden = rows.length === 0 || rows.some(row => !row.hidden);
  });
  sort.addEventListener('change', () => {
    const number = (row, key) => row.dataset[key] === '' ? -Infinity : Number(row.dataset[key]);
    const ordered = [...rows].sort((a, b) => {
      if (sort.value === 'name') return a.dataset.asset.localeCompare(b.dataset.asset);
      const key = sort.value === 'total' ? 'total' : 'valuation';
      return number(b, key) - number(a, key);
    });
    ordered.forEach(row => { body.insertBefore(row, noResults); });
  });
})();
