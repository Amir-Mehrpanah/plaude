// Screenshot deck slides with headless Chrome over the DevTools protocol, driving each slide's frame() hook directly:
// headless (and hidden) pages do not run requestAnimationFrame on a normal clock, so a plain screenshot shows a stalled
// animation. Works whether or not any browser pane is visible. Needs Google Chrome and Node 22+ (global WebSocket).
// usage: node shot.mjs <deck-url> <out-dir> <spec>...   spec = slide:step:ms[:dark]   (slide 1-based, ms of animation)
// e.g.   node shot.mjs http://localhost:8765/ shots 1:0:3000 7:2:5000 7:2:5000:dark
import { spawn } from 'node:child_process';
import { writeFileSync, mkdirSync } from 'node:fs';

const [base, out, ...specs] = process.argv.slice(2);
mkdirSync(out, { recursive: true });
const port = 9300 + Math.floor(Math.random() * 500);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', [
  '--headless=new', '--hide-scrollbars', `--remote-debugging-port=${port}`, `--user-data-dir=${out}/.prof`,
  '--window-size=1600,900', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws, id = 0; const pending = new Map();
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
try {
  let target;
  for (let k = 0; k < 50 && !target; k++) { await sleep(200); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch (e) { /* not up yet */ } }
  ws = new WebSocket(target.webSocketDebuggerUrl);
  await new Promise(r => ws.addEventListener('open', r));
  ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); } });
  await send('Page.enable'); await send('Runtime.enable');
  await send('Emulation.setDeviceMetricsOverride', { width: 1600, height: 900, deviceScaleFactor: 1, mobile: false });
  const errors = [];
  ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails.exception?.description?.slice(0, 200)); if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 200)); });
  for (const spec of specs) {
    const [slide, step, ms, flag] = spec.split(':'); const dark = flag === 'dark';
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: dark ? 'dark' : 'light' }] });
    await send('Page.navigate', { url: `${base}#${slide}` });
    await sleep(1800);
    const js = `(() => { const st = document.createElement('style'); st.textContent = '.slide,.slide *{transition:none!important;animation-duration:0s!important;animation-delay:0s!important} .slide{filter:none!important} html,body,#stage{transition:none!important}'; document.head.appendChild(st);
      try { localStorage.removeItem('deck-theme'); } catch (e) {}
      ${dark ? "document.documentElement.dataset.theme='dark'; Deck.themeV++;" : ''}
      const i = ${+slide - 1}; Deck.go(i, ${+step || 0}); const s = Deck.slides[Deck.idx], h = Deck.hooks[s.id];
      Deck.live.clear(); let t = performance.now(); h?.enter?.(s, Deck.step);
      for (let k = 0, n = Math.round(${+ms || 0} / 16.7); k < n; k++) { t += 16.7; h?.frame?.(t, 16.7, s); for (const f of s._fields || []) f.frame(t, 16.7); }
      return s.id; })()`;
    const r = await send('Runtime.evaluate', { expression: js, returnByValue: true });
    await sleep(350);
    const shot = await send('Page.captureScreenshot', { format: 'png' });
    const f = `${out}/s${slide}-${step || 0}-${ms || 0}${flag ? '-' + flag : ''}.png`;
    writeFileSync(f, Buffer.from(shot.data, 'base64'));
    console.log(f, r.result?.value ?? r.exceptionDetails?.text ?? '');
  }
  if (errors.length) console.log('ERRORS:\n' + errors.join('\n'));
} finally { chrome.kill(); }
