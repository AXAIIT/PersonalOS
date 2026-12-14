(() => {
  'use strict';

  const article = document.querySelector('.strategy-article');
  if (!article) return;
  const chapters = Array.from(article.querySelectorAll('.strategy-toc a'), (link) => ({
    link, section: document.getElementById(link.hash.slice(1)),
  }));
  if (!chapters.length) return;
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
