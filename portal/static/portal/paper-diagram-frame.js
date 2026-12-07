(() => {
  "use strict";

  const output = document.getElementById("diagram");
  const config = /^\s*---\s*\n[\s\S]*?\n---\s*\n|%%\{[\s\S]*?\}%%/g;
  let generation = 0;
  let rendered = false;

  function notifySize() {
    if (!rendered) return;
    window.parent.postMessage({
      type: "personalos-diagram-size", height: output.getBoundingClientRect().height,
    }, "*");
  }

  window.addEventListener("message", async event => {
    const payload = event.data;
    if (event.source !== window.parent || payload?.type !== "personalos-diagram-render" ||
        typeof payload.source !== "string" || payload.source.length > 50000) return;

    const run = ++generation;
    try {
      window.mermaid.initialize({
        startOnLoad: false, securityLevel: "strict", htmlLabels: false, suppressErrorRendering: true,
        fontFamily: "system-ui, sans-serif", theme: payload.mode === "dark" ? "dark" : "neutral",
      });
      const {svg} = await window.mermaid.render(`paper-diagram-${run}`, payload.source.replace(config, "").trim());
      if (run !== generation) return;
      output.innerHTML = svg;
      output.firstElementChild?.setAttribute("aria-label", "论文图示");
      rendered = true;
      notifySize();
    } catch {
      if (run === generation) window.parent.postMessage({type: "personalos-diagram-error"}, "*");
    }
  });
  new ResizeObserver(notifySize).observe(output);
})();
