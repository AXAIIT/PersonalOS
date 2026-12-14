import { TextSelection } from "prosemirror-state";
import { safeLink } from "./schema.mjs";

function linkSelection(state) {
  const { from, to, empty, $from } = state.selection;
  const type = state.schema.marks.link;
  if (!$from.parent.inlineContent || !$from.sameParent(state.doc.resolve(to))) return null;
  if (!empty) {
    let mark = type.isInSet($from.nodeAfter?.marks || []);
    state.doc.nodesBetween(from, to, node => {
      if (node.isInline && mark && !mark.isInSet(node.marks)) mark = undefined;
    });
    return { from, to, mark };
  }
  const parent = $from.parent;
  const index = $from.index();
  let start = index;
  if (!type.isInSet(parent.maybeChild(index)?.marks || [])) start--;
  const mark = type.isInSet(parent.maybeChild(start)?.marks || []);
  if (!mark) return { from, to, mark };
  let end = start + 1;
  while (start > 0 && mark.isInSet(parent.child(start - 1).marks)) start--;
  while (end < parent.childCount && mark.isInSet(parent.child(end).marks)) end++;
  return { from: $from.posAtIndex(start), to: $from.posAtIndex(end), mark };
}

export function setupLink(dialog, getView) {
  const url = dialog.querySelector("[data-link-url]");
  const label = dialog.querySelector("[data-link-label]");
  const error = dialog.querySelector("[data-link-error]");
  const remove = dialog.querySelector("[data-link-remove]");
  let range;
  let previousLabel;

  function open(state, dispatch) {
    if (!state.selection.$from.parent.type.allowsMarkType(state.schema.marks.link)) return false;
    const selection = linkSelection(state);
    if (!selection) return false;
    if (!dispatch) return true;
    range = selection;
    previousLabel = state.doc.textBetween(range.from, range.to);
    url.value = range.mark?.attrs.href || "";
    label.value = previousLabel;
    error.textContent = "";
    url.removeAttribute("aria-invalid");
    remove.hidden = !state.doc.rangeHasMark(range.from, range.to, state.schema.marks.link);
    dialog.showModal();
    url.focus();
    return true;
  }

  function apply() {
    const allowStrategyAnchor = Boolean(getView().state.schema.nodes.strategy_component);
    const href = safeLink(url.value.trim(), allowStrategyAnchor);
    if (!href) {
      url.setAttribute("aria-invalid", "true");
      error.textContent = allowStrategyAnchor
        ? "请输入 HTTP/HTTPS 网址或有效的文章章节锚点。"
        : "请输入以 https:// 或 http:// 开头的完整网址。";
      url.focus();
      return;
    }
    const view = getView();
    const { state } = view;
    const mark = state.schema.marks.link.create({ href });
    const { from, to } = range;
    const title = label.value.trim() || previousLabel || href;
    const tr = state.tr;
    if (from === to || title !== previousLabel) {
      tr.replaceWith(from, to, state.schema.text(title, [mark]));
    } else {
      tr.removeMark(from, to, state.schema.marks.link).addMark(from, to, mark);
    }
    tr.setSelection(TextSelection.create(tr.doc, tr.mapping.map(to)));
    view.dispatch(tr.scrollIntoView());
    dialog.close();
  }

  dialog.querySelector("[data-link-apply]").addEventListener("click", apply);
  dialog.querySelector("[data-link-cancel]").addEventListener("click", () => dialog.close());
  remove.addEventListener("click", () => {
    const view = getView();
    view.dispatch(view.state.tr.removeMark(range.from, range.to, view.state.schema.marks.link));
    dialog.close();
  });
  dialog.addEventListener("keydown", event => {
    if (event.key === "Enter" && event.target.matches("input")) {
      event.preventDefault();
      apply();
    }
  });
  dialog.addEventListener("close", () => getView().focus());
  return open;
}
