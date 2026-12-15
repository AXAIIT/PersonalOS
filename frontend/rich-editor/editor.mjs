import "prosemirror-view/style/prosemirror.css";
import { DOMParser, Slice } from "prosemirror-model";
import { renderMarkdown } from "./markdown.mjs";
import { tableActions } from "./structures.mjs";
import { closeHistory } from "prosemirror-history";
import { EditorState, Selection } from "prosemirror-state";
import { EditorView } from "prosemirror-view";
import { editorCommands } from "./commands.mjs";
import { setupContextMenu } from "./context-menu.mjs";
import { setupLink } from "./link.mjs";
import { followPreview } from "./preview-follow.mjs";
import { componentView } from "./component-settings.mjs";
import { reserveComponentHeights } from "./strategy-spacing.mjs";
import { setupStrategyPreview } from "./strategy-preview.mjs";
import {
  cleanHtml, hasContent, makeSchema, newAsset, previewDocument, readDocument, textDocument, writeDocument,
} from "./schema.mjs";

function enableEditor(field, revealEditor) {
  const input = field.querySelector("textarea");
  if (!input) return;
  const ui = field.querySelector(".rich-ui");
  const editPane = ui.querySelector("[data-rich-edit]");
  const toolbar = ui.querySelector(".rich-toolbar");
  const previewPane = ui.querySelector("[data-rich-preview]");
  const previewCopy = previewPane.querySelector("[data-rich-preview-copy]");
  const previewEmpty = previewPane.querySelector("[data-rich-preview-empty]");
  const interactivePreview = previewPane.querySelector("[data-strategy-preview-url]");
  const fields = JSON.parse(ui.querySelector("#strategy-component-fields")?.textContent || "null");
  let componentHeights = new Map();
  const renderStrategyPreview = interactivePreview ? setupStrategyPreview(interactivePreview, () => follower.follow(true), fields, heights => {
    componentHeights = heights;
    reserveComponentHeights(view.dom, componentHeights);
  }) : null;
  const format = ui.querySelector("[data-block-format]");
  const buttons = [...ui.querySelectorAll("[data-command]")];
  const tableButtons = [...ui.querySelectorAll("[data-table-action]")];
  const feedback = ui.querySelector("[data-rich-feedback]");
  const count = ui.querySelector("[data-rich-count]");
  const uploader = ui.querySelector("[data-image-upload='body']");
  const componentLabels = ui.querySelector("#strategy-component-labels");
  const components = componentLabels ? JSON.parse(componentLabels.textContent) : null;
  const schema = makeSchema(field.dataset.richField !== "no-assets", components);
  const initialValue = input.value;
  const initialDoc = readDocument(schema, initialValue);
  const required = input.required;
  const openLink = setupLink(ui.querySelector("dialog[data-link-dialog]"), () => view);
  const commands = editorCommands(schema, openLink);
  let uploadSelection;
  let previewedDoc;
  let view;

  function refreshPreview() {
    const doc = view.state.doc;
    if (previewPane.hidden || doc === previewedDoc) return;
    const empty = !hasContent(doc);
    const fragment = empty ? null : previewDocument(schema, doc);
    if (fragment) [...fragment.children].forEach((node, index) => { node.dataset.previewBlockIndex = index; });
    if (renderStrategyPreview) {
      previewCopy.hidden = true;
      interactivePreview.hidden = empty;
      if (fragment) renderStrategyPreview(fragment);
    } else {
      previewCopy.replaceChildren();
      if (fragment) previewCopy.append(fragment);
      previewCopy.hidden = empty;
    }
    previewEmpty.hidden = !empty;
    previewedDoc = doc;
  }

  function updateToolbar() {
    const state = view.state;
    format.value = commands.mode(state);
    for (const button of buttons) {
      const [run, active] = commands.buttons[button.dataset.command];
      button.disabled = !run(state);
      if (active) button.setAttribute("aria-pressed", String(active(state)));
    }
    for (const button of tableButtons) button.disabled = !tableActions[button.dataset.tableAction](state);
    count.textContent = `${[...state.doc.textContent].length} 字符`;
  }

  function saveValue() {
    input.value = view.state.doc.eq(initialDoc) ? initialValue : writeDocument(schema, view.state.doc);
  }

  view = new EditorView(ui.querySelector("[data-rich-mount]"), {
    state: EditorState.create({ schema, doc: initialDoc, plugins: commands.plugins }),
    nodeViews: fields ? { strategy_component: componentView(components, fields) } : {},
    attributes: {
      class: "rich-text rich-surface", role: "textbox", "aria-labelledby": `${input.id}-label`,
      "aria-describedby": feedback.id, "aria-multiline": "true", "aria-required": String(required),
    },
    dispatchTransaction(tr) {
      if (uploadSelection) uploadSelection = uploadSelection.map(tr.mapping);
      view.updateState(view.state.apply(tr));
      if (tr.docChanged) {
        if (interactivePreview) reserveComponentHeights(view.dom, componentHeights);
        saveValue();
        refreshPreview();
        feedback.textContent = "";
        view.dom.removeAttribute("aria-invalid");
      }
      updateToolbar();
      if (tr.docChanged || tr.selectionSet) follower.follow(true);
    },
    transformPastedHTML: html => cleanHtml(html, Boolean(components)).innerHTML,
    handlePaste(_view, event) {
      const images = [...(event.clipboardData?.files || [])].filter(file => file.type.startsWith("image/"));
      if (!images.length) return false;
      if (uploader) uploader.dispatchEvent(new CustomEvent("recipe-image-paste", { bubbles: true, detail: images }));
      else {
        if (event.clipboardData.getData("text/plain")) return false;
        feedback.textContent = schema.nodes.image ? "请先把图片上传到文件库，再插入正文。" : "此正文栏支持粘贴文字和链接。";
      }
      return true;
    },
    handleDOMEvents: {
      click(_view, event) {
        // Links remain selectable in the editor without navigating away from the draft.
        if (event.target.closest("a")) event.preventDefault();
        return false;
      },
    },
  });

  setupContextMenu(view, commands);
  const follower = followPreview(view, previewPane.querySelector("[data-rich-preview-scroll]"));

  for (const button of buttons) {
    button.addEventListener("mousedown", event => event.preventDefault());
    button.addEventListener("click", () => {
      if (button.dataset.command !== "link") view.focus();
      commands.buttons[button.dataset.command][0](view.state, view.dispatch);
    });
  }
  for (const button of tableButtons) {
    button.addEventListener("mousedown", event => event.preventDefault());
    button.addEventListener("click", () => {
      view.focus();
      tableActions[button.dataset.tableAction](view.state, view.dispatch);
      button.closest("details").open = false;
    });
  }

  const mdDialog = ui.querySelector("[data-markdown-dialog]");
  const mdText = mdDialog.querySelector("textarea");
  const mdError = mdDialog.querySelector("[data-markdown-error]");
  ui.querySelector("[data-markdown-open]").addEventListener("click", () => {
    mdError.textContent = "";
    mdDialog.showModal();
    mdText.focus();
  });
  mdDialog.querySelector("[data-markdown-cancel]").addEventListener("click", () => mdDialog.close());
  mdDialog.querySelector("[data-markdown-insert]").addEventListener("click", () => {
    let doc;
    try {
      const html = renderMarkdown(mdText.value);
      doc = DOMParser.fromSchema(schema).parse(cleanHtml(html).content);
      if (!hasContent(doc)) throw new Error("请输入 Markdown 正文。");
    } catch (error) {
      mdError.textContent = error instanceof RangeError ? error.message : "请输入可导入的 Markdown 正文。";
      return;
    }
    const tr = closeHistory(view.state.tr.replaceSelection(new Slice(doc.content, 0, 0)));
    mdDialog.close();
    mdText.value = "";
    view.focus();
    view.dispatch(tr.scrollIntoView());
    view.dispatch(closeHistory(view.state.tr));
    feedback.textContent = "已插入 Markdown，可撤销。";
  });

  format.addEventListener("change", () => {
    const mode = format.value;
    view.focus();
    commands.modes[mode](view.state, view.dispatch);
    updateToolbar();
  });

  ui.querySelector("[data-load-writing-template]")?.addEventListener("click", () => {
    const doc = readDocument(schema, ui.querySelector("[data-writing-template]").innerHTML);
    const hasDraft = hasContent(view.state.doc);
    const end = view.state.doc.content.size;
    const from = hasDraft ? end : 0;
    const tr = closeHistory(view.state.tr.replaceWith(from, end, doc.content));
    tr.setSelection(Selection.near(tr.doc.resolve(from + 1)));
    view.focus();
    view.dispatch(tr.scrollIntoView());
    view.dispatch(closeHistory(view.state.tr));
    feedback.textContent = hasDraft ? "模板已添加到正文末尾。" : "模板已加载，可自由修改或删除小节。";
  });

  const componentPicker = ui.querySelector("[data-strategy-component-select]");
  ui.querySelector("[data-insert-strategy-component]")?.addEventListener("click", () => {
    const id = componentPicker.value;
    if (!id) {
      componentPicker.focus();
      return;
    }
    const type = schema.nodes.strategy_component;
    let present = false;
    view.state.doc.descendants(node => { if (node.type === type && node.attrs.id === id) present = true; });
    if (present) {
      feedback.textContent = "该组件已在正文中，可以拖动或剪切后移动。";
      return;
    }
    view.focus();
    view.dispatch(view.state.tr.replaceSelectionWith(type.create({ id })).scrollIntoView());
  });

  function insertAsset(asset, duringUpload = false) {
    const node = newAsset(schema, asset);
    if (!node) return;
    const { state } = view;
    const tr = state.tr;
    const selection = duringUpload && uploadSelection ? uploadSelection.resolve(state.doc) : state.selection;
    tr.setSelection(selection).replaceSelectionWith(node, false);
    const after = tr.selection.getBookmark();
    if (duringUpload && !selection.eq(state.selection)) {
      tr.setSelection(state.selection.map(tr.doc, tr.mapping));
    }
    view.dispatch(duringUpload ? tr : tr.scrollIntoView());
    if (duringUpload) uploadSelection = after;
    const files = input.form?.querySelector("select[name='files']");
    const attached = [...(files?.options || [])].find(option => option.value === asset.id);
    if (attached && !attached.selected) {
      attached.selected = true;
      files.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  const picker = ui.querySelector(".asset-select");
  ui.querySelector(".insert-button")?.addEventListener("click", () => {
    const option = picker.selectedOptions[0];
    if (!option?.value) {
      feedback.textContent = "请先选择文件。";
      (picker.closest(".recipe-select")?.querySelector(".facet-trigger") || picker).focus();
      return;
    }
    view.focus();
    insertAsset({ id: option.value, isImage: option.dataset.image === "yes", name: option.textContent });
  });
  uploader?.addEventListener("personalos-editor-upload-start", () => {
    uploadSelection = view.state.selection.getBookmark();
  });
  uploader?.addEventListener("personalos-editor-upload-end", () => { uploadSelection = null; });
  uploader?.addEventListener("personalos-editor-insert-asset", event => {
    insertAsset({ ...event.detail, isImage: true }, true);
  });

  input.addEventListener("personalos-editor-set-text", event => {
    const doc = textDocument(schema, event.detail);
    view.dispatch(view.state.tr.replaceWith(0, view.state.doc.content.size, doc.content));
  });
  input.form?.addEventListener("submit", event => {
    saveValue();
    if (required && !hasContent(view.state.doc)) {
      event.preventDefault();
      if (editPane.hidden) revealEditor();
      for (let container = field.closest("details"); container; container = container.parentElement.closest("details")) {
        container.open = true;
      }
      feedback.textContent = "此项为必填，请输入正文。";
      view.dom.setAttribute("aria-invalid", "true");
      view.focus();
    }
  });

  const label = field.querySelector("label");
  label.addEventListener("click", event => {
    event.preventDefault();
    if (!editPane.hidden) view.focus();
  });
  input.required = false;
  input.hidden = true;
  ui.hidden = false;
  const resizeToolbar = () => ui.style.setProperty("--editor-toolbar-height", `${toolbar.offsetHeight}px`);
  resizeToolbar();
  new ResizeObserver(resizeToolbar).observe(toolbar);
  updateToolbar();
  return mode => {
    editPane.hidden = toolbar.hidden = mode === "preview";
    previewPane.hidden = mode === "visual";
    refreshPreview();
    follower.setMode(mode);
  };
}

function setupEditorViews(form) {
  const controls = form.querySelector("[data-editor-views]");
  const buttons = [...controls.querySelectorAll("[data-editor-view]")];
  const modes = new Set(buttons.map(button => button.dataset.editorView));
  const preference = "personalos.editor.view";
  const editors = [];
  const sections = new Set();
  let expandedForPreview;
  function setMode(mode) {
    if (mode === "preview" && !expandedForPreview) {
      expandedForPreview = [...sections].filter(section => !section.open);
      expandedForPreview.forEach(section => { section.open = true; });
    } else if (mode !== "preview" && expandedForPreview) {
      expandedForPreview.forEach(section => { section.open = false; });
      expandedForPreview = undefined;
    }
    form.dataset.editorMode = mode;
    for (const editor of editors) editor(mode);
    for (const button of buttons) {
      button.setAttribute("aria-pressed", String(mode === button.dataset.editorView));
    }
  }
  for (const field of form.querySelectorAll("[data-rich-field]")) {
    try {
      const editor = enableEditor(field, () => setMode("visual"));
      if (editor) {
        editors.push(editor);
        const section = field.closest("details");
        if (section) sections.add(section);
      }
    } catch (error) {
      console.error("PersonalOS editor failed to initialize", error);
    }
  }
  if (!editors.length) return;
  let savedMode;
  try { savedMode = localStorage.getItem(preference); } catch { /* Storage may be disabled. */ }
  setMode(modes.has(savedMode) ? savedMode : "visual");
  for (const button of buttons) {
    button.addEventListener("click", () => {
      const mode = button.dataset.editorView;
      setMode(mode);
      try { localStorage.setItem(preference, mode); } catch { /* The current editor remains usable. */ }
    });
  }
  controls.hidden = false;
  const resizeModeBar = () => form.style.setProperty("--editor-mode-bar-height", `${controls.offsetHeight}px`);
  resizeModeBar();
  new ResizeObserver(resizeModeBar).observe(controls);
}

const editorForm = document.getElementById("entry-form");
if (editorForm?.querySelector("[data-editor-views]")) setupEditorViews(editorForm);
