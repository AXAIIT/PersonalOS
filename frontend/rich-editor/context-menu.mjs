import { Selection } from "prosemirror-state";

const blocks = [
  ["paragraph", "正文"], ["heading2", "二级标题"], ["heading3", "三级标题"],
  ["quote", "引用"], ["code", "代码块"],
];
const inline = [
  ["bold", "粗体"], ["italic", "斜体"], ["underline", "下划线"], ["inlineCode", "行内代码"],
  ["insertUnorderedList", "项目列表"], ["insertOrderedList", "编号列表"], ["link", "链接"],
];

export function setupContextMenu(view, commands) {
  if (!HTMLElement.prototype.showPopover) return;
  const menu = document.createElement("div");
  menu.className = "rich-context-menu";
  menu.setAttribute("popover", "auto");
  menu.setAttribute("role", "menu");
  menu.setAttribute("aria-label", "正文格式");
  const items = [];

  function addItem(label, command, active, role, opensDialog = false) {
    const button = document.createElement("button");
    button.type = "button";
    button.tabIndex = -1;
    button.textContent = label;
    button.setAttribute("role", role);
    if (opensDialog) button.setAttribute("aria-haspopup", "dialog");
    button.addEventListener("click", () => {
      menu.hidePopover();
      if (!opensDialog) view.focus();
      command(view.state, view.dispatch);
    });
    menu.append(button);
    items.push({ button, command, active });
  }
  for (const [key, label] of blocks) {
    addItem(label, commands.modes[key], state => commands.mode(state) === key, "menuitemradio");
  }
  const separator = document.createElement("div");
  separator.setAttribute("role", "separator");
  menu.append(separator);
  for (const [key, label] of inline) {
    const [command, active] = commands.buttons[key];
    addItem(label, command, key === "link" ? null : active, key === "link" ? "menuitem" : "menuitemcheckbox", key === "link");
  }
  document.body.append(menu);

  function open(x, y) {
    for (const { button, command, active } of items) {
      button.disabled = !command(view.state);
      if (active) button.setAttribute("aria-checked", String(active(view.state)));
    }
    menu.showPopover();
    const margin = 6;
    menu.style.left = `${Math.max(margin, Math.min(x, innerWidth - menu.offsetWidth - margin))}px`;
    menu.style.top = `${Math.max(margin, Math.min(y, innerHeight - menu.offsetHeight - margin))}px`;
    menu.querySelector("button:not(:disabled)")?.focus({ preventScroll: true });
  }

  function openAtCaret() {
    const point = view.coordsAtPos(view.state.selection.head);
    open(point.left, point.bottom);
  }
  view.dom.addEventListener("contextmenu", event => {
    if (event.target.closest("[data-strategy-component]")) return;
    event.preventDefault();
    if (!event.clientX && !event.clientY) return openAtCaret();
    const point = view.posAtCoords({ left: event.clientX, top: event.clientY });
    const { from, to } = view.state.selection;
    if (point && (point.pos < from || point.pos > to)) {
      view.dispatch(view.state.tr.setSelection(Selection.near(view.state.doc.resolve(point.pos))));
    }
    open(event.clientX, event.clientY);
  });
  view.dom.addEventListener("keydown", event => {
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
    const enabled = [...menu.querySelectorAll("button:not(:disabled)")];
    const current = enabled.indexOf(document.activeElement);
    const offset = event.key === "ArrowUp" ? -1 : 1;
    const next = event.key === "Home" ? 0 : event.key === "End" ? enabled.length - 1
      : (current + offset + enabled.length) % enabled.length;
    enabled[next]?.focus();
  });
}
