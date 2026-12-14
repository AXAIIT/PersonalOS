// Usage: node scripts/check_papers_ui.cjs <test-url> <test-login-file> <screenshot-directory>
const assert = require("node:assert/strict");
const {spawn} = require("node:child_process");
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");

const [url, loginFile, output] = process.argv.slice(2);
const origin = new URL(url);
assert.equal(origin.hostname, "127.0.0.1");
assert.ok(loginFile && output);
const chromePath = process.env.PERSONALOS_CHROME || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const pause = (ms) => new Promise(resolve => setTimeout(resolve, ms));

async function waitFor(check, label, timeout = 10000) {
  const end = Date.now() + timeout;
  while (Date.now() < end) {
    const result = await check();
    if (result) return result;
    await pause(125);
  }
  throw new Error("检查超时：" + label);
}

async function main() {
  const health = await (await fetch(new URL("/health/", origin))).json();
  assert.equal(health.profile, "test");
  const password = fs.readFileSync(loginFile, "utf8").match(/初始密码：(\S+)/u)?.[1];
  assert.ok(password, "缺少隔离测试版账号文件");
  fs.mkdirSync(output, {recursive: true});
  const profile = fs.mkdtempSync(path.join(os.tmpdir(), "personalos-papers-cdp-"));
  const chrome = spawn(chromePath, ["--headless=new", "--disable-gpu", "--disable-background-networking",
    "--remote-debugging-port=0", "--user-data-dir=" + profile, "about:blank"], {windowsHide: true, stdio: "ignore"});
  let socket;
  try {
    const port = await waitFor(() => {
      const file = path.join(profile, "DevToolsActivePort");
      return fs.existsSync(file) && Number(fs.readFileSync(file, "utf8").split("\n")[0]);
    }, "Chrome 调试端口");
    const targets = await (await fetch("http://127.0.0.1:" + port + "/json/list")).json();
    socket = new WebSocket(targets.find(target => target.type === "page").webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, {once: true});
      socket.addEventListener("error", reject, {once: true});
    });
    let next = 0;
    const pending = new Map();
    const errors = [];
    socket.addEventListener("message", ({data}) => {
      const message = JSON.parse(data);
      if (message.method === "Runtime.exceptionThrown") errors.push(message.params.exceptionDetails);
      if (message.method === "Page.javascriptDialogOpening") cdp("Page.handleJavaScriptDialog", {accept: true});
      if (!pending.has(message.id)) return;
      const {resolve, reject} = pending.get(message.id);
      pending.delete(message.id);
      if (message.error) reject(new Error(message.error.message));
      else resolve(message.result);
    });
    function cdp(method, params = {}) {
      return new Promise((resolve, reject) => {
        const id = ++next;
        pending.set(id, {resolve, reject});
        socket.send(JSON.stringify({id, method, params}));
      });
    }
    async function run(expression) {
      const result = await cdp("Runtime.evaluate", {expression, returnByValue: true, awaitPromise: true});
      if (result.exceptionDetails) throw new Error(result.exceptionDetails.exception?.description || result.exceptionDetails.text);
      return result.result.value;
    }
    const select = (selector) => "document.querySelector(" + JSON.stringify(selector) + ")";
    const click = selector => run(select(selector) + ".click()");
    const set = (selector, value) => run(select(selector) + ".value=" + JSON.stringify(value));
    const key = (selector, value) => run(select(selector) + ".dispatchEvent(new KeyboardEvent('keydown',{bubbles:true,cancelable:true,key:" + JSON.stringify(value) + "}))");
    const navigate = async (route) => {
      await cdp("Page.navigate", {url: new URL(route, origin).href});
      await waitFor(() => run("document.readyState==='complete' && location.pathname+location.search===" + JSON.stringify(route)), route);
    };
    const waitSelector = selector => waitFor(() => run("document.readyState==='complete' && !!" + select(selector)), selector);
    const viewport = (width, height) => cdp("Emulation.setDeviceMetricsOverride", {
      width, height, screenWidth: width, screenHeight: height, deviceScaleFactor: 1, mobile: width < 400,
    });
    const widthCheck = async (width) => {
      const sizes = await run("[innerWidth, document.documentElement.clientWidth, document.documentElement.scrollWidth]");
      assert.equal(sizes[0], width);
      assert.ok(sizes[2] <= sizes[1] + 1, "页面横向溢出 " + sizes.join("/"));
    };
    const paperLayoutCheck = async () => {
      const gutters = await run(`(() => {
        const main = document.querySelector("#main-content");
        const style = getComputedStyle(main);
        const frame = main.getBoundingClientRect();
        const reader = document.querySelector(".paper-reader").getBoundingClientRect();
        const padding = [parseFloat(style.paddingLeft), parseFloat(style.paddingRight)];
        return {padding, extra: [reader.left - frame.left - padding[0], frame.right - reader.right - padding[1]]};
      })()`);
      assert.ok(gutters.extra.every(value => Math.abs(value) < 2), "详情未用满主内容区 " + gutters.extra.join("/"));
      if (await run('matchMedia("(width > 52rem)").matches')) {
        assert.ok(gutters.padding.every(value => value <= 28), "详情两侧留白过宽 " + gutters.padding.join("/"));
      }
      assert.equal(await run('!!document.querySelector(".paper-reading-header dl, .paper-reading-header a")'), false);
      assert.ok(await run('document.querySelector(".paper-reading-header .paper-tags").children.length > 0'));
    };
    const theme = async (mode) => {
      await click(".theme-trigger");
      await click('[data-theme-option="' + mode + '"]');
      assert.equal(await run("document.documentElement.dataset.theme"), mode);
    };
    const shot = async name => {
      const result = await cdp("Page.captureScreenshot", {format: "png"});
      fs.writeFileSync(path.join(output, name + ".png"), Buffer.from(result.data, "base64"));
    };
    const scrollToBottom = () => run("window.scrollTo(0, document.documentElement.scrollHeight)");
    const backToTop = async () => {
      await waitFor(() => run('!document.querySelector("[data-back-to-top]").hidden'), "回到顶部按钮可见");
      await click("[data-back-to-top]");
      await waitFor(() => run('window.scrollY === 0 && document.querySelector("[data-back-to-top]").hidden'), "回到页面顶部");
      assert.ok(await run('document.activeElement.hasAttribute("data-back-to-top-target")'));
    };
    await cdp("Page.enable");
    await cdp("Runtime.enable");
    await cdp("Network.enable");
    await cdp("Network.setBlockedURLs", {urls: ["https://*"]});
    await viewport(1440, 1000);
    await navigate("/");
    assert.match(await run(select('.module-card[href="/papers/"]') + ".textContent"), /\d+ 篇论文/u);
    await click('.module-card[href="/papers/"]');
    await waitSelector("#papers-title");
    await theme("light");
    await widthCheck(1440);
    await shot("论文库-桌面浅色");
    await click('.paper-tabs a[href="/papers/?view=time"]');
    await waitSelector("#time-title");
    assert.match(await run(select(".paper-years") + ".textContent"), /2024/);
    await click('.paper-order a[href*="order=oldest"]');
    await waitFor(() => run("document.readyState==='complete' && location.search.includes('order=oldest')"), "时间升序");
    assert.equal(await run(select(".paper-list h3 a") + ".textContent"), "Attention Is All You Need");
    await navigate("/papers/?view=time&q=attention&venue=ICLR&year=2026&topic=other&order=oldest");
    await set('[name="q"]', "transformer");
    await run(select('[name="q"]') + ".dispatchEvent(new Event('input'))");
    await click('.paper-tabs a[href*="view=venue"]');
    await waitFor(() => run("document.readyState==='complete' && new URLSearchParams(location.search).get('view')==='venue'"), "切换入口重置筛选");
    assert.deepEqual(await run("Object.fromEntries(new URLSearchParams(location.search))"), {view: "venue", q: "transformer"});
    assert.deepEqual(await run('[...document.querySelectorAll(".paper-filters select")].map(select=>select.value)'), ["", "", ""]);
    assert.equal(await run(select('[name="q"]') + ".value"), "transformer");
    await navigate("/papers/");
    await key("#paper-filter-venue-button", "ArrowDown");
    assert.equal(await run(select("#paper-filter-venue-button") + ".getAttribute('aria-expanded')"), "true");
    await key("#paper-filter-venue-button", "Escape");
    assert.equal(await run(select("#paper-filter-venue-button") + ".getAttribute('aria-expanded')"), "false");
    await click("#paper-filter-venue-button");
    await shot("论文筛选-桌面浅色");
    await click('#paper-options-venue [data-value="ICLR"]');
    assert.equal(await run(select("#paper-filter-venue") + ".value"), "ICLR");
    await click('.paper-search button[type="submit"]');
    await waitFor(() => run("document.readyState==='complete' && location.search.includes('venue=ICLR')"), "会刊筛选");
    assert.ok(await run('[...document.querySelectorAll(".paper-entry-meta")].every(e=>e.textContent.includes("ICLR"))'));
    await navigate("/papers/");
    await set('[name="q"]', "序列内的依赖关系");
    await click('.paper-search button[type="submit"]');
    await waitSelector(".paper-list h3 a");
    assert.match(await run(select(".paper-list") + ".textContent"), /Attention Is All You Need/);
    assert.ok(!(await run(select(".paper-list") + ".textContent")).includes("FlashAttention-2"));
    await click(".paper-search .clear-link");
    await waitSelector('.paper-tabs a[href="/papers/?view=topic"]');
    await click('.paper-tabs a[href="/papers/?view=topic"]');
    await waitSelector(".paper-chips a");
    await run('[...document.querySelectorAll(".paper-chips a")].find(a=>a.textContent.includes("注意力机制")).click()');
    await waitSelector(".paper-editions a");
    assert.match(await run(select(".paper-editions") + ".textContent"), /NeurIPS[\s\S]*ICLR|ICLR[\s\S]*NeurIPS/);
    await run('[...document.querySelectorAll(".paper-list h3 a")].find(a=>a.textContent==="Attention Is All You Need").click()');
    await waitSelector(".paper-article .katex");
    const sampleRoute = await run("location.pathname + location.search");
    assert.equal(await run(select('.paper-scope-papers [aria-current="page"]') + ".textContent"), "Attention Is All You Need");
    assert.match(await run(select(".paper-reader-scope summary") + ".textContent"), /NeurIPS 2017/);
    assert.ok(await run('[...document.querySelectorAll(".paper-reader-contents a")].every(a=>document.querySelector(a.hash))'));
    await click('.paper-reader-contents a[href="#paper-method"]');
    assert.equal(await run("location.hash"), "#paper-method");
    assert.equal(await run("document.activeElement.id"), "paper-method");
    assert.equal(await run('document.querySelectorAll(".paper-article .katex").length'), 2);
    assert.match(await run(select(".paper-evidence") + ".textContent"), /Table 2/);
    await run(select(".paper-figure img") + ".scrollIntoView()");
    await waitFor(() => run(select(".paper-figure img") + ".naturalWidth"), "本地方法图");
    assert.match(await run(select(".paper-figure img") + ".alt"), /Softmax/);
    assert.match(await run(select(".paper-back") + ".search"), /topic=/);
    await run(select("#paper-method") + ".scrollIntoView()");
    await shot("论文解读-图表公式");
    for (const mode of ["light", "dark"]) {
      await theme(mode);
      for (const width of [1440, 1024, 768, 390, 320]) {
        await viewport(width, 850);
        await navigate(sampleRoute);
        await widthCheck(width);
        await waitSelector(".paper-article .katex");
        await paperLayoutCheck();
        assert.deepEqual(await run('[...document.querySelectorAll(".paper-reading-header .paper-tags li")].map(e=>e.textContent)'), ["注意力机制", "自然语言处理"]);
        assert.equal(await run("document.documentElement.dataset.theme"), mode);
        const openPanels = await run('[...document.querySelectorAll("[data-reader-panel]")].map(panel=>panel.open)');
        assert.deepEqual(openPanels, [width === 1440, width === 1440]);
        if (width === 1440) {
          const columns = await run('[".paper-back", ".paper-reader-scope", ".paper-reading", ".paper-reader-contents"].map(s=>document.querySelector(s).getBoundingClientRect().left)');
          assert.ok(Math.abs(columns[0] - columns[1]) < 2 && columns[1] < columns[2] && columns[2] < columns[3]);
          assert.equal(await run('getComputedStyle(document.querySelector(".paper-reader-contents")).position'), "sticky");
          await shot("论文详情-桌面-" + mode);
        }
        if (width === 320) {
          assert.ok(await run(select(".paper-table-scroll") + ".scrollWidth > " + select(".paper-table-scroll") + ".clientWidth"));
          await click(".paper-reader-contents summary");
          await click('.paper-reader-contents a[href="#paper-problem"]');
          assert.equal(await run("location.hash"), "#paper-problem");
        }
        if (width === 390) {
          await shot("论文详情-手机-" + mode);
        }
        await navigate("/papers/?view=venue");
        await widthCheck(width);
      }
    }
    await viewport(1440, 850);
    await navigate("/papers/?q=hierarchical+prompt+learning&venue=AAAI&year=2026");
    if (await run('!!document.querySelector(".paper-list h3 a")')) {
      await click(".paper-list h3 a");
      await waitSelector(".paper-reader-scope");
      if (await run('!!document.querySelector(".papernotes-reading")')) {
        await viewport(2048, 1000);
        await theme("light");
        await widthCheck(2048);
        await paperLayoutCheck();
        assert.equal(await run(select(".paper-reading-header .paper-tags li") + ".textContent"), "自动驾驶");
        assert.ok(await run('!document.querySelector(".paper-detail").textContent.includes("PaperNotes 解读")'));
        assert.equal(await run(select(".papernotes-reading") + '.lastElementChild.className'), "paper-guide-credit");
        await shot("论文详情-AAAI-2048-浅色");
        await theme("dark");
        await viewport(1440, 850);
      } else {
        assert.equal(await run(select(".paper-reading .paper-badge") + ".textContent"), "仅收录");
        assert.match(await run(select("#paper-sources a") + ".href"), /^https:\/\/papernotes\.org\//);
        assert.equal(await run(select("#paper-sources a") + ".textContent"), await run(select("#paper-sources a") + ".href"));
        assert.equal(await run(select("#paper-sources a") + ".target"), "_blank");
        const nextBlock = '.paper-reader-main > :nth-child(2)';
        const readingGap = await run(select(nextBlock) + '.getBoundingClientRect().top - ' + select('.paper-reading') + '.getBoundingClientRect().bottom');
        assert.ok(readingGap > 0 && readingGap < 32, "仅收录详情应紧接连续阅读或相关论文");
        await shot("论文详情-仅收录-桌面暗色");
      }
      const sibling = '.paper-scope-papers li a:not([aria-current="page"])';
      const scopedRoute = await run(select(sibling) + ".pathname + " + select(sibling) + ".search");
      await click(sibling);
      await waitFor(() => run("document.readyState==='complete' && location.pathname+location.search===" + JSON.stringify(scopedRoute)), "同组换篇");
      assert.equal(await run(select('.paper-scope-papers [aria-current="page"]') + ".pathname"), await run("location.pathname"));
      assert.match(await run(select(".paper-back") + ".search"), /(?:^|[?&])venue=AAAI/);
    }
    await viewport(2560, 1240);
    await navigate("/papers/?q=dynamic+visual+slam+using+a+general+3d+prior&venue=CVPR&year=2026");
    if (await run('!!document.querySelector(".paper-list h3 a")')) {
      await click(".paper-list h3 a");
      await waitSelector(".paper-reading");
      if (await run('!!document.querySelector(".papernotes-reading")')) {
        assert.equal(await run(select(".paper-reading .paper-badge") + ".textContent"), "有解读");
        assert.match(await run(select(".paper-guide-credit") + ".textContent"), /zhaoyang97[\s\S]+CC BY-NC-SA 4\.0/);
        assert.equal(await run('!!document.querySelector(\'#paper-sources, .paper-reader-contents a[href="#paper-sources"]\')'), false);
        await waitSelector(".papernotes-reading .katex");
        assert.ok(await run('document.querySelectorAll(".papernotes-reading table").length >= 2'));
        assert.ok(await run('[...document.querySelectorAll(".papernotes-reading a")].every(a=>a.textContent===a.getAttribute("href") && a.target==="_blank")'));
        assert.ok(await run('!document.querySelector(".papernotes-reading").textContent.includes("RELATED:START")'));
        const bounds = await run('[".paper-back", ".paper-reader-scope"].map(s=>{const r=document.querySelector(s).getBoundingClientRect();return [r.left,r.top,r.bottom]})');
        assert.ok(Math.abs(bounds[0][0] - bounds[1][0]) < 2 && bounds[0][2] < bounds[1][1]);
        await widthCheck(2560);
        await paperLayoutCheck();
        assert.ok(await run('document.querySelector(".paper-reading").getBoundingClientRect().width > 1100'));
        await shot("PaperNotes-详情-2560-暗色");
        await theme("light");
        await shot("PaperNotes-详情-2560-浅色");
        await click('.paper-reader-contents a[href="#paper-pn-3"]');
        assert.equal(await run("document.activeElement.id"), "paper-pn-3");
        if (await run('!!document.querySelector("[data-paper-mermaid]")')) {
          const source = '[data-paper-mermaid]';
          await run(select(source) + '.scrollIntoView({block:"center"})');
          await waitSelector('.paper-diagram[data-ready] iframe');
          assert.equal(await run(select(source) + '.hidden'), true);
          assert.equal(await run(select('.paper-diagram iframe') + '.getAttribute("sandbox")'), "allow-scripts");
          assert.ok(await run(select('.paper-diagram iframe') + '.getBoundingClientRect().height > 100'));
          await run(select('.paper-diagram[data-ready]') + '.scrollIntoView({block:"center"})');
          await shot("论文-Mermaid-流程图-桌面");
          await viewport(390, 850);
          await widthCheck(390);
          assert.ok(await run(select('.paper-diagram[data-ready]') + '.scrollWidth > ' + select('.paper-diagram[data-ready]') + '.clientWidth'));
          await run(select('.paper-diagram[data-ready]') + '.scrollIntoView({block:"start"})');
          await shot("论文-Mermaid-流程图-手机");
        }
        await viewport(390, 850);
        await widthCheck(390);
        await paperLayoutCheck();
        await run(select("#paper-pn-source") + ".scrollIntoView()");
        await shot("PaperNotes-详情-手机");
        await theme("dark");
      }
    }
    await viewport(1440, 850);
    await navigate("/papers/?q=skip+a+layer+or+loop+it");
    if (await run('!!document.querySelector(".paper-list h3 a")')) {
      await click(".paper-list h3 a");
      await waitSelector("#paper-related");
      assert.deepEqual(await run(
        '[...document.querySelectorAll(".paper-reader-main h2")].map(h=>h.textContent.trim()).filter(s=>["相关论文","同主题论文"].includes(s))'
      ), ["同主题论文"]);
      assert.equal(await run('document.querySelectorAll(\'.paper-reader-contents a[href="#paper-related"]\').length'), 1);
      const labels = await run('[...document.querySelectorAll("#paper-related a")].map(a=>[a.textContent.trim(),a.getAttribute("href"),a.target])');
      assert.equal(labels.length, 5);
      assert.ok(labels.every(([text, href, target]) => text && href.startsWith("/papers/") && !target));
      assert.equal(await run('!!document.querySelector(\'.paper-reader-main a[href*="clasp_self_speculative_decoding"]\')'), false);
      assert.ok(await run('!!document.querySelector(\'.paper-guide-credit a[href^="https://papernotes.org/"][target="_blank"]\')'));
      assert.ok(labels.some(([text, href]) => text.includes("When Does Divide and Conquer Work") && href.startsWith("/papers/")));
      await click('.paper-reader-contents a[href="#paper-related"]');
      assert.equal(await run("document.activeElement.id"), "paper-related");
      await widthCheck(1440);
      await shot("同主题论文-桌面");
      for (const width of [390, 320]) {
        await viewport(width, 850);
        await widthCheck(width);
        assert.ok(await run('document.querySelector("#paper-related").scrollWidth <= document.querySelector("#paper-related").clientWidth+1'));
      }
      await run(select("#paper-related") + '.scrollIntoView({block:"start"})');
      await shot("同主题论文-手机");
      await viewport(1440, 850);
    }
    await navigate("/papers/?venue=AAAI&year=2026");
    const entryCount = () => run('document.querySelectorAll(".paper-list > li").length');
    if (await entryCount() === 24 && await run('!!document.querySelector("[data-feed-next]")')) {
      await cdp("Network.setBlockedURLs", {urls: ["https://*", "*batch=1*"]});
      await scrollToBottom();
      await waitFor(() => run(select("[data-feed-next]") + ".textContent==='重试加载'"), "续载失败给出重试入口");
      assert.equal(await entryCount(), 24);
      await cdp("Network.setBlockedURLs", {urls: ["https://*"]});
      await click("[data-feed-next]");
      await waitFor(async () => await entryCount() === 48, "手动重试追加第二批");
      await scrollToBottom();
      await waitFor(async () => await entryCount() >= 72, "滚动自动追加第三批");
      assert.ok(await run('new Set([...document.querySelectorAll(".paper-list > li")].map(li=>li.id)).size === document.querySelectorAll(".paper-list > li").length'));
      assert.ok(await run('[...document.querySelectorAll(".paper-entry-meta")].every(e=>e.textContent.includes("AAAI 2026"))'));
      await shot("论文列表-续载与回到顶部");
      await backToTop();
      const batchLink = ".paper-list > li:nth-child(25) h3 a";
      const paperId = await run(select(batchLink) + '.closest("li").id');
      await click(batchLink);
      await waitSelector(".paper-reading");
      await click(".paper-back");
      await waitFor(() => run("document.readyState==='complete' && location.hash===" + JSON.stringify("#" + paperId)), "返回列表定位原论文");
      assert.ok(await run("!!document.querySelector(location.hash)"));
      const resultCount = await run('Number(document.querySelector(".paper-results > header p").textContent.match(/\\d+/)[0])');
      const previousBatch = Math.ceil(resultCount / 24) - 1;
      await navigate("/papers/?venue=AAAI&year=2026&page=" + previousBatch);
      await scrollToBottom();
      await waitFor(() => run(select("[data-feed-next]") + ".hidden"), "自动续载至最后一批即停止");
      assert.equal(await entryCount(), resultCount - (previousBatch - 1) * 24);
    }
    await viewport(320, 850);
    await navigate("/papers/?view=time");
    await click("#paper-filter-topic-button");
    const bounds = await run("(() => { const {left,right}=document.querySelector('#paper-options-topic').getBoundingClientRect(); return [left,right]; })()");
    assert.ok(bounds[0] >= 9 && bounds[1] <= 311, "手机筛选浮层超出窗口 " + bounds.join("/"));
    if (await run("!document.querySelector('#paper-options-topic .facet-search').hidden")) {
      await set("#paper-options-topic .facet-search", "注意力");
      await run(select("#paper-options-topic .facet-search") + ".dispatchEvent(new Event('input'))");
      assert.ok(await run('[...document.querySelectorAll("#paper-options-topic .facet-option:not([hidden])")].every(e=>e.textContent.includes("注意力"))'));
    }
    await shot("论文筛选-手机暗色");
    await navigate(sampleRoute);
    await scrollToBottom();
    await shot("论文详情-手机回到顶部");
    await backToTop();
    await click(".menu-toggle");
    await widthCheck(320);
    await shot("论文解读-手机暗色");

    await viewport(1440, 950);
    await navigate("/admin/login/?next=/admin/");
    await set('[name="username"]', "admin");
    await set('[name="password"]', password);
    await click(".login-submit");
    await waitSelector("#workspace");
    await click('main a[href="/admin/content/papers/"]');
    await waitFor(() => run('document.readyState==="complete" && location.pathname==="/admin/content/papers/"'), "论文管理入口");
    assert.equal(await run(select("main h1") + ".textContent"), "论文管理");
    if (await run('!!document.querySelector("[data-feed-next]")')) {
      assert.equal(await run('document.querySelectorAll("[data-feed-items] > tr").length'), 40);
      assert.ok(await run('!document.querySelector("#workspace").textContent.includes("下一页")'));
      await scrollToBottom();
      await waitFor(() => run('document.querySelectorAll("[data-feed-items] > tr").length === 80'), "后台内容管理自动续载");
      assert.ok(await run('new Set([...document.querySelectorAll("[data-feed-items] > tr")].map(row=>row.id)).size===80'));
      assert.equal(await run(select("[data-feed-next]") + ".pathname"), "/admin/content/papers/");
      await shot("后台内容管理-自动续载");
    }
    await navigate("/admin/new/papers/");
    await widthCheck(1440);
    const testTitle = "Chrome 论文验收 " + Date.now();
    await set("#id_title", testTitle);
    await set("#paper-identifier", "1706.03762v7");
    await cdp("Network.setBlockedURLs", {urls: ["https://*", origin.origin + "/admin/papers/metadata/*"]});
    await click("[data-import-button]");
    await waitFor(() => run(select("[data-import-status]") + ".textContent.includes('已保留输入')"), "录入页网络故障");
    assert.equal(await run(select("#id_title") + ".value"), testTitle);
    await cdp("Network.setBlockedURLs", {urls: ["https://*"]});
    await click("[data-import-button]");
    await waitFor(() => run(select("#id_arxiv_id") + ".value === '1706.03762'"), "实时 arXiv 补全", 19000);
    assert.equal(await run(select("#id_title") + ".value"), testTitle);
    assert.equal(await run(select("#id_arxiv_version") + ".value"), "v7");
    assert.equal(await run(select("[data-import-existing]") + ".hidden"), false);
    await navigate("/admin/new/papers/");
    await set("#id_title", testTitle);
    await set("#paper-identifier", "10.1145/3065386");
    await click("[data-import-button]");
    await waitFor(() => run(select("#id_doi") + ".value === '10.1145/3065386'"), "实时 Crossref 补全", 19000);
    assert.equal(await run(select("#id_title") + ".value"), testTitle);
    await set("#id_doi", "");
    await set("#id_source_url", "https://example.org/ui-check-paper");
    await set("#id_method", "测试长公式 \\[\\frac{1}{2}\\]，也能显示行内公式 \\(x^2\\)。");
    await set("#id_topics", "UI验收，注意力机制");
    await click('[data-paper-rows="evidence"] [data-add-row]');
    await click('[data-paper-rows="figures"] [data-add-row]');
    await set("#id_evidence-0-metric", "验收指标");
    await set("#id_evidence-0-result", "测试值");
    await set("#id_evidence-0-unit", "无量纲");
    await set("#id_evidence-0-baseline", "不适用");
    await set("#id_evidence-0-conditions", "隔离测试环境");
    await set("#id_evidence-0-location", "Table 1");
    await run(select("#id_figures-0-asset") + ".selectedIndex=1");
    await set("#id_figures-0-alt", "验收方法图替代文字");
    await set("#id_figures-0-caption", "可公开的测试示意图");
    await click('[data-paper-rows="evidence"] [data-add-row]');
    await click('#id_evidence-1-DELETE');
    assert.ok(await run(select("#id_evidence-1-DELETE") + ".closest('[data-editor-row]').classList.contains('paper-row-removed')"));
    await viewport(390, 850);
    await widthCheck(390);
    await scrollToBottom();
    await shot("后台长表单-手机回到顶部");
    await backToTop();
    await shot("论文后台-手机暗色");
    await viewport(320, 850);
    await widthCheck(320);
    await viewport(1440, 950);
    await click('#entry-form button[type="submit"]');
    await waitFor(() => run("location.pathname.startsWith('/admin/edit/') && document.readyState==='complete'"), "保存带图草稿");
    const id = (await run("location.pathname")).split("/")[3];
    assert.equal((await fetch(new URL("/papers/" + id + "/", origin))).status, 404);
    await click('a[href^="/admin/preview/"]');
    await waitFor(() => run("!!document.querySelector('.preview-frame')?.contentDocument?.querySelector('.katex')"), "发布预览公式");
    await widthCheck(1440);
    await shot("论文后台-桌面发布预览");
    const article = await run("document.querySelector('.preview-frame').contentDocument.querySelector('.paper-reading').innerHTML");
    await click('form[action$="/publish/"] button');
    await waitFor(() => run("location.pathname.startsWith('/admin/edit/')"), "确认发布");
    await navigate("/papers/" + id + "/");
    await waitSelector(".paper-article .katex");
    assert.equal(await run(select(".paper-reading") + ".innerHTML"), article);
    await navigate("/admin/edit/" + id + "/");
    await click('form[action$="/unpublish/"] button');
    await waitFor(async () => (await fetch(new URL("/papers/" + id + "/", origin))).status === 404, "撤回后的匿名详情");
    assert.deepEqual(errors.map(error => error.text), []);
    console.log("PASS: paper feed, return alignment, heading anchors, PaperNotes sample when installed, public/admin back-to-top, 5 standard widths, both themes, local math/figures, live metadata, editor and publication.");
  } finally {
    socket?.close();
    chrome.kill();
  }
}

main().catch(error => { console.error(error); process.exitCode = 1; });
