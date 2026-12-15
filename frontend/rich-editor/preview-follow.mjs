export function followPreview(view, scrollArea) {
  let active = false;
  let frame = 0;
  let pending, leader = "editor", leaderCaret = false;
  let pageTop = window.scrollY;
  let previewTop = scrollArea.scrollTop;
  let current;
  const toolbar = view.dom.closest("[data-rich-edit").querySelector(".rich-toolbar");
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
    previewTop = scrollArea.scrollTop;
  }

  function preview() {
    const iframe = interactive?.querySelector("iframe");
    return { root: iframe ? iframe.contentDocument : copy, content: iframe || copy, iframe };
  }

  const editorLine = () => Math.max(toolbar.getBoundingClientRect().bottom, 0) + 12;
  const progress = (line, box) => Math.min(1, Math.max(0, (line - box.top) / Math.max(box.height, 1)));

  function editorBlock(useCaret) {
    const { doc, selection } = view.state;
    let index;
    if (useCaret) {
      // A NodeSelection ends *after* the component, at the following block.
      index = selection.node ? selection.$from.index(0) : selection.$head.index(0);
      // Mouse selection can reach the DOM before ProseMirror reads it.
      const dom = document.getSelection();
      if (!selection.node && dom?.focusNode && view.dom.contains(dom.focusNode)) {
        const pos = view.posAtDOM(dom.focusNode, dom.focusOffset);
        if (pos >= 0 && pos <= doc.content.size) index = doc.resolve(pos).index(0);
      }
      index = Math.min(index, doc.childCount - 1);
    }
    const line = editorLine();
    let first, selected;
    doc.forEach((_node, offset, i) => {
      if (first && i !== index) return;
      const box = view.nodeDOM(offset)?.getBoundingClientRect?.();
      if (!box || box.height === 0 || box.bottom <= line || box.top >= innerHeight) return;
      first ??= { index: i, box };
      if (i === index) selected = { index: i, box };
    });
    return selected || first;
  }

  function alignPreview(useCaret) {
    const source = editorBlock(useCaret);
    const { root, content, iframe } = preview();
    const target = source && root?.querySelector(`[data-preview-block-index="${source.index}"]`);
    mark(target);
    if (!target) return;
    // Work in viewport coordinates, translating iframe blocks to the outer page.
    const pane = scrollArea.getBoundingClientRect();
    const area = content.getBoundingClientRect();
    const box = target.getBoundingClientRect();
    const top = box.top + (iframe ? area.top + iframe.clientTop : 0);
    const visible = Math.min(20, box.height);
    let desired = Math.min(pane.bottom - visible, Math.max(source.box.top, pane.top + visible - box.height));
    if (!useCaret && source.box.top < editorLine()) {
      desired = Math.max(0, pane.top) + 12 - progress(editorLine(), source.box) * box.height;
    }
    const offset = top - area.top - (desired - pane.top);
    // Add only the edge space needed to align the first or last block.
    scrollArea.style.paddingBlockStart = offset < 0 ? `${-offset}px` : "";
    const end = offset + pane.height - area.height;
    scrollArea.style.paddingBlockEnd = end > 0 ? `${end}px` : "";
    scrollArea.scrollTop = Math.max(0, offset);
    previewTop = scrollArea.scrollTop;
  }

  function alignEditor() {
    const { root, content, iframe } = preview();
    const pane = scrollArea.getBoundingClientRect();
    const line = Math.min(pane.bottom, Math.max(0, pane.top) + 12);
    const shift = iframe ? content.getBoundingClientRect().top + iframe.clientTop : 0;
    let closest, last;
    const atEnd = scrollArea.scrollTop > 0 && scrollArea.scrollHeight - scrollArea.clientHeight - scrollArea.scrollTop <= 1;
    for (const target of root?.querySelectorAll("[data-preview-block-index]") || []) {
      const box = target.getBoundingClientRect();
      if (!box.height) continue;
      const top = box.top + shift;
      const bottom = box.bottom + shift;
      const distance = Math.max(0, top - line, line - bottom);
      last = { target, top, height: box.height, distance };
      if (!closest || distance < closest.distance) closest = last;
      if (!atEnd && distance === 0) break;
    }
    // Even without end padding, reaching the bottom should reveal the last block on the left.
    if (atEnd) closest = last;
    if (!closest) return;
    const index = Number(closest.target.dataset.previewBlockIndex);
    const { doc } = view.state;
    if (!Number.isInteger(index) || index < 0 || index >= doc.childCount) return;
    const offset = doc.content.cutByIndex(0, index).size;
    const box = view.nodeDOM(offset)?.getBoundingClientRect?.();
    if (!box?.height) return;
    mark(closest.target);
    // Match the reading position inside a block, not overall scroll percentages.
    // Long charts can correspond to very short component placeholders.
    const delta = box.top + progress(line, closest) * box.height - editorLine();
    if (Math.abs(delta) > 0.5) window.scrollBy({ top: delta, behavior: "instant" });
    pageTop = window.scrollY;
  }

  function schedule(side, caret = false) {
    if (!active) return;
    pending = { side, caret: caret || (side === "editor" && pending?.side === side && pending.caret) };
    if (frame) return;
    frame = requestAnimationFrame(() => {
      frame = 0;
      const { side, caret } = pending || {};
      pending = undefined;
      if (!active || getComputedStyle(scrollArea).position !== "sticky") return reset();
      if (!side) return;
      leader = side;
      leaderCaret = Boolean(caret);
      if (side === "preview") alignEditor();
      else alignPreview(caret);
    });
  }

  // Scroll events, not wheel events, also cover keyboard, touch and scrollbar
  // drags. Record the actual position after every programmatic write (including
  // clamping/rounding), so its later event cannot move the initiating pane.
  window.addEventListener("scroll", () => {
    if (window.scrollY === pageTop) return;
    pageTop = window.scrollY;
    schedule("editor");
  }, { passive: true });
  scrollArea.addEventListener("scroll", () => {
    if (scrollArea.scrollTop === previewTop) return;
    previewTop = scrollArea.scrollTop;
    schedule("preview");
  }, { passive: true });

  // Preserve the active side on chart/image layout changes. In particular, a
  // stale editor caret must not pull the reader back during preview scrolling.
  const sizes = new ResizeObserver(() => {
    if (!pending && (leader === "preview" || !scrollArea.contains(document.activeElement))) {
      schedule(leader, leaderCaret);
    }
  });
  for (const node of [view.dom, toolbar, scrollArea, interactive || copy]) sizes.observe(node);
  window.addEventListener("resize", () => schedule(leader, leaderCaret));
  document.addEventListener("selectionchange", () => {
    if (view.hasFocus()) schedule("editor", true);
  });
  return {
    follow(useCaret) {
      schedule(useCaret ? "editor" : leader, useCaret);
    },
    setMode(mode) {
      active = mode === "split";
      pending = undefined;
      leader = "editor";
      leaderCaret = true;
      pageTop = window.scrollY;
      if (!active) reset();
      schedule("editor", true);
    },
  };
}
