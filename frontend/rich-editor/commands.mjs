import { baseKeymap, chainCommands, exitCode, lift, setBlockType, toggleMark, wrapIn } from "prosemirror-commands";
import { history, redo, undo } from "prosemirror-history";
import { inputRules, textblockTypeInputRule, wrappingInputRule } from "prosemirror-inputrules";
import { keymap } from "prosemirror-keymap";
import { liftListItem, sinkListItem, splitListItem, wrapInList } from "prosemirror-schema-list";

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
  const { strong, em, underline, code } = schema.marks;
  const { paragraph, heading, blockquote, code_block, list_item, bullet_list, ordered_list, hard_break } = schema.nodes;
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
    quote: wrapIn(blockquote),
    code: setBlockType(code_block),
  };
  const buttons = {
    bold: [toggleMark(strong), state => marked(state, strong)],
    italic: [toggleMark(em), state => marked(state, em)],
    underline: [toggleMark(underline), state => marked(state, underline)],
    inlineCode: [toggleMark(code), state => marked(state, code)],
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
      textblockTypeInputRule(/^##\s$/, heading, { level: 2 }),
      textblockTypeInputRule(/^###\s$/, heading, { level: 3 }),
      textblockTypeInputRule(/^```$/, code_block),
    ] }),
    keymap({
      "Mod-b": buttons.bold[0], "Mod-i": buttons.italic[0], "Mod-u": buttons.underline[0],
      "Mod-k": openLink, "Mod-z": undo, "Shift-Mod-z": redo, "Mod-y": redo,
      "Shift-Enter": shiftEnter, Enter: splitListItem(list_item),
      "Mod-]": sinkListItem(list_item), "Mod-[": liftListItem(list_item),
    }),
    keymap(baseKeymap),
  ];
  function mode(state) {
    const node = state.selection.$from.parent;
    if (node.type === heading) return `heading${node.attrs.level}`;
    if (node.type === code_block) return "code";
    return inside(state, blockquote) ? "quote" : "paragraph";
  }
  return { buttons, modes, mode, plugins };
}
