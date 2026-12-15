import { Selection } from "prosemirror-state";
import { deleteCellSelection, isInTable } from "prosemirror-tables";
import { tableActions } from "./structures.mjs";

const blocks = [
  ["paragraph", "正文"], ["heading2", "二级标题"], ["heading3", "三级标题"],
  ["quote", "引用"], ["code", "代码块"],
];
const inline = [
  ["bold", "粗体"], ["italic", "斜体"], ["underline", "下划线"], ["strike", "删除线"],
  ["inlineCode", "行内代码"], ["link", "链接"],
];
const lists = [
  ["insertUnorderedList", "项目列表"], ["insertOrderedList", "编号列表"], ["task", "任务列表"],
];
const table = [
  ["addRow", "在下方插入行"], ["addColumn", "在右侧插入列"], ["removeRow", "删除所选行"], ["removeColumn", "删除所选列"],
];
const clipboardActions = [["cut", "剪切", "X"], ["copy", "复制", "C"], ["paste", "粘贴", "V"]];

function nativeControl(target) {
  return target instanceof Element && target.closest(
    "input, textarea, select, button, [contenteditable=false], [data-strategy-component]");
}

export function setupContextMenu(view, commands) {
  if (!HTMLElement.prototype.showPopover) return;
  const menu = document.createElement("div");
  menu.className = "rich-context-menu";
  menu.setAttribute("popover", "auto");
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", "正文操作");
  const feedback = view.dom.closest("[data-rich-edit]").querySelector("[data-rich-feedback]");
  const items = [];
  const groups = [];

  const modifier = /Mac|iPad|iPhone/.test(navigator.userAgentData?.platform || navigator.platform) ? "⌘" : "Ctrl+";
  function announce(message) {
    if (feedback) feedback.textContent = message;
  }

  function unchanged(before) {
    const current = view.state;
    return view.hasFocus() && current.doc === before.doc && current.selection.eq(before.selection);
  }

  async function clipboard(action, before, key) {
    const api = navigator.clipboard;
    try {
      if (action === "paste") {
        let html = "", text = "";
        if (api?.read) {
          const entries = await api.read();
          const rich = entries.find(entry => entry.types.includes("text/html"));
          const plain = entries.find(entry => entry.types.includes("text/plain"));
          if (rich) html = await (await rich.getType("text/html")).text();
          if (plain) text = await (await plain.getType("text/plain")).text();
        } else if (api?.readText) {
          text = await api.readText();
        }
        if (!unchanged(before)) {
          announce("光标位置已变化，未粘贴，请重新操作。");
          return;
        }
        // Use the editor's normal sanitizer and paste rules. Image-only paste
        // needs the real clipboard event so it reaches the existing uploader.
        if ((html && !before.selection.$from.parent.type.spec.code && view.pasteHTML(html)) ||
            (text && view.pasteText(text))) return;
      } else {
        let written = false;
        if (api?.write && typeof ClipboardItem === "function") {
          try {
            const { dom, text } = view.serializeForClipboard(before.selection.content());
            await api.write([new ClipboardItem({
              "text/html": new Blob([dom.innerHTML], { type: "text/html" }),
              "text/plain": new Blob([text], { type: "text/plain" }),
            })]);
            written = true;
          } catch { /* The native copy shortcut may still be allowed. */ }
        }
        if (!written && unchanged(before)) {
          // Degrade to the browser's native copy event, not an unconditional cut.
          written = document.execCommand("copy");
        }
        if (written) {
          if (action === "cut") {
            if (!unchanged(before)) {
              announce("选择已变化，只复制了原内容，没有删除文字。");
              return;
            }
            // Cell selections must clear those cells, not remove their table structure.
            if (!deleteCellSelection(view.state, view.dispatch)) {
              view.dispatch(view.state.tr.deleteSelection().setMeta("uiEvent", "cut").scrollIntoView());
            }
          } else {
            announce("已复制。");
          }
          return;
        }
      }
    } catch { /* A denied clipboard request must not change the draft. */ }
    const verb = clipboardActions.find(([name]) => name === action)[1];
    announce(`无法从菜单${verb}，请按 ${modifier}${key}，或按住 Shift 右键使用浏览器菜单。`);
  }

  function addGroup(visible = () => true) {
    const separator = document.createElement("div");
    separator.setAttribute("role", "separator");
    menu.append(separator);
    const group = { entries: [], separator, visible };
    groups.push(group);
    return group;
  }

  function addItem(group, label, command, available, { checked, role = "menuitem", link = false, shortcut } = {}) {
    const button = document.createElement("button");
    button.type = "button";
    button.tabIndex = -1;
    button.setAttribute("role", role);
    const title = document.createElement("span");
    title.textContent = label;
    button.append(title);
    if (link) button.setAttribute("aria-haspopup", "dialog");
    if (shortcut) {
      const hint = document.createElement("kbd");
      hint.setAttribute("aria-hidden", "true");
      hint.textContent = `${modifier}${shortcut}`;
      button.append(hint);
    }
    button.addEventListener("click", () => {
      menu.hidePopover();
      view.focus();
      command(view.state);
    });
    menu.append(button);
    const item = { button, title, available, checked, link };
    group.entries.push(item);
    items.push(item);
  }

  const editing = addGroup();
  for (const [key, label, shortcut] of clipboardActions) {
    addItem(editing, label, state => clipboard(key, state, shortcut),
      state => key === "paste" || !state.selection.empty, { shortcut });
  }
  function addMark(group, key, label) {
    const [command, checked] = commands.buttons[key];
    addItem(group, label, state => command(state, view.dispatch), command,
      key === "link" ? { link: true } : { role: "menuitemcheckbox", checked });
  }
  const formatting = addGroup();
  for (const [key, label] of inline) addMark(formatting, key, label);

  const paragraph = addGroup(state => !isInTable(state));
  for (const [key, label] of blocks) {
    const command = commands.modes[key];
    addItem(paragraph, label, state => command(state, view.dispatch), command,
      { role: "menuitemradio", checked: state => commands.mode(state) === key });
  }
  const listing = addGroup(state => !isInTable(state));
  for (const [key, label] of lists) addMark(listing, key, label);

  const checked = addGroup(commands.buttons.taskCheck[0]);
  addMark(checked, "taskCheck", "已完成");

  const cells = addGroup(isInTable);
  for (const [key, label] of table) {
    const command = tableActions[key];
    addItem(cells, label, state => command(state, view.dispatch), command);
  }
  document.body.append(menu);

  const enabled = () => items.map(item => item.button).filter(button => !button.hidden && !button.disabled);

  function open(x, y) {
    const state = view.state;
    let first = true;
    for (const { entries, separator, visible } of groups) {
      const show = visible(state);
      separator.hidden = first || !show;
      if (show) first = false;
      for (const { button, title, available, checked, link } of entries) {
        button.hidden = !show;
        button.disabled = !show || !available(state);
        if (checked) button.setAttribute("aria-checked", String(checked(state)));
        if (link) title.textContent = commands.buttons.link[1](state) ? "编辑链接" : "插入链接";
      }
    }
    if (!menu.matches(":popover-open")) menu.showPopover();
    const margin = 6;
    menu.style.left = `${Math.max(margin, Math.min(x, innerWidth - menu.offsetWidth - margin))}px`;
    menu.style.top = `${Math.max(margin, Math.min(y, innerHeight - menu.offsetHeight - margin))}px`;
    menu.scrollTop = 0;
    enabled()[0]?.focus({ preventScroll: true });
  }

  function openAtCaret() {
    const point = view.coordsAtPos(view.state.selection.head);
    open(point.left, point.bottom);
  }
  view.dom.addEventListener("contextmenu", event => {
    // The native menu stays available on inputs and components and via Shift+right-click.
    if (event.defaultPrevented || event.shiftKey || nativeControl(event.target)) return;
    event.preventDefault();
    if (!event.clientX && !event.clientY) return openAtCaret();
    const point = view.posAtCoords({ left: event.clientX, top: event.clientY });
    if (point && !view.state.selection.ranges.some(({ $from, $to }) =>
      point.pos >= $from.pos && point.pos <= $to.pos)) {
      view.dispatch(view.state.tr.setSelection(Selection.near(view.state.doc.resolve(point.pos))));
    }
    open(event.clientX, event.clientY);
  });
  view.dom.addEventListener("keydown", event => {
    if (nativeControl(event.target) || event.defaultPrevented) return;
    if (event.key === "ContextMenu" || (event.shiftKey && event.key === "F10")) {
      event.preventDefault();
      openAtCaret();
    }
  });

  menu.addEventListener("keydown", event => {
    if (event.key === "Escape" || event.key === "Tab") {
      if (event.key === "Escape") event.preventDefault();
      menu.hidePopover();
      view.focus();
      return;
    }
    if (!["ArrowDown", "ArrowUp", "Home", "End"].includes(event.key)) return;
    event.preventDefault();
    const buttons = enabled();
    const current = buttons.indexOf(document.activeElement);
    const offset = event.key === "ArrowUp" ? -1 : 1;
    const next = event.key === "Home" ? 0 : event.key === "End" ? buttons.length - 1
      : (current + offset + buttons.length) % buttons.length;
    buttons[next]?.focus();
  });
}
