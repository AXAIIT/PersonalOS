// Layout state is deliberately kept outside the ProseMirror document.
export function widgetHeights(wrappers) {
  const heights = new Map();
  for (const wrapper of wrappers) {
    const id = wrapper.dataset.previewComponentId;
    const height = wrapper.getBoundingClientRect().height;
    if (id && Number.isFinite(height) && height > 0) heights.set(id, height);
  }
  return heights;
}

export function reserveComponentHeights(editor, heights) {
  const seen = new Set();
  for (const node of editor.querySelectorAll(".strategy-component-card[data-strategy-component]")) {
    const id = node.dataset.strategyComponent;
    const height = heights.get(id);
    // An invalid duplicate pasted into an unsaved draft has no right-side widget.
    const size = height && !seen.has(id) ? height + "px" : "";
    if (node.style.getPropertyValue("--strategy-component-height") !== size) {
      if (size) node.style.setProperty("--strategy-component-height", size);
      else node.style.removeProperty("--strategy-component-height");
    }
    seen.add(id);
  }
}
