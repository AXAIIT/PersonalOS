import { baseKeymap, chainCommands, exitCode, lift, setBlockType, toggleMark, wrapIn } from "prosemirror-commands";
import { history, redo, undo } from "prosemirror-history";
import { InputRule, inputRules, textblockTypeInputRule, wrappingInputRule } from "prosemirror-inputrules";
import { keymap } from "prosemirror-keymap";
import { liftListItem, sinkListItem, splitListItem, wrapInList } from "prosemirror-schema-list";
import { tableEditing } from "prosemirror-tables";
import { currentItem, tableKeymap, taskControls, toggleChecked, toggleTask } from "./structures.mjs";
import { codeLanguage } from "./markdown.mjs";

function inside(state, type) {
  const { $from } = state.selection;
  for (let depth = $from.depth; depth > 0; depth--) {
    if ($from.node(depth).type === type) return true;
  }
  return false;
}

function marked(state, type) {
  const { $from, from, to, empty } = state.selection;
  return empty ? Boolean(type.isInSet(state.storedMarks || $from.marks())) : state.doc.rangeHasMark(from, to, type);
}

export function editorCommands(schema, openLink) {
  const { strong, em, underline, code, strike } = schema.marks;
  const { paragraph, heading, blockquote, code_block, list_item, bullet_list, ordered_list, hard_break, horizontal_rule } = schema.nodes;
  const list = type => (state, dispatch) => inside(state, type)
    ? liftListItem(list_item)(state, dispatch)
    : wrapInList(type)(state, dispatch);
  const modes = {
    paragraph(state, dispatch) {
      if (inside(state, blockquote)) return lift(state, dispatch);
      return setBlockType(paragraph)(state, dispatch);
    },
    heading2: setBlockType(heading, { level: 2 }),
    heading3: setBlockType(heading, { level: 3 }),
    heading4: setBlockType(heading, { level: 4 }),
    heading5: setBlockType(heading, { level: 5 }),
    heading6: setBlockType(heading, { level: 6 }),
    quote: wrapIn(blockquote),
    code: setBlockType(code_block),
  };
  const buttons = {
    bold: [toggleMark(strong), state => marked(state, strong)],
    italic: [toggleMark(em), state => marked(state, em)],
    underline: [toggleMark(underline), state => marked(state, underline)],
    inlineCode: [toggleMark(code), state => marked(state, code)],
    strike: [toggleMark(strike), state => marked(state, strike)],
    task: [toggleTask, state => currentItem(state)?.node.attrs.checked != null],
    taskCheck: [toggleChecked, state => currentItem(state)?.node.attrs.checked === true],
    divider: [(state, dispatch) => {
      if (state.selection.$from.parent.type.spec.code || inside(state, schema.nodes.table)) return false;
      dispatch?.(state.tr.replaceSelectionWith(horizontal_rule.create()).scrollIntoView());
      return true;
    }],
    insertUnorderedList: [list(bullet_list), state => inside(state, bullet_list)],
    insertOrderedList: [list(ordered_list), state => inside(state, ordered_list)],
    link: [openLink, state => marked(state, schema.marks.link)],
    undo: [undo], redo: [redo],
  };
  const shiftEnter = chainCommands(exitCode, (state, dispatch) => {
    dispatch?.(state.tr.replaceSelectionWith(hard_break.create()).scrollIntoView());
    return true;
  });
  const plugins = [
    history(),
    inputRules({ rules: [
      wrappingInputRule(/^\s*>\s$/, blockquote),
      wrappingInputRule(/^\s*[-+*]\s$/, bullet_list),
      wrappingInputRule(/^(\d{1,7})\.\s$/, ordered_list, match => ({ order: Math.min(Number(match[1]), 1000000) || 1 }),
        (match, node) => node.childCount + node.attrs.order === Number(match[1])),
      textblockTypeInputRule(/^(#{1,6})\s$/, heading, match => ({ level: Math.max(2, match[1].length) })),
      textblockTypeInputRule(/^```([a-z0-9_+-]{0,32}) $/i, code_block, match => ({ language: codeLanguage(match[1]) })),
      new InputRule(/~~([^~]+)~~$/, (state, match, start, end) =>
        state.tr.replaceWith(start, end, schema.text(match[1], [strike.create()]))),
    ] }),
    keymap({
      "Mod-b": buttons.bold[0], "Mod-i": buttons.italic[0], "Mod-u": buttons.underline[0],
      "Mod-k": openLink, "Mod-z": undo, "Shift-Mod-z": redo, "Mod-y": redo,
      "Shift-Enter": shiftEnter, Enter: (state, dispatch, view) => {
        const checked = currentItem(state)?.node.attrs.checked;
        return splitListItem(list_item, checked != null ? { checked: false } : undefined)(state, dispatch, view);
      },
      "Mod-Shift-x": buttons.strike[0], "Mod-Shift-Enter": toggleChecked,
      "Mod-]": sinkListItem(list_item), "Mod-[": liftListItem(list_item),
    }),
    keymap(tableKeymap), keymap(baseKeymap), taskControls(), tableEditing(),
  ];
  function mode(state) {
    const node = state.selection.$from.parent;
    if (node.type === heading) return `heading${node.attrs.level}`;
    if (node.type === code_block) return "code";
    return inside(state, blockquote) ? "quote" : "paragraph";
  }
  return { buttons, modes, mode, plugins };
}
