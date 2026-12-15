function splitPreview(fragment) {
  const keys = [];
  const indices = [];
  const text = [document.createDocumentFragment()];
  for (const node of [...fragment.childNodes]) {
    const key = node.dataset?.strategyComponent;
    if (key && !keys.includes(key)) {
      keys.push(key);
      indices.push(node.dataset.previewBlockIndex);
      text.push(document.createDocumentFragment());
    } else {
      text.at(-1).append(node);
    }
  }
  return { keys, indices, text };
}

export function setupStrategyPreview(host, onReady) {
  const status = host.querySelector("[data-strategy-preview-status]");
  const themeRoot = document.documentElement;
  let frame, textSlots, widgetSlots, layout, pending, sizeObserver;

  function syncTheme() {
    if (frame?.contentDocument?.documentElement) {
      frame.contentDocument.documentElement.dataset.theme = themeRoot.dataset.theme;
    }
  }
  new MutationObserver(syncTheme).observe(themeRoot, { attributes: true, attributeFilter: ["data-theme"] });

  function updateText() {
    textSlots?.forEach((slot, index) => {
      slot.replaceChildren(pending.text[index]);
      slot.hidden = !slot.hasChildNodes();
    });
    widgetSlots?.forEach((widget, index) => {
      if (widget) widget.dataset.previewBlockIndex = pending.indices[index];
    });
  }

  return fragment => {
    pending = splitPreview(fragment);
    const signature = pending.keys.join("/");
    if (frame && layout === signature) {
      updateText();
      return;
    }

    sizeObserver?.disconnect();
    textSlots = undefined;
    widgetSlots = undefined;
    layout = signature;
    const next = document.createElement("iframe");
    next.title = "策略正文与交互图表实时预览";
    next.className = "rich-preview-frame";
    if (frame) next.style.height = frame.style.height;
    frame?.remove();
    frame = next;
    status.hidden = false;
    status.textContent = "正在加载策略预览…";

    next.addEventListener("load", () => {
      if (frame !== next) return;
      const child = next.contentDocument;
      const article = child?.querySelector("[data-strategy-edit-preview]");
      if (!article) {
        status.textContent = "暂时无法加载策略预览，请刷新后重试。";
        next.remove();
        frame = undefined;
        return;
      }
      const widgets = new Map([...child.querySelectorAll("template[data-preview-component]")]
        .map(template => [template.dataset.previewComponent, template.content]));
      widgetSlots = [];
      textSlots = pending.text.map((_, index) => {
        const slot = child.createElement("div");
        slot.className = "rich-text strategy-preview-text";
        article.append(slot);
        const widget = widgets.get(pending.keys[index]);
        if (widget) {
          const element = widget.firstElementChild.cloneNode(true);
          article.append(element);
          widgetSlots[index] = element;
        }
        return slot;
      });
      syncTheme();
      updateText();
      status.hidden = true;
      function resize() {
        if (host.offsetWidth) next.style.height = `${Math.ceil(article.getBoundingClientRect().height)}px`;
      }
      resize();
      sizeObserver = new ResizeObserver(resize);
      sizeObserver.observe(article);
      article.dispatchEvent(new Event("personalos-strategy-ready"));
      onReady();
    }, { once: true });
    next.src = host.dataset.strategyPreviewUrl;
    host.append(next);
  };
}
