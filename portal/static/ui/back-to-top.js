(() => {
  "use strict";

  const button = document.querySelector("[data-back-to-top]");
  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
  function updateVisibility() {
    button.hidden = window.scrollY < Math.min(480, window.innerHeight * 0.75);
  }

  button.addEventListener("click", () => {
    document.querySelector("[data-back-to-top-target]").focus({preventScroll: true});
    window.scrollTo({top: 0, behavior: reduceMotion.matches ? "auto" : "smooth"});
  });
  window.addEventListener("scroll", updateVisibility, {passive: true});
  window.addEventListener("resize", updateVisibility);
  window.addEventListener("pageshow", updateVisibility);
  updateVisibility();
})();
