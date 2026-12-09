"use strict";

(() => {
  const assetIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
  const blockTags = new Set(["P", "BR", "H2", "H3", "UL", "OL", "LI", "BLOCKQUOTE", "PRE", "CODE", "STRONG", "EM"]);
  const aliases = { B: "strong", I: "em", DIV: "p" };
  const excluded = new Set(["SCRIPT", "STYLE", "IFRAME", "FORM", "TEMPLATE", "OBJECT", "SVG", "MATH"]);

  function externalHref(value) {
    if (!value) return "";
    try {
      const url = new URL(value);
      return ["https:", "http:"].includes(url.protocol) ? url.href : "";
    } catch {
      return "";
    }
  }

  // The saved representation keeps stable asset IDs. Only the editing surface has preview URLs.
  function copyChildren(source, destination, showThumbnails, knownAssets) {
    for (const node of source.childNodes) {
      if (node.nodeType === Node.TEXT_NODE) {
        destination.append(document.createTextNode(node.textContent));
        continue;
      }
      if (node.nodeType !== Node.ELEMENT_NODE || excluded.has(node.tagName)) continue;
      const tag = node.tagName;
      const assetId = node.getAttribute("data-asset") || "";
      const hasAsset = assetIdPattern.test(assetId);
      let clean;
      if (tag === "IMG") {
        if (!hasAsset) continue;
        clean = document.createElement("img");
        clean.dataset.asset = assetId;
        const alt = node.getAttribute("alt") || knownAssets.get(assetId)?.textContent || "图片";
        clean.setAttribute("alt", alt);
        if (showThumbnails && knownAssets.has(assetId)) clean.src = "/files/" + assetId + "/";
      } else if (tag === "A") {
        const href = externalHref(node.getAttribute("href"));
        if (hasAsset || href) {
          clean = document.createElement("a");
          if (hasAsset) {
            clean.dataset.asset = assetId;
            if (showThumbnails) clean.href = "/files/" + assetId + "/";
          } else {
            clean.href = href;
          }
        }
      } else if (blockTags.has(tag) || aliases[tag]) {
        clean = document.createElement(aliases[tag] || tag.toLowerCase());
      }
      if (clean) destination.append(clean);
      copyChildren(node, clean || destination, showThumbnails, knownAssets);
    }
  }

  function enableEditor(field) {
    const input = field.querySelector("textarea");
    const ui = field.querySelector(".rich-ui");
    if (!input || !ui || !("contentEditable" in document.documentElement)) return;
    const surface = ui.querySelector(".rich-surface");
    const picker = ui.querySelector(".asset-select");
    const options = new Map(Array.from(picker?.options || []).map(option => [option.value, option]));
    const source = document.createElement("template");
    if (/<[a-z][^>]*>/i.test(input.value)) {
      source.innerHTML = input.value;
    } else {
      for (const line of input.value.split(/\r?\n/)) {
        const paragraph = document.createElement("p");
        paragraph.textContent = line;
        source.content.append(paragraph);
      }
    }
    copyChildren(source.content, surface, true, options);
    input.hidden = true;
    input.required = false;
    ui.hidden = false;
    if (input.id) {
      const label = field.querySelector("label");
      if (label) {
        label.id = input.id + "_label";
        surface.setAttribute("aria-labelledby", label.id);
        label.addEventListener("click", event => { event.preventDefault(); surface.focus(); });
      }
    }

    let savedRange = null;
    function capture() {
      const selection = window.getSelection();
      if (selection?.rangeCount && surface.contains(selection.anchorNode) && surface.contains(selection.focusNode)) {
        savedRange = selection.getRangeAt(0).cloneRange();
      }
    }
    function restore() {
      surface.focus();
      const selection = window.getSelection();
      if (!selection) return;
      if (!savedRange || !surface.contains(savedRange.commonAncestorContainer)) {
        savedRange = document.createRange();
        savedRange.selectNodeContents(surface);
        savedRange.collapse(false);
      }
      selection.removeAllRanges();
      selection.addRange(savedRange);
    }
    function serialize() {
      const box = document.createElement("div");
      copyChildren(surface, box, false, options);
      input.value = box.textContent.trim() || box.querySelector("[data-asset]") ? box.innerHTML : "";
    }
    function insertAtCaret(element) {
      restore();
      const selected = window.getSelection();
      if (!selected?.rangeCount) return;
      const range = selected.getRangeAt(0);
      range.deleteContents();
      range.insertNode(element);
      range.setStartAfter(element);
      range.collapse(true);
      selected.removeAllRanges();
      selected.addRange(range);
      savedRange = range.cloneRange();
      serialize();
    }
    for (const type of ["keyup", "mouseup", "focusout", "touchend"]) surface.addEventListener(type, capture);
    surface.addEventListener("input", () => { capture(); serialize(); });
    surface.addEventListener("click", event => {
      if (event.target.closest("a")) event.preventDefault();
    });
    surface.addEventListener("paste", event => {
      event.preventDefault();
      const uploader = ui.querySelector("[data-image-upload]");
      const images = [...(event.clipboardData?.files || [])].filter(file => file.type.startsWith("image/"));
      if (uploader && images.length) {
        capture();
        uploader.dispatchEvent(new CustomEvent("recipe-image-paste", {bubbles: true, detail: images}));
        return;
      }
      const text = event.clipboardData?.getData("text/plain") || "";
      document.execCommand("insertText", false, text);
      capture(); serialize();
    });
    surface.addEventListener("drop", event => {
      // Keep files and arbitrary dragged HTML out of the document model.
      event.preventDefault();
    });
    ui.querySelectorAll("[data-command]").forEach(button => {
      button.addEventListener("mousedown", event => { capture(); event.preventDefault(); });
      button.addEventListener("click", () => {
        const command = button.dataset.command;
        restore();
        if (command === "link") {
          const typed = window.prompt("输入以 https:// 或 http:// 开头的网址");
          if (typed === null) return;
          const url = externalHref(typed.trim());
          if (!url) { window.alert("请输入有效的 http 或 https 网址。"); return; }
          const selectedText = window.getSelection()?.toString() || url;
          const anchor = document.createElement("a");
          anchor.href = url;
          anchor.textContent = selectedText;
          insertAtCaret(anchor);
        } else if (command === "heading" || command === "paragraph") {
          document.execCommand("formatBlock", false, command === "heading" ? "h2" : "p");
        } else {
          document.execCommand(command, false);
        }
        capture(); serialize();
      });
    });

    ui.querySelector(".insert-button")?.addEventListener("click", () => {
      const chosen = picker?.selectedOptions[0];
      if (!chosen || !assetIdPattern.test(chosen.value)) {
        const button = picker?.closest(".recipe-select")?.querySelector(".facet-trigger");
        (button || picker)?.focus();
        return;
      }
      const assetId = chosen.value;
      options.set(assetId, chosen);
      const fileSelector = input.form?.querySelector("select[name='files']");
      if (fileSelector) {
        const attached = Array.from(fileSelector.options).find(option => option.value === assetId);
        if (attached) { attached.selected = true; fileSelector.dispatchEvent(new Event("change", { bubbles: true })); }
      }
      const image = chosen.dataset.image === "yes";
      const node = document.createElement(image ? "img" : "a");
      node.dataset.asset = assetId;
      if (image) {
        node.alt = chosen.textContent;
        node.src = "/files/" + assetId + "/";
      } else {
        node.href = "/files/" + assetId + "/";
        node.textContent = chosen.textContent;
      }
      insertAtCaret(node);
    });
    input.form?.addEventListener("submit", serialize);
  }

  document.querySelectorAll("[data-rich-field]").forEach(enableEditor);
  document.addEventListener("submit", event => {
    const {confirm} = event.target.dataset;
    if (confirm && !window.confirm(confirm)) event.preventDefault();
  });
})();
