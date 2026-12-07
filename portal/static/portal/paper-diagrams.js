(() => {
  "use strict";

  const frameUrl = document.currentScript.dataset.paperDiagramUrl;
  const blocks = document.querySelectorAll(".paper-reading [data-paper-mermaid]");
  if (!blocks.length || !frameUrl) return;

  const diagrams = new Map();
  const renderMode = () => document.documentElement.dataset.theme === "dark" ? "dark" : "light";

  function send(diagram) {
    diagram.frame.contentWindow.postMessage({
      type: "personalos-diagram-render", source: diagram.source, mode: renderMode(),
    }, "*");
  }

  function fallback(diagram) {
    clearTimeout(diagram.timer);
    diagrams.delete(diagram.frame.contentWindow);
    diagram.figure.remove();
    diagram.block.hidden = false;
  }

  function mount(block) {
    const figure = document.createElement("figure");
    figure.className = "paper-diagram";
    const frame = document.createElement("iframe");
    frame.setAttribute("sandbox", "allow-scripts");
    frame.title = "论文图示";
    frame.src = frameUrl;
    const diagram = {block, figure, frame, source: block.textContent, ready: false};
    frame.addEventListener("load", () => send(diagram), {once: true});
    figure.append(frame);
    block.before(figure);
    diagrams.set(frame.contentWindow, diagram);
    diagram.timer = setTimeout(() => fallback(diagram), 15000);
  }

  window.addEventListener("message", event => {
    const diagram = diagrams.get(event.source);
    if (!diagram || event.origin !== "null") return;
    if (event.data?.type === "personalos-diagram-error") {
      fallback(diagram);
    } else if (event.data?.type === "personalos-diagram-size" &&
               Number.isFinite(event.data.height) && event.data.height > 0) {
      diagram.frame.style.height = `${Math.min(16000, Math.ceil(event.data.height))}px`;
      diagram.figure.dataset.ready = "true";
      diagram.block.hidden = true;
      diagram.ready = true;
      clearTimeout(diagram.timer);
    }
  });

  new MutationObserver(() => {
    for (const diagram of diagrams.values()) {
      if (diagram.ready) send(diagram);
    }
  }).observe(document.documentElement, {attributes: true, attributeFilter: ["data-theme"]});

  if (!("IntersectionObserver" in window)) {
    blocks.forEach(mount);
    return;
  }
  const visible = new IntersectionObserver(entries => {
    for (const entry of entries) {
      if (entry.isIntersecting) {
        visible.unobserve(entry.target);
        mount(entry.target);
      }
    }
  }, {rootMargin: "260px 0px"});
  blocks.forEach(block => visible.observe(block));
})();
