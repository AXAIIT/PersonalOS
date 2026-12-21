// Browser regression for quote recovery. Run against the isolated development
// profile: node scripts/check_finance_quote_recovery.cjs 0.2.45 8781
// Responses are synthetic and stay inside this temporary browser session.
const assert = require('node:assert/strict');
const {spawn} = require('node:child_process');
const fs = require('node:fs'), os = require('node:os'), path = require('node:path');
const delay=ms=>new Promise(r=>setTimeout(r,ms));
const base=port=>'http://127.0.0.1:'+port;
const version=process.argv[2] || '0.2.45', target=Number(process.argv[3] || 8781);
const output=(label,data)=>console.log(label,JSON.stringify(data));
async function wait(check,label,ms=30000){
  const end=Date.now()+ms;
  while(Date.now()<end){const result=await check().catch(()=>false);if(result)return result;await delay(100);}
  throw Error('Timeout: '+label);
}
(async()=>{
  await wait(async()=> {const h=await(await fetch(base(target)+'/health/')).json(); return h.release===version && h.profile==='test';},'development service '+version);
  await wait(async()=> (await(await fetch(base(target)+'/static/portal/finance.js')).text()).includes('["ok", "unavailable"].includes(result.state) ? 15000'), 'current script');
  const profile=fs.mkdtempSync(path.join(os.tmpdir(),'personalos-finance-chrome-'));
  const chrome=spawn(process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe",["--headless=new","--disable-background-networking","--remote-debugging-port=0","--user-data-dir="+profile,"about:blank"],{windowsHide:true,stdio:"ignore"});
  let ws;
  try{
    const portFile=path.join(profile,'DevToolsActivePort');
    const cdpPort=await wait(async()=>Number((await fs.promises.readFile(portFile,'utf8')).split('\n')[0]),'CDP');
    const tabs=await(await fetch(base(cdpPort)+'/json/list')).json();
    ws=new WebSocket(tabs.find(t=>t.type==='page').webSocketDebuggerUrl);
    await new Promise((r,j)=>{ws.addEventListener('open',r,{once:true});ws.addEventListener('error',j,{once:true});});
    let id=0; const pending=new Map(), errors=[];
    ws.addEventListener('message',({data})=>{
      const m=JSON.parse(data);
      if(m.method==='Runtime.exceptionThrown')errors.push(m.params.exceptionDetails.exception?.description||m.params.exceptionDetails.text);
      if(pending.has(m.id)){const [r,j]=pending.get(m.id);pending.delete(m.id);if(m.error)j(Error(m.error.message));else r(m.result);}
    });
    const cmd=(method,params={})=>new Promise((r,j)=>{pending.set(++id,[r,j]);ws.send(JSON.stringify({id,method,params}));});
    const evalPage=async expression=>{const r=await cmd('Runtime.evaluate',{expression,returnByValue:true});if(r.exceptionDetails)throw Error(r.exceptionDetails.text);return r.result.value;};
    const nav=(port,p)=>cmd('Page.navigate',{url:base(port)+p});
    const view=w=>cmd('Emulation.setDeviceMetricsOverride',{width:w,height:w<600?850:960,deviceScaleFactor:1,mobile:w<600});
    await cmd('Page.enable'); await cmd('Runtime.enable'); await cmd('Network.enable');
    await cmd('Network.setCacheDisabled',{cacheDisabled:true});

    const injected = `(() => {
      const timer = window.setTimeout.bind(window);
      window.__quoteCalls = []; window.__retryDelays = [];
      window.setTimeout = (fn, ms, ...args) => {
        if (ms === 300000) { window.__retryDelays.push(ms); ms = 250; }
        else if (ms === 15000 && window.__quoteCalls.at(-1) === "unavailable") {
          window.__retryDelays.push(ms); ms = 250;
        }
        return timer(fn, ms, ...args);
      };
      const originalFetch = window.fetch.bind(window);
      window.fetch = (input, options) => {
        const url = new URL(typeof input === "string" ? input : input.url, location.href);
        if (!url.pathname.endsWith("/finance/api/v1/markets/") || !url.searchParams.has("quotes"))
          return originalFetch(input, options);
        const turn = window.__quoteCalls.length;
        const state = ["restricted", "unconfigured", "access", "unavailable", "ok"][Math.min(turn, 4)];
        window.__quoteCalls.push(state);
        if (state === "access") return Promise.resolve(new Response("", {status:403}));
        const now = Date.now();
        const data = {};
        for (const code of url.searchParams.get("quotes").split(","))
          data[code] = {price:"123.45", quotedAt:now - 1000,
                        time:Math.floor(now / 86400000)*86400000,
                        source:"Alpaca", feed:"iex", session:"recent"};
        return Promise.resolve(new Response(JSON.stringify({state, feed:"iex", data:state === "ok" ? data : {}}),
                           {status:200, headers:{"Content-Type":"application/json"}}));
      };
    })();`;
    await cmd('Page.addScriptToEvaluateOnNewDocument',{source:injected});
    await view(1440);
    await nav(target,'/finance/market/tradfi/NVDA/');
    await wait(()=>evalPage(`window.__quoteCalls?.length >= 5 &&
      document.querySelector('[data-stat="price"]')?.textContent.includes('123.45')`),
      'automatic retry after authorization, HTTP and transient data failures',8000);
    const result=await evalPage(`({calls:window.__quoteCalls, delays:window.__retryDelays,
        price:document.querySelector('[data-stat="price"]')?.textContent,
        note:document.querySelector('[data-live-quote]')?.textContent})`);
    assert.deepEqual(result.calls.slice(0,5),['restricted','unconfigured','access','unavailable','ok']);
    assert.deepEqual(result.delays,[300000,300000,300000,15000]);
    assert.match(result.price,/123[.,]45/);
    assert.match(result.note,/Alpaca/);
    assert.deepEqual(errors,[]);
    output('quote-recovery',result);
    await view(1440);
    await nav(target,'/finance/market/tradfi/PSQL/');
    await wait(()=>evalPage(`(() => { const image=document.querySelector('[data-pair-logo] img');
      return Boolean(image?.complete && image.naturalWidth > 0); })()`), 'PSQL issuer logo at 1440px',8000);
    const desktop=await evalPage(`(() => ({width:innerWidth,logoWidth:document.querySelector('[data-pair-logo] img')?.naturalWidth,
      errors:document.querySelectorAll('[role="alert"]').length}))()`);
    assert.equal(desktop.width,1440);
    assert.ok(desktop.logoWidth > 0);
    output('desktop-ui',desktop);
    for (const width of [390,320]) {
      await view(width);
      await nav(target,'/finance/market/tradfi/PSQL/');
      await wait(()=>evalPage(`(() => { const image=document.querySelector('[data-pair-logo] img');
        return Boolean(image?.complete && image.naturalWidth > 0); })()`),
        'PSQL issuer logo at '+width+'px',8000);
      const ui=await evalPage(`(() => ({width:innerWidth,logoWidth:document.querySelector('[data-pair-logo] img')?.naturalWidth,
        errors:document.querySelectorAll('[role="alert"]').length}))()`);
      assert.equal(ui.width,width);
      assert.ok(ui.logoWidth > 0);
      output('mobile-ui-'+width,ui);
    }
    output('verified',{port:target,version});
  } finally { ws?.close(); chrome.kill(); }
})().catch(e=>{console.error(e);process.exitCode=1});
