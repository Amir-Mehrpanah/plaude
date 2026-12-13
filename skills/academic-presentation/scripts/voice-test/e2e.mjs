// End-to-end test of voice control: plays synthesised clips (make_clips.py) into the real deck through voice.js, as if
// from the microphone, in headless Chrome, and checks what the deck did after each one. Serve the deck with serve.py;
// to include the Claude path, start it with CLAUDE_MOCK=1 and set CLAUDE_TARGET to a slide title that the request
// "Claude, go to the slide about temperature" should reach (the mock matches title words), e.g. CLAUDE_TARGET=Temperature.
// usage: node e2e.mjs <deck-url> <voice: us|uk|au|in> [<clip-dir>]      (start at slide 5; the deck needs ≥ 8 slides)
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
const [base, voice = 'us', dir = new URL('.', import.meta.url).pathname] = process.argv.slice(2);
const cases = JSON.parse(readFileSync(dir + 'cases.json', 'utf8')).filter(c => c.voice === voice);
const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', `--remote-debugging-port=${port}`,
  `--user-data-dir=${dir}.prof-${port}`, '--autoplay-policy=no-user-gesture-required', '--window-size=1600,900', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws, id = 0; const pending = new Map();
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; };
try {
  let target;
  for (let k = 0; k < 50 && !target; k++) { await sleep(200); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch (e) { /* starting */ } }
  ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise(r => ws.addEventListener('open', r));
  ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); } });
  await send('Page.enable'); await send('Runtime.enable'); await send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await send('Page.navigate', { url: base + '#5' }); for (let k = 0; k < 120; k++) { await sleep(250); try { if (await ev('!!(window.Deck && Deck.voice && Deck.snap && document.getElementById("snappanel"))')) break; } catch (e) { /* loading */ } }
  await ev(`(async () => { localStorage.removeItem('deck-theme'); delete document.documentElement.dataset.theme; Deck.themeV++;
    window.__ctx = new AudioContext(); await __ctx.resume(); window.__mix = __ctx.createGain();
    window.__play = async b64 => { const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0)); const buf = await __ctx.decodeAudioData(bin.buffer);
      const s = __ctx.createBufferSource(); s.buffer = buf; s.connect(__mix); s.start(); return buf.duration; };
    Deck.voice.start({ ctx: __ctx, src: __mix, stream: null, micPerm: () => 'granted', keep: '' }); return true; })()`);
  const t0 = Date.now(); let eng;
  while (Date.now() - t0 < 90000) { eng = await ev('Deck.voice.engine'); if (eng === 'vosk' || eng === 'off' || eng.startsWith('web')) break; await sleep(1000); }
  console.log(`engine: ${eng} after ${((Date.now() - t0) / 1000).toFixed(1)} s`);
  // a fixed script: each clip, then what should have happened
  const order = [
    ['next slide', s => s.idx === s0.idx + 1], ['on the next slide we will see the results', s => s.idx === p.idx], ['previous slide', s => s.idx === p.idx - 1],
    ['so the next slide shows the loss', s => s.idx === p.idx], ['dark mode please', s => s.theme === 'dark'], ['this works in dark mode as well', s => s.idx === p.idx && s.theme === p.theme],
    ['light mode please', s => s.theme === 'light'], ["let's pause here", s => true], ['okay, next slide', s => s.idx === p.idx], ["let's continue", s => true],
    ['next slide please', s => s.idx === p.idx + 1], ['run it back', s => s.idx === p.idx - 1], ['we go back to the anchor and its positive', s => s.idx === p.idx],
    ...(process.env.CLAUDE_TARGET ? [['Claude, go to the slide about temperature', s => s.title === process.env.CLAUDE_TARGET]] : []), ['go back', s => s.idx === p.idx - 1],
    ["I'm feeling great about this result", s => s.idx === p.idx], ['the gradient pushes the negatives apart', s => s.idx === p.idx],
  ];
  const state = () => ev(`({ idx: Deck.idx, title: Deck.slides[Deck.idx].dataset.title, theme: document.documentElement.dataset.theme || 'light',
    log: document.querySelector('#snappanel .log')?.innerText.split('\\n')[0] || '' })`);
  if (process.env.DEBUG) {
    const c = cases.find(x => x.text === 'next slide'), b64 = readFileSync(dir + c.file).toString('base64');
    await ev(`(() => { window.__n = 0; const orig = AudioWorkletNode.prototype; return __ctx.state; })()`);
    console.log('ctx', await ev('__ctx.state + " " + __ctx.sampleRate'));
    const d = await ev(`__play(${JSON.stringify(b64)})`); await sleep(d * 1000 + 2500);
    console.log('describe:', await ev('Deck.voice.describe()'));
    console.log('parse test:', await ev(`JSON.stringify(Deck.voice.parse({ text: 'next slide', result: [{ conf: 1 }, { conf: 1 }] }))`));
    process.exit(0);
  }
  const errs = []; ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.method === 'Runtime.exceptionThrown') errs.push(m.params.exceptionDetails.exception?.description?.slice(0, 300)); if (m.method === 'Runtime.consoleAPICalled' && ['error', 'warning'].includes(m.params.type)) errs.push(m.params.type + ': ' + m.params.args.map(a => a.value ?? a.description).join(' ').slice(0, 300)); });
  console.log('probe:', await ev(`JSON.stringify({ snap: typeof Deck.snap?.act, focused: Deck.focused(), panel: !!document.querySelector('#snappanel .log'), state: Deck.snap?.state })`));
  const s0 = await state(); let p = s0, pass = 0;
  for (const [text, ok] of order) {
    const c = cases.find(x => x.text === text); if (!c) { console.log('missing clip', text); continue; }
    const b64 = readFileSync(dir + c.file).toString('base64');
    const d = await ev(`__play(${JSON.stringify(b64)})`);
    await sleep(d * 1000 + (text.startsWith('Claude') ? 4000 : 1900));
    const s = await state(), good = ok(s); pass += good;
    console.log(`${good ? 'PASS' : 'FAIL'}  ${text.padEnd(44)} slide ${p.idx + 1} → ${s.idx + 1}  ${s.theme}  | ${s.log}`);
    if (!good || process.env.VERBOSE) console.log('      recent:', await ev(`JSON.stringify(Deck.voice.recent.slice(0, 4).map(r => r.kind[0] + ':' + (r.words ? r.words.map(w => w[0] + '(' + w[1] + ')').join(' ') : r.text)))`));
    p = s;
    await sleep(1300);                      // past the 1.2 s command debounce
  }
  console.log(`${pass}/${order.length} as expected`);
  if (errs.length) console.log('page errors:\n' + [...new Set(errs)].slice(0, 8).join('\n'));
} finally { chrome.kill(); }
