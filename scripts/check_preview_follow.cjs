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
  const page = await browser.newPage({ viewport: { width: 1280, height: 660 } });
  const errors = [];
  page.setDefaultTimeout(5000);
  page.on("pageerror", error => errors.push(error.message));
  await page.setContent(`<style>
    * { box-sizing:border-box; margin:0 }
    body { display:grid; grid-template-columns:1fr 1fr; padding-top:32px; align-items:start }
    .rich-ui { display:contents }
    .rich-toolbar { height:58px }
    .ProseMirror > * { height:45px }
    aside { position:sticky; top:0; height:350px; overflow-y:scroll; overflow-anchor:none }
    aside::-webkit-scrollbar { width:16px }
    aside::-webkit-scrollbar-thumb { background:#444 }
    iframe { display:block; border:1px solid; height:600px }
    @media(max-width:600px) { aside { position:static } }
  </style>
  <div class="rich-ui"><main data-rich-edit><div class="rich-toolbar"></div></main>
  <aside tabindex="0"><div data-rich-preview-copy></div>
    ${framed ? '<div data-strategy-preview-url><iframe></iframe></div>' : ""}
  </aside></div>`);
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
  // Give the left (page) and right (sticky pane) independent ranges like the
  // production screen. The second block represents a substantially taller chart.
  await page.addStyleTag({ content: `
    body { grid-template-rows: 900px; min-height: 1800px }
    main { min-height: 900px }
    .rich-toolbar { position: sticky; top: 0 }
    .ProseMirror > * { height:130px }
  ` });
  await settle();
  const getPosition = () => page.evaluate(() => {
    const iframe = document.querySelector("iframe");
    const target = (iframe?.contentDocument || document).querySelector("[data-preview-current]");
    const editor = document.querySelector(".ProseMirror");
    const i = Number(target?.dataset.previewBlockIndex);
    return {
      x: document.querySelector("aside").scrollTop,
      y: scrollY,
      i,
      top: Number.isInteger(i) ? editor.children[i].getBoundingClientRect().top : null,
      ruler: document.querySelector(".rich-toolbar").getBoundingClientRect().bottom + 12,
      anchor: document.activeElement === document.querySelector("aside"),
    };
  });
  // Right scroll via keyboard, including the last block when scrolled to End.
  await page.locator("aside").press("End");
  await page.waitForFunction(fr => (fr ? document.querySelector("iframe").contentDocument : document)
    .querySelector("[data-preview-current]")?.dataset.previewBlockIndex === "4", framed);
  const end = await getPosition();
  assert(end.y > 300 && Math.abs(end.top - end.ruler) <= 2, JSON.stringify(end));
  await settle();
  assert.deepEqual(await getPosition(), end);

  await page.locator("aside").press("Home");
  await page.waitForFunction(() => scrollY < 70);
  await settle();
  assert.equal((await getPosition()).i, 0);

  // Wheel over the right pane (above the tall chart) moves the editor; neither
  // the reverse follow nor a stale ProseMirror caret may move the pane again.
  const bounds = await page.locator("aside").boundingBox();
  await page.mouse.move(bounds.x + 30, bounds.y + 70);
  await page.mouse.wheel(0, 310);
  await page.waitForFunction(() => scrollY > 120);
  await settle();
  const right = await getPosition();
  assert.equal(right.x, 310);
  assert.equal(right.i, 1);
  assert(right.top < right.ruler && right.top + 130 > right.ruler, JSON.stringify(right));
  await settle();
  assert.deepEqual(await getPosition(), right);

  // Scroll back from the left without moving the caret.
  await page.mouse.move(120, 110);
  await page.mouse.wheel(0, 285);
  await page.waitForFunction(() => scrollY > 400);
  await settle();
  const left = await getPosition();
  assert.equal(left.i, 3);
  assert(left.x > right.x);
  await settle();
  assert.deepEqual(await getPosition(), left);
  // Native scrollbar drag also uses scroll events, not wheel or click hooks.
  await page.locator("aside").press("Home");
  await page.waitForFunction(() => document.querySelector("aside").scrollTop === 0);
  await settle();
  const bar = await page.locator("aside").boundingBox();
  const scrollbar = await page.locator("aside").evaluate(node => node.offsetWidth - node.clientWidth);
  assert(scrollbar > 0);
  await page.mouse.move(bar.x + bar.width - scrollbar / 2, bar.y + 30);
  await page.mouse.down();
  await page.mouse.move(bar.x + bar.width - scrollbar / 2, bar.y + 180, { steps: 6 });
  await page.mouse.up();
  await page.waitForFunction(() => scrollY > 100);
  await settle();
  const dragged = await getPosition();
  assert(dragged.x > 100);
  await settle();
  assert.deepEqual(await getPosition(), dragged);
  await page.setViewportSize({ width: 390, height: 844 });
  await settle();
  assert.equal(await page.locator("aside").evaluate(node => node.style.paddingBlockEnd), "");
  assert.deepEqual(errors, []);
  await page.close();
}

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.PERSONALOS_CHROME,
    ignoreDefaultArgs: ["--hide-scrollbars"] });
  try {
    await check(browser, false);
    await check(browser, true);
    console.log("Preview alignment passed: copy + iframe, component, repeated text, heading, end, reflow, two-way wheel, keyboard and scrollbar, no feedback, narrow mode");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
