import { DOMParser, DOMSerializer, Schema } from "prosemirror-model";

const assetId = /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i;

export function safeLink(value) {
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

export function makeSchema(assets) {
  const nodes = {
    doc: { content: "block+" },
    paragraph: {
      group: "block", content: "inline*",
      parseDOM: [{ tag: "p" }, {
        tag: "div", getAttrs: element => element.querySelector("p,div,h2,h3,ul,ol,blockquote,pre") ? false : null,
      }],
      toDOM: () => ["p", 0],
    },
    blockquote: {
      group: "block", content: "block+", defining: true,
      parseDOM: [{ tag: "blockquote" }], toDOM: () => ["blockquote", 0],
    },
    heading: {
      attrs: { level: { default: 2 } }, group: "block", content: "inline*", defining: true,
      parseDOM: [2, 3].map(level => ({ tag: `h${level}`, attrs: { level } })),
      toDOM: node => [`h${node.attrs.level}`, 0],
    },
    code_block: {
      group: "block", content: "text*", marks: "", code: true, defining: true,
      parseDOM: [{ tag: "pre", preserveWhitespace: "full" }], toDOM: () => ["pre", ["code", 0]],
    },
    bullet_list: { group: "block", content: "list_item+", parseDOM: [{ tag: "ul" }], toDOM: () => ["ul", 0] },
    ordered_list: {
      attrs: { order: { default: 1 } }, group: "block", content: "list_item+",
      parseDOM: [{ tag: "ol", getAttrs: element => {
        const order = Number(element.getAttribute("start"));
        return { order: Number.isInteger(order) && order >= 1 && order <= 1000000 ? order : 1 };
      } }],
      toDOM: node => ["ol", node.attrs.order === 1 ? {} : { start: node.attrs.order }, 0],
    },
    list_item: { content: "paragraph block*", defining: true, parseDOM: [{ tag: "li" }], toDOM: () => ["li", 0] },
    text: { group: "inline" },
    hard_break: {
      group: "inline", inline: true, selectable: false,
      parseDOM: [{ tag: "br" }], toDOM: () => ["br"],
    },
  };
  const marks = {
    link: {
      attrs: { href: {} }, inclusive: false,
      parseDOM: [{ tag: "a[href]:not([data-asset])", getAttrs: element => {
        const href = safeLink(element.getAttribute("href"));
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
  return new Schema({ nodes, marks });
}

export function cleanHtml(html) {
  const template = document.createElement("template");
  template.innerHTML = html;
  for (const element of template.content.querySelectorAll("script,style,iframe,object,embed,video,audio,svg,math,template,form,link,meta")) {
    element.remove();
  }
  const allowed = new Set(["href", "style", "data-asset", "alt", "start"]);
  const styles = ["font-weight", "font-style", "text-decoration", "text-decoration-line"];
  for (const element of template.content.querySelectorAll("*")) {
    for (const attribute of element.getAttributeNames()) {
      if (!allowed.has(attribute)) element.removeAttribute(attribute);
    }
    if (element.hasAttribute("href") && (element.localName !== "a" || !safeLink(element.getAttribute("href")))) {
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
    ? DOMParser.fromSchema(schema).parse(cleanHtml(raw).content)
    : textDocument(schema, raw);
}

export function hasContent(doc) {
  if (doc.textContent.trim()) return true;
  const image = doc.type.schema.nodes.image;
  if (!image) return false;
  let hasImage = false;
  doc.descendants(node => {
    if (node.type === image) hasImage = true;
    return !hasImage;
  });
  return hasImage;
}

export function previewDocument(schema, doc) {
  const fragment = DOMSerializer.fromSchema(schema).serializeFragment(doc.content);
  for (const anchor of fragment.querySelectorAll("a[href]")) {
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
  return host.innerHTML;
}

export function newAsset(schema, asset) {
  if (!schema.nodes.image || !assetId.test(asset.id)) return null;
  const id = asset.id.toLowerCase();
  return asset.isImage
    ? schema.nodes.image.create({ id, alt: asset.name })
    : schema.text(asset.name || "附件", [schema.marks.asset_link.create({ id })]);
}
