export function followPreview(view, scrollArea) {
  let active = false;
  let frame = 0;
  let preferCaret = false;
  const toolbar = view.dom.closest("[data-rich-edit]").querySelector(".rich-toolbar");

  function follow(useCaret) {
    if (!active) return;
    preferCaret ||= useCaret;
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const useCaret = preferCaret || view.hasFocus();
      preferCaret = false;
      if (!active || getComputedStyle(scrollArea).position !== "sticky") return;
      const readingLine = Math.max(toolbar.getBoundingClientRect().bottom, 0) + 12;
      // A mouse selection can reach the DOM before ProseMirror reads it.
      const selection = document.getSelection();
      const head = selection?.focusNode;
      const domPosition = head && view.dom.contains(head)
        ? view.posAtDOM(head, selection.focusOffset) : view.state.selection.head;
      const caret = Math.min(view.state.doc.resolve(domPosition).index(0), view.state.doc.childCount - 1);
      let caretBox;
      let firstVisible = -1;
      view.state.doc.forEach((_node, offset, index) => {
        if (firstVisible >= 0 && index !== caret) return;
        const box = view.nodeDOM(offset)?.getBoundingClientRect?.();
        if (index === caret) caretBox = box;
        if (firstVisible < 0 && box && box.bottom > readingLine && box.top < innerHeight) firstVisible = index;
      });
      const index = useCaret && caretBox && caretBox.bottom > readingLine && caretBox.top < innerHeight
        ? caret : firstVisible;
      if (index < 0) return;
      const selector = `[data-preview-block-index="${index}"]`;
      const iframe = scrollArea.querySelector("iframe");
      const target = iframe ? iframe.contentDocument?.querySelector(selector) : scrollArea.querySelector(selector);
      if (!target) return;
      const frameTop = iframe?.getBoundingClientRect().top ?? 0;
      const delta = frameTop + target.getBoundingClientRect().top - scrollArea.getBoundingClientRect().top - 12;
      scrollArea.scrollTop += delta;
    });
  }

  window.addEventListener("scroll", () => follow(false), { passive: true });
  window.addEventListener("resize", () => follow(true));
  document.addEventListener("selectionchange", () => {
    if (view.hasFocus()) follow(true);
  });
  return {
    follow,
    setMode(mode) {
      active = mode === "split";
      follow(true);
    },
  };
}
