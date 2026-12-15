import { closeHistory } from "prosemirror-history";
import { setupComponentSource } from "./component-source.mjs";
import { NodeSelection } from "prosemirror-state";

export function valuesFrom(raw) {
  try {
    const values = JSON.parse(raw);
    if (values && typeof values === "object" && !Array.isArray(values)) return values;
  } catch { /* Unsupported pasted settings are never used to render markup. */ }
  return {};
}

function fieldControl(name, spec) {
  const label = document.createElement("label");
  label.append(spec.label);
  const control = document.createElement(["select", "textarea"].includes(spec.type) ? spec.type : "input");
  if (control.localName === "input") control.type = spec.type || "text";
  if (spec.options) {
    for (const [value, text] of Object.entries(spec.options)) control.add(new Option(text, value));
  }
  for (const attr of ["min", "max", "step", "maxLength"]) if (spec[attr] != null) control[attr] = spec[attr];
  if (spec.type === "url") {
    control.pattern = "https://.+";
    control.placeholder = "https://…";
  }
  if (spec.type === "textarea") control.rows = 3;
  control.dataset.setting = name;
  control.autocomplete = "off";
  control.value = spec.default;
  label.append(control);
  return label;
}

// Keep the inspector inside the atomic node but out of the serialized document.
// A single NodeSelection tracks the card while its controls hold browser focus.
export function componentView(labels, definitions) {
  return (initial, view, getPos) => {
    let node = initial;
    const { id } = node.attrs;
    const fields = definitions[id];
    const dom = document.createElement("div");
    dom.className = "strategy-component-card";
    dom.dataset.strategyComponent = id;
    dom.setAttribute("role", "group");
    dom.setAttribute("aria-label", labels[id]);
    dom.contentEditable = "false";
    const heading = document.createElement("button");
    heading.type = "button";
    heading.className = "strategy-component-heading";
    heading.setAttribute("aria-expanded", "false");
    const title = document.createElement("strong");
    const action = document.createElement("span");
    action.textContent = "编辑属性";
    heading.append(title, action);
    const panel = document.createElement("div");
    panel.className = "strategy-component-fields";
    panel.hidden = true;
    const source = setupComponentSource(id, fields, values => commit(values, true));
    panel.append(source.menu);
    const form = view.dom.closest("form");
    function revealEditorForControl() {
      if (!heading.getClientRects().length) {
        form.querySelector('[data-editor-view="visual"]')?.click();
      }
      view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, getPos())).scrollIntoView());
    }
    function revealInvalidControl(event) {
      if (panel.contains(event.target) && !event.target.getClientRects().length) revealEditorForControl();
    }
    function stopUnappliedSave(event) {
      if (event.defaultPrevented || !source.pending()) return;
      event.preventDefault();
      revealEditorForControl();
      source.focusPending();
    }
    form?.addEventListener("submit", stopUnappliedSave, true);
    form?.addEventListener("invalid", revealInvalidControl, true);
    const controls = new Map();
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = id.endsWith("-sources") ? "编辑参考资料" : "编辑条目";
    details.append(summary);
    for (const [name, spec] of Object.entries(fields)) {
      const label = fieldControl(name, spec);
      if (/^(ref|link|term|note)\d+$/.test(name)) details.append(label);
      else panel.append(label);
      controls.set(name, label.lastChild);
    }
    if (details.children.length > 1) panel.append(details);
    const note = document.createElement("small");
    note.textContent = "来源链接仅用于标注，不会从外部网址加载数据。";
    const reset = document.createElement("button");
    reset.type = "button";
    reset.textContent = "恢复组件默认值";
    panel.append(note, reset);
    dom.append(heading, panel);

    function sync() {
      const values = valuesFrom(node.attrs.settings);
      source.sync(values);
      title.textContent = typeof values.title === "string" && values.title.trim() || labels[id];
      for (const [name, input] of controls) {
        const value = typeof values[name] === "string" ? values[name] : fields[name].default;
        if (input.value !== value) input.value = value;
      }
    }
    function commit(values, isolated = false) {
      const pos = getPos();
      const settings = Object.keys(values).length ? JSON.stringify(values) : null;
      const tr = view.state.tr;
      if (isolated) closeHistory(tr);
      tr.setNodeMarkup(pos, null, { id, settings });
      view.dispatch(tr.setSelection(NodeSelection.create(tr.doc, pos)));
      if (isolated) view.dispatch(closeHistory(view.state.tr));
    }
    dom.addEventListener("click", event => {
      if (panel.contains(event.target)) return;
      view.dispatch(view.state.tr.setSelection(NodeSelection.create(view.state.doc, getPos())));
    });
    panel.addEventListener("input", event => {
      const input = event.target;
      const name = input.dataset.setting;
      if (!controls.has(name)) return;
      const values = valuesFrom(node.attrs.settings);
      if (input.value === fields[name].default) delete values[name];
      else values[name] = input.value;
      commit(values);
    });
    panel.addEventListener("keydown", event => {
      if (event.key === "Enter" && event.target.localName === "input") event.preventDefault();
      if (event.key === "Escape") view.focus();
    });
    reset.addEventListener("click", () => commit({}));
    sync();
    return {
      dom,
      update(next) {
        if (next.type !== node.type || next.attrs.id !== id) return false;
        node = next;
        sync();
        return true;
      },
      selectNode() {
        dom.classList.add("ProseMirror-selectednode");
        heading.setAttribute("aria-expanded", "true");
        action.textContent = "组件属性";
        panel.hidden = false;
      },
      deselectNode() {
        dom.classList.remove("ProseMirror-selectednode");
        heading.setAttribute("aria-expanded", "false");
        action.textContent = "编辑属性";
        panel.hidden = true;
      },
      stopEvent(event) { return panel.contains(event.target) || heading.contains(event.target) && event.type !== "dragstart"; },
      ignoreMutation() { return true; },
      destroy() {
        form?.removeEventListener("submit", stopUnappliedSave, true);
        form?.removeEventListener("invalid", revealInvalidControl, true);
      },
    };
  };
}
