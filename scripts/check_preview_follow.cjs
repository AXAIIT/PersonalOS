// Optional browser check: npm ci --prefix frontend/rich-editor; provide Playwright
// via NODE_PATH and (optionally) PERSONALOS_CHROME, then node scripts/check_preview_follow.cjs.
const assert = require("node:assert/strict");
const path = require("node:path");
const { chromium } = require("playwright");
const editor = path.resolve(__dirname, "../frontend/rich-editor");
const esbuild = require(require.resolve("esbuild", { paths: [editor] }));

// Exercise the real ProseMirror selections, with independent and deliberately
// different heights for the placeholder and the interactive preview.
const { outputFiles } = esbuild.buildSync({
  bundle: true, write: false,
  stdin: { resolveDir: editor, contents: `
    import { EditorView } from "prosemirror-view";
    import { EditorState, NodeSelection, TextSelection } from "prosemirror-state";
    import { makeSchema } from "./schema.mjs";
    import { followPreview } from "./preview-follow.mjs";
    const schema = makeSchema(false, { demo: "组件" });
    const para = schema.node("paragraph", null, schema.text("重复正文"));
    const chart = schema.node("strategy_component", { id: "demo" });
    const title = schema.node("heading", { level: 2 }, schema.text("参考资料"));
    const doc = schema.node("doc", null, [para, chart, para, title, para]);
    const view = new EditorView(document.querySelector("main"), { state: EditorState.create({ doc }) });
    const follow = followPreview(view, document.querySelector("aside"));
    follow.setMode("split");
    window.selectBlock = index => {
      const start = doc.content.cutByIndex(0, index).size;
      const selection = index === 1 ? NodeSelection.create(doc, start) : TextSelection.create(doc, start + 1);
      view.focus();
      view.dispatch(view.state.tr.setSelection(selection));
      follow.follow(true);
    };
  ` },
});

async function check(browser, framed) {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.setContent(`<style>
    * { box-sizing:border-box; margin:0 }
    body { display:grid; grid-template-columns:1fr 1fr; padding-top:32px; align-items:start }
    .rich-toolbar { height:58px }
    .ProseMirror > * { height:45px }
    aside { position:sticky; top:0; height:350px; overflow:auto; overflow-anchor:none }
    iframe { display:block; border:1px solid; height:600px }
    @media(max-width:600px) { aside { position:static } }
  </style>
  <main data-rich-edit><div class="rich-toolbar"></div></main>
  <aside tabindex="0"><div data-rich-preview-copy></div>
    ${framed ? '<div data-strategy-preview-url><iframe></iframe></div>' : ""}
  </aside>`);
  await page.evaluate(() => {
    const iframe = document.querySelector("iframe");
    const host = iframe?.contentDocument.body || document.querySelector("[data-rich-preview-copy]");
    for (const [index, text] of ["重复正文", "组件", "重复正文", "参考资料", "重复正文"].entries()) {
      const block = host.ownerDocument.createElement("div");
      block.dataset.previewBlockIndex = index;
      block.textContent = text;
      block.style.height = index === 1 ? "360px" : "45px";
      host.append(block);
    }
  });
  await page.addScriptTag({ content: outputFiles[0].text });
  const settle = () => page.evaluate(() => new Promise(resolve =>
    requestAnimationFrame(() => requestAnimationFrame(() => requestAnimationFrame(() => resolve())))));
  async function aligned(index) {
    await settle();
    const result = await page.evaluate(i => {
      const frame = document.querySelector("iframe");
      const target = (frame?.contentDocument || document).querySelector("[data-preview-current]");
      const source = document.querySelector(".ProseMirror").children[i];
      return { index: target?.dataset.previewBlockIndex, delta: target?.getBoundingClientRect().top +
        (frame ? frame.getBoundingClientRect().top + frame.clientTop : 0) - source.getBoundingClientRect().top };
    }, index);
    assert.equal(result.index, String(index));
    assert(Math.abs(result.delta) <= 1, JSON.stringify(result));
  }
  for (const index of [0, 1, 2, 3, 4]) {
    await page.evaluate(i => window.selectBlock(i), index);
    await aligned(index);
  }
  await page.evaluate(() => {
    const frame = document.querySelector("iframe");
    (frame?.contentDocument || document).querySelector('[data-preview-block-index="1"]').style.height = "550px";
    if (frame) frame.style.height = "790px";
  });
  await aligned(4);
  await page.locator("aside").focus();
  await page.locator("aside").evaluate(node => { node.scrollTop = 20; });
  await settle();
  assert.equal(await page.locator("aside").evaluate(node => node.scrollTop), 20);
  await page.setViewportSize({ width: 390, height: 844 });
  await settle();
  assert.equal(await page.locator("aside").evaluate(node => node.style.paddingBlockEnd), "");
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PERSONALOS_CHROME });
  try {
    await check(browser, false);
    await check(browser, true);
    console.log("Preview alignment passed: copy + iframe, component, repeated text, heading, end, reflow, manual scroll, narrow mode");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
