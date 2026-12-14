(() => {
  'use strict';

  for (const reading of document.querySelectorAll('[data-strategy-reading]')) {
    const contents = reading.querySelector('[data-strategy-contents]');
    const body = reading.querySelector('[data-contents-body]');
    const list = contents.querySelector('ul');
    const title = contents.querySelector('[data-contents-title]');
    const toggle = contents.querySelector('[data-contents-toggle]');
    const current = toggle.querySelector('[data-contents-current]');
    const progressBox = contents.querySelector('[data-contents-progress]');
    const progress = progressBox.querySelector('progress');
    const percentage = progressBox.querySelector('span');
    const chapters = [...list.querySelectorAll('a[href^="#"]')].map(link => ({
      link, section: document.getElementById(link.hash.slice(1)),
    })).filter(({ section }) => section && body.contains(section));
    if (!chapters.length) continue;

    let active;
    let frame = 0;
    let compact;
    let menuOpen = false;

    function setMenu(open) {
      menuOpen = open;
      list.hidden = compact && !open;
      toggle.setAttribute('aria-expanded', String(open));
    }

    function update() {
      frame = 0;
      const narrow = getComputedStyle(contents).getPropertyValue('--strategy-contents-sidebar').trim() !== '1';
      if (narrow !== compact) {
        compact = narrow;
        reading.toggleAttribute('data-contents-compact', compact);
        title.hidden = compact;
        toggle.hidden = !compact;
        setMenu(false);
      }

      const offset = compact ? contents.offsetHeight + 16 : 0;
      const scrollMargin = offset ? `${offset}px` : '';
      if (body.style.getPropertyValue('--strategy-contents-offset') !== scrollMargin) {
        body.style.setProperty('--strategy-contents-offset', scrollMargin);
      }

      const viewport = document.documentElement.clientHeight;
      const readingLine = Math.max(offset + 4, Math.min(viewport / 4, 160));
      const bounds = body.getBoundingClientRect();
      const endVisible = bounds.bottom <= viewport + 1 && bounds.top <= readingLine;
      const chapter = endVisible ? chapters.at(-1) : chapters.findLast(({ section }) =>
        section.getBoundingClientRect().top <= readingLine + 1);
      const next = (chapter ?? chapters[0]).link;
      if (next !== active) {
        active?.removeAttribute('aria-current');
        next.setAttribute('aria-current', 'location');
        current.textContent = next.textContent.trim();
        active = next;
      }

      const distance = bounds.height + readingLine - viewport;
      const traveled = Math.max(0, readingLine - bounds.top);
      const value = endVisible ? 100 : distance > 0 ? Math.min(99, Math.floor(100 * traveled / distance)) : 0;
      if (progress.value !== value) {
        progress.value = value;
        percentage.textContent = `${value}%`;
      }
    }

    function scheduleUpdate() {
      if (!frame) frame = window.requestAnimationFrame(update);
    }

    for (const { link, section } of chapters) {
      section.tabIndex = -1;
      link.addEventListener('click', (event) => {
        if (!menuOpen || event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return;
        setMenu(false);
        section.focus({ preventScroll: true });
      });
    }
    toggle.addEventListener('click', () => setMenu(!menuOpen));
    contents.addEventListener('keydown', (event) => {
      if (event.key !== 'Escape' || !menuOpen) return;
      setMenu(false);
      toggle.focus();
    });
    document.addEventListener('click', (event) => {
      if (menuOpen && !contents.contains(event.target)) setMenu(false);
    });

    progressBox.hidden = false;
    update();
    window.addEventListener('scroll', scheduleUpdate, { passive: true });
    window.addEventListener('resize', scheduleUpdate);
    window.addEventListener('hashchange', scheduleUpdate);
    window.addEventListener('pageshow', scheduleUpdate);
    const observer = new ResizeObserver(scheduleUpdate);
    observer.observe(reading);
    observer.observe(body);
    observer.observe(contents);
  }
})();
