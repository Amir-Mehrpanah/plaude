// Plays every clip of one accent (make_clips.py) into the deck page and prints, per clip, the raw output of both
// recognisers and what voice.js decided (a command, a Claude request, or nothing), without moving the deck or calling
// the API. Use it to see why a phrase fails or a sentence triggers; e2e.mjs then checks the deck end to end.
// usage: node probe.mjs <deck-url> <voice: us|uk|au|in> <clip-dir>/      (serve the deck with serve.py)
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
const [base, voice, dir] = process.argv.slice(2);
const cases = JSON.parse(readFileSync(dir + 'cases.json', 'utf8')).filter(c => c.voice === voice);
const port = 9400 + Math.floor(Math.random() * 400);
const chrome = spawn('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome', ['--headless=new', `--remote-debugging-port=${port}`,
  `--user-data-dir=${dir}.prof-${port}`, '--autoplay-policy=no-user-gesture-required', 'about:blank'], { stdio: 'ignore' });
const sleep = ms => new Promise(r => setTimeout(r, ms));
let ws, id = 0; const pending = new Map();
const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pending.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
const ev = async expr => { const r = await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true }); if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text); return r.result.value; };
try {
  let target;
  for (let k = 0; k < 50 && !target; k++) { await sleep(200); try { target = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page'); } catch (e) {} }
  ws = new WebSocket(target.webSocketDebuggerUrl); await new Promise(r => ws.addEventListener('open', r));
  ws.addEventListener('message', e => { const m = JSON.parse(e.data); if (m.id && pending.has(m.id)) { const p = pending.get(m.id); pending.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); } });
  await send('Page.enable'); await send('Runtime.enable'); await send('Emulation.setFocusEmulationEnabled', { enabled: true });
  await send('Page.navigate', { url: base + '#5' }); for (let k = 0; k < 120; k++) { await sleep(250); try { if (await ev('!!(window.Deck && Deck.voice && Deck.snap)')) break; } catch (e) {} }
  await ev(`(async () => { window.__ctx = new AudioContext(); await __ctx.resume(); window.__mix = __ctx.createGain();
    window.__play = async b64 => { const bin = Uint8Array.from(atob(b64), c => c.charCodeAt(0)); const buf = await __ctx.decodeAudioData(bin.buffer);
      const s = __ctx.createBufferSource(); s.buffer = buf; s.connect(__mix); s.start(); return buf.duration; };
    window.__out = []; Deck.snap.act = (cmd) => __out.push('act:' + cmd);
    const of = window.fetch; window.fetch = (u, o) => { if (String(u).includes('claude/command')) { __out.push('claude:' + JSON.parse(o.body).utterance); return Promise.resolve(new Response('{"action":"do_nothing","input":{}}')); } return of(u, o); };
    Deck.voice.start({ ctx: __ctx, src: __mix, stream: null, micPerm: () => 'granted', keep: '' }); return true; })()`);
  for (let k = 0; k < 90; k++) { const e = await ev('Deck.voice.engine'); if (e === 'vosk' || e === 'off' || e.startsWith('web')) break; await sleep(1000); }
  let ok = 0;
  for (const c of cases) {
    await ev('__out.length = 0; Deck.voice.recent.length = 0');
    const d = await ev(`__play(${JSON.stringify(readFileSync(dir + c.file).toString('base64'))})`);
    await sleep(d * 1000 + 2600);
    const r = await ev(`({ out: __out.slice(), raw: Deck.voice.recent.slice().reverse().map(x => x.kind[0] + ':' + (x.words ? x.words.map(w => w[0]).join(' ') : x.text)) })`);
    const want = c.want === null ? [] : c.want === 'claude' ? ['claude:'] : ['act:' + c.want];
    const good = want.length ? r.out.length === 1 && r.out[0].startsWith(want[0]) : r.out.length === 0;
    ok += good;
    console.log(`${good ? 'ok  ' : 'BAD '} ${c.text.padEnd(44)} out=${JSON.stringify(r.out)}  raw=${JSON.stringify(r.raw)}`);
  }
  console.log(`${voice}: ${ok}/${cases.length}`);
} finally { chrome.kill(); }
