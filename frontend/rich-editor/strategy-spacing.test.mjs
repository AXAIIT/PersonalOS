import test from "node:test";
import assert from "node:assert/strict";

import { reserveComponentHeights, widgetHeights } from "./strategy-spacing.mjs";

const wrapper = (id, height) => ({
  dataset: { previewComponentId: id },
  getBoundingClientRect: () => ({ height }),
});

function card(id) {
  const values = new Map();
  return {
    dataset: { strategyComponent: id },
    style: {
      getPropertyValue: name => values.get(name) || "",
      setProperty: (name, value) => values.set(name, value),
      removeProperty: name => values.delete(name),
    },
  };
}

test("measured widget heights follow exact component IDs instead of text order", () => {
  assert.deepEqual([...widgetHeights([wrapper("fi-sequence", 720.25), wrapper("fi-calculator", 470),
    wrapper("pending", 0), wrapper("invalid", NaN)])], [["fi-sequence", 720.25], ["fi-calculator", 470]]);
});

test("update, reorder and remove geometry without changing the editable document", () => {
  const calc = card("fi-calculator"), sequence = card("fi-sequence"), duplicate = card("fi-calculator");
  const editor = { querySelectorAll: () => [calc, duplicate, sequence] };
  const size = node => node.style.getPropertyValue("--strategy-component-height");
  reserveComponentHeights(editor, new Map([["fi-sequence", 481], ["fi-calculator", 913]]));
  assert.deepEqual([size(calc), size(sequence), size(duplicate)], ["913px", "481px", ""]);
  reserveComponentHeights(editor, new Map([["fi-calculator", 818.5]]));
  assert.deepEqual([size(calc), size(sequence), size(duplicate)], ["818.5px", "", ""]);
  reserveComponentHeights(editor, new Map());
  assert.equal(size(calc), "");
});
