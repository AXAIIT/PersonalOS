export function followPreview(view, scrollArea) {
  let active = false;
  let frame = 0;
  let preferCaret = false;
  let current;
  const toolbar = view.dom.closest("[data-rich-edit]").querySelector(".rich-toolbar");
  const copy = scrollArea.querySelector("[data-rich-preview-copy]");
  const interactive = scrollArea.querySelector("[data-strategy-preview-url]");

  function mark(target) {
    if (current === target) return;
    current?.removeAttribute("data-preview-current");
    current = target;
    current?.setAttribute("data-preview-current", "");
  }

  function reset() {
    mark();
    scrollArea.style.paddingBlockStart = scrollArea.style.paddingBlockEnd = "";
  }

  function sourceBlock(useCaret) {
    const { doc, selection } = view.state;
    // A NodeSelection ends *after* the component, at the following block.
    let index = selection.node ? selection.$from.index(0) : selection.$head.index(0);
    // Mouse selection can reach the DOM before ProseMirror reads it.
    const dom = document.getSelection();
    if (!selection.node && dom?.focusNode && view.dom.contains(dom.focusNode)) {
      const pos = view.posAtDOM(dom.focusNode, dom.focusOffset);
      if (pos >= 0 && pos <= doc.content.size) index = doc.resolve(pos).index(0);
    }
    index = Math.min(index, doc.childCount - 1);
    const line = Math.max(toolbar.getBoundingClientRect().bottom, 0) + 12;
    let first, selected;
    doc.forEach((_node, offset, i) => {
      if (first && (!useCaret || i !== index)) return;
      const box = view.nodeDOM(offset)?.getBoundingClientRect?.();
      if (!box || box.bottom <= line || box.top >= innerHeight) return;
      first ??= { index: i, box };
      if (i === index) selected = { index: i, box };
    });
    return useCaret && selected ? selected : first;
  }

  function align(useCaret) {
    if (getComputedStyle(scrollArea).position !== "sticky") return reset();
    const source = sourceBlock(useCaret);
    const iframe = interactive?.querySelector("iframe");
    const root = iframe ? iframe.contentDocument : copy;
    const target = source && root?.querySelector(`[data-preview-block-index="${source.index}"]`);
    mark(target);
    if (!target) return;
    // Work in viewport coordinates. The preview's sticky top and the editor's
    // toolbar differ, and each iframe block reports its position inside the frame.
    const pane = scrollArea.getBoundingClientRect();
    const content = (iframe || copy).getBoundingClientRect();
    const box = target.getBoundingClientRect();
    const top = box.top + (iframe ? content.top + iframe.clientTop : 0);
    const visible = Math.min(20, box.height);
    const desired = Math.min(pane.bottom - visible, Math.max(source.box.top, pane.top + visible - box.height));
    const offset = top - content.top - (desired - pane.top);
    // At either end the browser clamps scrollTop. Provide just enough room
    // outside the preview, never inside the article or its serialized content.
    scrollArea.style.paddingBlockStart = offset < 0 ? `${-offset}px` : "";
    const end = offset + pane.height - content.height;
    scrollArea.style.paddingBlockEnd = end > 0 ? `${end}px` : "";
    scrollArea.scrollTop = Math.max(0, offset);
  }

  function follow(useCaret) {
    if (!active) return;
    preferCaret ||= useCaret;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const useCaret = preferCaret || view.hasFocus() || view.dom.contains(document.activeElement);
      preferCaret = false;
      if (active) align(useCaret);
    });
  }

  // The iframe host grows after asynchronous charts, images or fonts settle.
  // Don't pull the reader back while they operate a preview widget.
  const sizes = new ResizeObserver(() => {
    if (!scrollArea.contains(document.activeElement)) follow(false);
  });
  for (const node of [view.dom, toolbar, scrollArea, interactive || copy]) sizes.observe(node);
  window.addEventListener("scroll", () => follow(false), { passive: true });
  window.addEventListener("resize", () => follow(true));
  document.addEventListener("selectionchange", () => {
    if (view.hasFocus()) follow(true);
  });
  return {
    follow,
    setMode(mode) {
      active = mode === "split";
      if (!active) reset();
      follow(true);
    },
  };
}
