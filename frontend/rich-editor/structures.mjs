import { Plugin, Selection } from "prosemirror-state";
import { Decoration, DecorationSet } from "prosemirror-view";
import { wrapInList } from "prosemirror-schema-list";
import {
  addColumnAfter, addRowAfter, deleteColumn, deleteRow, deleteTable, goToNextCell,
} from "prosemirror-tables";

export function currentItem(state) {
  const { $from } = state.selection;
  for (let depth = $from.depth; depth > 0; depth--) {
    const node = $from.node(depth);
    if (node.type.name === "list_item") return { node, pos: $from.before(depth) };
  }
  return null;
}

export function toggleTask(state, dispatch) {
  const item = currentItem(state);
  if (item) {
    if (state.selection.empty && dispatch) dispatch(state.tr.setNodeMarkup(item.pos, null, {
      ...item.node.attrs, checked: item.node.attrs.checked === null ? false : null,
    }));
    return state.selection.empty;
  }
  return wrapInList(state.schema.nodes.bullet_list)(state, dispatch && (tr => {
    const next = currentItem(tr);
    if (next) tr.setNodeMarkup(next.pos, null, { checked: false });
    dispatch(tr);
  }));
}

export function toggleChecked(state, dispatch) {
  const item = currentItem(state);
  if (!item || item.node.attrs.checked === null) return false;
  dispatch?.(state.tr.setNodeMarkup(item.pos, null, {...item.node.attrs, checked: !item.node.attrs.checked}));
  return true;
}

export function insertTable(state, dispatch) {
  const { $from } = state.selection;
  for (let depth = $from.depth; depth > 0; depth--) {
    if ($from.node(depth).type.spec.tableRole) return false;
  }
  if (!dispatch) return true;
  const { table, table_row, table_cell, table_header, paragraph } = state.schema.nodes;
  const row = type => table_row.create(null, Array.from({length: 3},
    () => type.create(null, paragraph.create())));
  const tr = state.tr.replaceSelectionWith(table.create(null, [row(table_header), row(table_cell), row(table_cell)]));
  // Start in the first header rather than leaving the caret after the table.
  let first;
  tr.doc.nodesBetween(tr.mapping.map(state.selection.from, -1), tr.mapping.map(state.selection.to), (node, pos) => {
    if (first == null && node.type === table_header) first = pos + 2;
  });
  if (first != null) tr.setSelection(Selection.near(tr.doc.resolve(first)));
  dispatch(tr.scrollIntoView());
  return true;
}

export const tableActions = { insert: insertTable, addRow: addRowAfter, addColumn: addColumnAfter,
  removeRow: deleteRow, removeColumn: deleteColumn, removeTable: deleteTable };
export const tableKeymap = { Tab: goToNextCell(1), "Shift-Tab": goToNextCell(-1) };

export function taskControls() {
  return new Plugin({ props: {
    decorations(state) {
      const widgets = [];
      state.doc.descendants((node, pos) => {
        if (node.type.name !== "list_item" || node.attrs.checked == null) return;
        const checked = node.attrs.checked;
        widgets.push(Decoration.widget(pos + 1, (view, getPos) => {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "rich-task-control";
          button.textContent = checked ? "☑" : "☐";
          button.setAttribute("aria-label", checked ? "标为未完成" : "标为已完成");
          button.setAttribute("aria-pressed", String(checked));
          button.addEventListener("mousedown", event => event.preventDefault());
          button.addEventListener("click", () => {
            const at = getPos();
            if (at == null) return;
            const item = view.state.doc.nodeAt(at - 1);
            if (item?.type.name !== "list_item" || item.attrs.checked == null) return;
            view.dispatch(view.state.tr.setNodeMarkup(at - 1, null, {
              ...item.attrs, checked: !item.attrs.checked,
            }));
          });
          return button;
        }, { side: -1, key: `task-${pos}-${checked}`, stopEvent: () => true, ignoreSelection: true }));
      });
      return DecorationSet.create(state.doc, widgets);
    },
  } });
}
