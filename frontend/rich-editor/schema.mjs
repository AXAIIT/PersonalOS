import { DOMParser, DOMSerializer, Schema } from "prosemirror-model";
import { tableNodes } from "prosemirror-tables";
import { codeLanguage } from "./markdown.mjs";

const assetId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;
const strategyAnchor = /^(?:fi|dca|article-section)-[a-z0-9-]{1,60}$/;

export function safeLink(value, allowStrategyAnchor = false) {
  if (allowStrategyAnchor && value?.startsWith("#") && strategyAnchor.test(value.slice(1))) return value;
  if (!/^https?:\/\//i.test(value || "")) return null;
  try {
    const url = new URL(value);
    return ["http:", "https:"].includes(url.protocol) ? url.href : null;
  } catch {
    return null;
  }
}

function assetAttrs(element) {
  const id = element.getAttribute("data-asset");
  return assetId.test(id) ? { id: id.toLowerCase() } : false;
}

export function makeSchema(assets, components) {
  const nodes = {
    doc: { content: "block+" },
    paragraph: {
      group: "block", content: "inline*",
      parseDOM: [{ tag: "p" }, {
        tag: "div", getAttrs: element => element.querySelector("p,div,h2,h3,h4,h5,h6,ul,ol,blockquote,pre,table,hr") ? false : null,
      }],
      toDOM: () => ["p", 0],
    },
    blockquote: {
      group: "block", content: "block+", defining: true,
      parseDOM: [{ tag: "blockquote" }], toDOM: () => ["blockquote", 0],
    },
    heading: {
      attrs: { level: { default: 2 }, anchor: { default: null } }, group: "block", content: "inline*", defining: true,
      parseDOM: [2, 3, 4, 5, 6].map(level => ({ tag: `h${level}`, getAttrs: element => {
        const anchor = element.dataset.strategyAnchor;
        return { level, anchor: level === 2 && components && strategyAnchor.test(anchor) ? anchor : null };
      } })),
      toDOM: node => [`h${node.attrs.level}`, node.attrs.anchor ? { "data-strategy-anchor": node.attrs.anchor } : {}, 0],
    },
    code_block: {
      attrs: { language: { default: null } }, group: "block", content: "text*", marks: "", code: true, defining: true,
      parseDOM: [{ tag: "pre", preserveWhitespace: "full", getAttrs: element => ({
        language: codeLanguage(element.getAttribute("data-code-language")),
      }) }], toDOM: node => ["pre", node.attrs.language ? {"data-code-language": node.attrs.language} : {}, ["code", 0]],
    },
    horizontal_rule: { group: "block", atom: true, parseDOM: [{ tag: "hr" }], toDOM: () => ["hr"] },
    bullet_list: { group: "block", content: "list_item+", parseDOM: [{ tag: "ul" }], toDOM: () => ["ul", 0] },
    ordered_list: {
      attrs: { order: { default: 1 } }, group: "block", content: "list_item+",
      parseDOM: [{ tag: "ol", getAttrs: element => {
        const order = Number(element.getAttribute("start"));
        return { order: Number.isInteger(order) && order >= 1 && order <= 1000000 ? order : 1 };
      } }],
      toDOM: node => ["ol", node.attrs.order === 1 ? {} : { start: node.attrs.order }, 0],
    },
    list_item: {
      attrs: { checked: { default: null } }, content: "paragraph block*", defining: true,
      parseDOM: [{ tag: "li", getAttrs: element => {
        const checked = element.getAttribute("data-task-checked");
        return { checked: checked === "true" ? true : checked === "false" ? false : null };
      } }], toDOM: node => ["li", node.attrs.checked === null ? {} : {"data-task-checked": String(node.attrs.checked)}, 0],
    },
    text: { group: "inline" },
    hard_break: {
      group: "inline", inline: true, selectable: false,
      parseDOM: [{ tag: "br" }], toDOM: () => ["br"],
    },
    ...tableNodes({ tableGroup: "block", cellContent: "paragraph+" }),
  };
  const marks = {
    link: {
      attrs: { href: {} }, inclusive: false,
      parseDOM: [{ tag: "a[href]:not([data-asset])", getAttrs: element => {
        const href = safeLink(element.getAttribute("href"), Boolean(components));
        return href ? { href } : false;
      } }],
      toDOM: mark => ["a", { href: mark.attrs.href, rel: "noopener noreferrer" }, 0],
    },
    strong: {
      parseDOM: [{ tag: "strong" }, { tag: "b" }, { style: "font-weight", getAttrs: value =>
        /^(bold|bolder|[5-9]00)$/.test(value) ? null : false }],
      toDOM: () => ["strong", 0],
    },
    em: { parseDOM: [{ tag: "em" }, { tag: "i" }, { style: "font-style=italic" }], toDOM: () => ["em", 0] },
    underline: {
      parseDOM: [{ tag: "u" }, ...["text-decoration", "text-decoration-line"].map(style => ({
        style, getAttrs: value => value.split(/\s+/).includes("underline") ? null : false,
      }))],
      toDOM: () => ["u", 0],
    },
    strike: { parseDOM: [{ tag: "s" }, { tag: "del" }, { tag: "strike" }], toDOM: () => ["s", 0] },
    code: { excludes: "_", code: true, parseDOM: [{ tag: "code" }], toDOM: () => ["code", 0] },
  };
  if (assets) {
    nodes.image = {
      group: "inline", inline: true, atom: true, attrs: { id: {}, alt: { default: "" } }, marks: "",
      parseDOM: [{ tag: "img[data-asset]", getAttrs: element => {
        const attrs = assetAttrs(element);
        return attrs && { ...attrs, alt: element.getAttribute("alt") || "" };
      } }],
      toDOM: node => ["img", { "data-asset": node.attrs.id, src: `/files/${node.attrs.id}/`, alt: node.attrs.alt }],
    };
    marks.asset_link = {
      attrs: { id: {} }, inclusive: false, excludes: "link",
      parseDOM: [{ tag: "a[data-asset]", getAttrs: assetAttrs }],
      toDOM: mark => ["a", { "data-asset": mark.attrs.id, href: `/files/${mark.attrs.id}/` }, 0],
    };
    marks.link.excludes = "link asset_link";
  }
  if (components) {
    nodes.strategy_component = {
      group: "block", atom: true, draggable: true, attrs: { id: {}, settings: { default: null } },
      parseDOM: [{ tag: "div[data-strategy-component]", priority: 60, getAttrs: element => {
        const id = element.dataset.strategyComponent;
        if (!Object.prototype.hasOwnProperty.call(components, id)) return false;
        return { id, settings: element.dataset.strategySettings || null };
      } }],
      toDOM: node => ["div", {
        "data-strategy-component": node.attrs.id, "data-strategy-settings": node.attrs.settings, class: "strategy-component-card", contenteditable: "false",
      }, components[node.attrs.id]],
    };
  }
  return new Schema({ nodes, marks });
}

export function cleanHtml(html, allowStrategy = false) {
  const template = document.createElement("template");
  template.innerHTML = html;
  for (const element of template.content.querySelectorAll("script,style,iframe,object,embed,video,audio,svg,math,template,form,link,meta")) {
    element.remove();
  }
  const allowed = new Set(["href", "style", "data-asset", "alt", "start", "data-task-checked", "data-code-language"]);
  if (allowStrategy) {
    allowed.add("data-strategy-component");
    allowed.add("data-strategy-settings");
    allowed.add("data-strategy-anchor");
  }
  const styles = ["font-weight", "font-style", "text-decoration", "text-decoration-line"];
  for (const element of template.content.querySelectorAll("*")) {
    for (const attribute of element.getAttributeNames()) {
      if (!allowed.has(attribute)) element.removeAttribute(attribute);
    }
    if (element.hasAttribute("href") && (element.localName !== "a" || !safeLink(element.getAttribute("href"), allowStrategy))) {
      element.removeAttribute("href");
    }
    if (element.hasAttribute("style")) {
      const kept = styles.map(property => [property, element.style.getPropertyValue(property)])
        .filter(([, value]) => value && /^[\w -]+$/.test(value));
      element.removeAttribute("style");
      for (const [property, value] of kept) element.style.setProperty(property, value);
    }
  }
  return template;
}

export function textDocument(schema, text) {
  return schema.nodes.doc.create(null, text.split(/\r?\n/).map(line =>
    schema.nodes.paragraph.create(null, line ? schema.text(line) : null)));
}

export function readDocument(schema, raw) {
  return /<[a-z][^>]*>/i.test(raw)
    ? DOMParser.fromSchema(schema).parse(cleanHtml(raw, Boolean(schema.nodes.strategy_component)).content)
    : textDocument(schema, raw);
}

export function hasContent(doc) {
  if (doc.textContent.trim()) return true;
  const { image, strategy_component: component } = doc.type.schema.nodes;
  let hasBlock = false;
  doc.descendants(node => {
    if (node.type === image || node.type === component) hasBlock = true;
    return !hasBlock;
  });
  return hasBlock;
}

export function previewDocument(schema, doc) {
  const fragment = DOMSerializer.fromSchema(schema).serializeFragment(doc.content);
  for (const anchor of fragment.querySelectorAll("a[href]")) {
    if (anchor.getAttribute("href").startsWith("#")) {
      anchor.removeAttribute("href");
      continue;
    }
    anchor.target = "_blank";
    anchor.rel = "noopener noreferrer";
  }
  return fragment;
}

export function writeDocument(schema, doc) {
  if (!hasContent(doc)) return "";
  const { nodes, marks } = DOMSerializer.fromSchema(schema);
  const serializer = schema.nodes.image ? new DOMSerializer({
    ...nodes, image: node => ["img", { "data-asset": node.attrs.id, alt: node.attrs.alt }],
  }, {
    ...marks, asset_link: mark => ["a", { "data-asset": mark.attrs.id }, 0],
  }) : DOMSerializer.fromSchema(schema);
  const host = document.createElement("div");
  host.append(serializer.serializeFragment(doc.content));
  for (const component of host.querySelectorAll("[data-strategy-component]")) {
    component.replaceChildren();
    component.removeAttribute("class");
    component.removeAttribute("contenteditable");
  }
  return host.innerHTML;
}

export function newAsset(schema, asset) {
  if (!schema.nodes.image || !assetId.test(asset.id)) return null;
  const id = asset.id.toLowerCase();
  return asset.isImage
    ? schema.nodes.image.create({ id, alt: asset.name })
    : schema.text(asset.name || "附件", [schema.marks.asset_link.create({ id })]);
}
