import { widgetHeights } from "./strategy-spacing.mjs";
import { valuesFrom } from "./component-settings.mjs";

function https(value) {
  try {
    const url = new URL(value);
    return url.protocol === "https:" && !url.username && !url.password && !value.includes("\\");
  } catch { return false; }
}

function widgetPreview(doc, template, fields) {
  const wrapper = doc.createElement("div");
  wrapper.className = "strategy-preview-widget";
  const element = template.firstElementChild.cloneNode(true);
  const heading = element.querySelector(":scope > :is(figcaption,h4,h5)") || doc.createElement("h4");
  if (!heading.parentNode) wrapper.append(heading);
  const credit = doc.createElement("p");
  credit.className = "strategy-note";
  wrapper.append(element, credit);
  let previous;
  function apply(raw) {
    if (previous === raw) return;
    const values = valuesFrom(raw);
    const before = valuesFrom(previous);
    previous = raw;
    const get = name => typeof values[name] === "string" && values[name].trim() || fields[name]?.default || "";
    heading.textContent = get("title");
    heading.hidden = !heading.textContent;
    const source = get("source");
    const url = https(get("url")) ? get("url") : "";
    credit.hidden = !source && !url;
    credit.replaceChildren("数据来源：");
    if (url) {
      const link = doc.createElement("a");
      link.href = url;
      link.rel = "noopener noreferrer";
      link.target = "_blank";
      link.textContent = source || url;
      credit.append(link);
    } else credit.append(source);
    element.querySelectorAll("li > a:not([download])").forEach((a, index) => {
      if (!fields["ref" + (index + 1)]) return;
      a.firstChild.textContent = get("ref" + (index + 1));
      const name = "link" + (index + 1);
      a.href = https(get(name)) ? get(name) : fields[name].default;
    });
    if (element.localName === "dl") element.querySelectorAll("dt").forEach((term, index) => {
      term.textContent = get("term" + (index + 1));
      term.nextElementSibling.textContent = get("note" + (index + 1));
    });
    for (const [name, spec] of Object.entries(fields)) {
      if (before[name] === values[name]) continue;
      const value = get(name);
      if (spec.options && !Object.hasOwn(spec.options, value)) continue;
      if (spec.selector) {
        const input = element.querySelector(spec.selector);
        if (spec.type === "number" && (!Number.isFinite(+value) || +value < +spec.min || +value > +spec.max)) continue;
        if (input.localName === "input") input.defaultValue = value;
        input.value = value;
        input.dispatchEvent(new Event(input.localName === "select" ? "change" : "input"));
      } else if (name === "dataset" || name === "rate") {
        const key = name === "dataset" ? "index" : "rate";
        element.setAttribute("data-default-" + key, value);
        element.dispatchEvent(new Event("strategy-default-" + key));
      }
    }
  }
  return { wrapper, apply };
}

function splitPreview(fragment) {
  const keys = [];
  const indices = [];
  const settings = [];
  const text = [document.createDocumentFragment()];
  for (const node of [...fragment.childNodes]) {
    const key = node.dataset?.strategyComponent;
    if (key && !keys.includes(key)) {
      keys.push(key);
      settings.push(node.dataset.strategySettings || "");
      indices.push(node.dataset.previewBlockIndex);
      text.push(document.createDocumentFragment());
    } else {
      text.at(-1).append(node);
    }
  }
  return { keys, indices, settings, text };
}

export function setupStrategyPreview(host, onReady, fields, onHeights) {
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
      if (!widget) return;
      widget.wrapper.dataset.previewBlockIndex = pending.indices[index];
      widget.apply(pending.settings[index]);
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
        onHeights(new Map());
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
          const id = pending.keys[index];
          const preview = widgetPreview(child, widget, fields[id]);
          preview.wrapper.dataset.previewComponentId = id;
          article.append(preview.wrapper);
          widgetSlots[index] = preview;
        }
        return slot;
      });
      syncTheme();
      updateText();
      status.hidden = true;
      const wrappers = widgetSlots.filter(Boolean).map(widget => widget.wrapper);
      function resize() {
        if (frame !== next || !host.offsetWidth) return;
        const height = Math.ceil(article.getBoundingClientRect().height) + "px";
        if (next.style.height !== height) next.style.height = height;
        onHeights(widgetHeights(wrappers));
      }
      resize();
      sizeObserver = new ResizeObserver(resize);
      for (const element of [article, ...wrappers]) sizeObserver.observe(element);
      article.dispatchEvent(new Event("personalos-strategy-ready"));
      onReady();
    }, { once: true });
    next.src = host.dataset.strategyPreviewUrl;
    host.append(next);
  };
}
