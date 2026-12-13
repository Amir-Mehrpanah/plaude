/* ==========================================================================
   voice.js — spoken commands for the deck (started and stopped by snap.js, which owns the microphone)

   Commands are recognised in the browser, offline, by Vosk with a constrained grammar: the phrases in PHRASES, a few
   fillers, the wake word "Claude", and [unk] for everything else. Each utterance is decoded into those words only,
   so a command said on its own comes out exactly, and a sentence that merely contains one ("on the next slide we…")
   comes out with [unk] in it and is ignored. Tested on synthesised speech in four accents: 48/48 commands exact,
   32/32 such sentences rejected.

   A second, unconstrained recogniser transcribes the utterance in full. When the grammar hears "Claude" (or "hey
   Claude") at its start, that transcript goes to serve.py, which asks the Anthropic API for one deck action
   ("Claude, go back to the slide about temperature"). The API key stays in serve.py.

   If Vosk cannot load (offline and no local model), the browser's Web Speech API takes over, with on-device
   recognition and phrase boosting where the browser supports them.
   ========================================================================== */
(() => {
'use strict';
const VOSK_JS = 'https://cdn.jsdelivr.net/npm/vosk-browser@0.0.8/dist/vosk.js';
const MODEL_FILE = 'vosk-model-small-en-us-0.15.tar.gz';
const MODELS = ['assets/' + MODEL_FILE, 'https://ccoreilly.github.io/vosk-browser/models/' + MODEL_FILE];   // local copy first

/* the phrases that act when said on their own; FILL words may stand before or after them.
   A deck adds its own in index.html, e.g. window.DECK_PHRASES = { lucky: ["i'm feeling lucky"] }; saying one
   dispatches a 'deck:lucky' event on window for the deck's script to handle. Use words the model knows. */
const PHRASES = {
  next: ['next slide'], prev: ['previous slide', 'go back'], undo: ['run it back'],
  dark: ['dark mode'], light: ['light mode'], pause: ["let's pause here", 'pause here'], resume: ["let's continue"],
  ...(window.DECK_PHRASES || {}),
};
const FILL = ['okay', 'so', 'please', 'now'], WAKE = ['claude', 'hey claude', 'okay claude'];
const LOOKUP = new Map(); for (const [cmd, ps] of Object.entries(PHRASES)) ps.forEach(p => LOOKUP.set(p, cmd));
const GRAMMAR = [...LOOKUP.keys(), ...FILL, ...WAKE, '[unk]'];
const plain = t => t.toLowerCase().replace(/[^a-z ]/g, ' ').replace(/\s+/g, ' ').trim();
const CUSTOM = new Map(Object.entries(window.DECK_PHRASES || {}).flatMap(([cmd, ps]) => ps.map(p => [plain(p), cmd])));

let engine = 'off', status = '', heard = '', model = null, recG = null, recF = null, tap = null, sink = null, ctxRef = null;
let wakeAt = 0, claude = null, rec = null, recOn = false, backoff = 250;
const recent = [];                                   // the last raw results of both recognisers, for the panel and debugging
const keep = (kind, text, conf, words) => { recent.unshift({ kind, text, conf, words, t: Date.now() }); recent.length = Math.min(recent.length, 12); };
const say = s => { status = s; Deck.snap?.refresh?.(); };

/* ---- the verdict on one utterance: a command, the wake word, or nothing.
   g: the grammar's result; f: the free transcript of the same utterance (or null).
   Live audio often starts an utterance with [unk] (a breath, a click, room noise), but a sentence that merely
   contains a phrase goes on after it. So [unk] after or inside the phrase rejects it, and [unk] before it is
   accepted only when the free transcript is about as short as the command (nothing else was said). */
function parse(g, f) {
  // both recognisers agree: the free transcript is exactly a command, and the grammar heard that phrase with nothing after it
  const pf = f ? parseText(f) : null;
  if (pf?.cmd) {
    const gt = ' ' + (g.text || '').trim().replace(/\s+/g, ' ') + ' ';
    const hit = PHRASES[pf.cmd].find(ph => gt.includes(' ' + ph + ' '));
    if (hit && !gt.slice(gt.indexOf(' ' + hit + ' ') + hit.length + 1).includes('[unk]')) return pf;
  }
  let toks = (g.text || '').trim().split(/\s+/).filter(Boolean), lead = 0;
  while (toks[0] === '[unk]') { toks.shift(); lead++; }
  if (!toks.length) return null;
  // the wake word must open both transcripts: the grammar alone sometimes hears "claude" in a sentence ("the gradient…")
  if (toks[0] === 'claude' || ((toks[0] === 'hey' || toks[0] === 'okay') && toks[1] === 'claude')) return !f || parseText(f)?.wake ? { wake: true } : null;
  while (toks.length && FILL.includes(toks[0])) toks.shift();
  while (toks.length && FILL.includes(toks[toks.length - 1])) toks.pop();
  if (!toks.length || toks.includes('[unk]')) return null;
  const conf = Math.min(1, ...(g.result || []).filter(w => w.word !== '[unk]').map(w => w.conf));
  const cmd = LOOKUP.get(toks.join(' '));
  if (!cmd || conf < .8) return null;
  if (lead) {
    const fw = (f || '').toLowerCase().split(/\s+/).filter(w => w && !FILL.includes(w));
    if (!f || fw.length > toks.length + 1) return null;
  }
  return { cmd };
}

/* ---- Vosk */
const loadScript = src => new Promise((ok, fail) => {
  if (window.Vosk) return ok();
  const s = document.createElement('script'); s.src = src; s.onload = ok; s.onerror = () => { s.remove(); fail(new Error('could not load ' + src)); };
  document.head.appendChild(s);
});
async function loadModel() {
  for (const url of MODELS) {
    if (!/^https?:/.test(url)) { try { const r = await fetch(url, { method: 'HEAD' }); if (!r.ok) continue; } catch (e) { continue; } }
    try { return await window.Vosk.createModel(url, -1); } catch (e) { console.warn('voice: model', url, e); }
  }
  throw new Error('no speech model (neither assets/' + MODEL_FILE + ' nor the download)');
}
const TAP = `class Tap extends AudioWorkletProcessor {
  constructor() { super(); this.b = new Float32Array(4096); this.n = 0; }
  process(inputs) { const x = inputs[0] && inputs[0][0];        // no input counts as silence, so utterances always end
    for (let i = 0; i < 128; i++) { this.b[this.n++] = x ? x[i] : 0; if (this.n === 4096) { this.port.postMessage(this.b, [this.b.buffer]); this.b = new Float32Array(4096); this.n = 0; } }
    return true; } }
registerProcessor('voice-tap', Tap);`;
async function startVosk({ ctx, src }) {
  say('loading the offline speech model…');
  const local = await fetch('assets/vosk.js', { method: 'HEAD' }).then(r => r.ok, () => false);   // local copy first (fetch_voice_model.py)
  await loadScript(local ? 'assets/vosk.js' : VOSK_JS);
  model = await loadModel();
  if (engine !== 'starting') { model.terminate(); return; }             // stopped while loading
  const sr = ctx.sampleRate;
  recG = new model.KaldiRecognizer(sr, JSON.stringify(GRAMMAR)); recG.setWords(true);
  recG.on('result', m => onGrammar(m.result));
  recF = new model.KaldiRecognizer(sr);
  recF.on('result', m => onFree(m.result));
  recF.on('partialresult', m => { if (m.result?.partial) { heard = m.result.partial; Deck.snap?.refresh?.(); } });
  await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([TAP], { type: 'text/javascript' })));
  tap = new AudioWorkletNode(ctx, 'voice-tap');
  tap.port.onmessage = e => { const a = e.data; recG?.acceptWaveformFloat(a.slice(), sr); recF?.acceptWaveformFloat(a, sr); };
  sink = ctx.createGain(); sink.gain.value = 0;
  src.connect(tap); tap.connect(sink); sink.connect(ctx.destination);
  engine = 'vosk'; say('');
}
/* the two recognisers finish the same utterance within a few hundred ms of each other, in either order: pair them */
let pendG = null, pendT = 0, decideTimer = 0, lastF = null;
function onGrammar(res) {
  if (!res?.text?.trim()) return;
  keep('grammar', res.text, Math.min(1, ...(res.result || []).map(w => w.conf)), (res.result || []).map(w => [w.word, +(w.end - w.start).toFixed(2)]));
  const now = performance.now();
  // the grammar recogniser sometimes splits one utterance in two ("[unk] claude [unk]", "[unk] slide"); the free
  // transcript covers both, so segments that arrive before it are joined instead of the second replacing the first
  if (pendG && now - pendT < 1500) pendG = { text: pendG.text + ' ' + res.text, result: [...(pendG.result || []), ...(res.result || [])] };
  else pendG = res;
  pendT = now; clearTimeout(decideTimer);
  if (lastF && !lastF.used && pendT - lastF.t < 1200) decide(); else decideTimer = setTimeout(decide, 700);
}
function onFree(res) {
  const text = (res?.text || '').trim(); if (!text) return;
  const t = performance.now();
  keep('free', text); heard = text; lastF = { text, t, used: false };
  if (wakeAt && t - wakeAt < 3000) {                 // the transcript the wake word was waiting for (later segments are part of it)
    wakeAt = 0; lastF.used = true; pendG = null; clearTimeout(decideTimer);
    if (parseText(text)?.wake) askClaude(text);
  } else if (pendG) decide();
  Deck.snap?.refresh?.();
}
function decide() {
  clearTimeout(decideTimer);
  const g = pendG; pendG = null; if (!g) return;
  let f = null; if (lastF && !lastF.used && Math.abs(lastF.t - pendT) < 1500) { f = lastF.text; lastF.used = true; }
  const p = parse(g, f);
  if (!p) return;
  if (p.wake) { if (f) askClaude(f); else wakeAt = performance.now(); return; }      // exactly this utterance, in full
  Deck.snap?.act(p.cmd, f || g.text, 'voice');
}

/* ---- Web Speech fallback: free text, matched strictly (a phrase must be the whole utterance) */
function parseText(t) {
  let w = plain(t);
  if (/^((a|the|uh|um|so) )?(hey |ok |okay )?(claude|cloud|clyde|claud|clod|glaad|glowed)\b/.test(w)) return { wake: true };
  for (let k = 0; k < 2; k++) w = w.replace(/^(okay|ok|alright|so|um+|uh+|er|right|and) /, '');
  w = w.replace(/ (please|thanks|thank you)$/, '').replace(/^(please )/, '').replace(/^(let s |lets |let us )?(go to|on to|onto|switch to|turn on) (the )?/, '');
  const cmd = /^next (slide|slides|side|slight)$/.test(w) ? 'next' : /^(previous|prev) (slide|slides|side)$|^go back$/.test(w) ? 'prev'
    : /^run (it|that) back$/.test(w) ? 'undo' : /^dark ?(mode|mood|mod|more)$/.test(w) ? 'dark' : /^(light|lite|white) ?(mode|mood|mod|more)$/.test(w) ? 'light'
    : /^(let s |lets |let us )?(pause|pause here|paws here|pause it here|pause for now)$/.test(w) ? 'pause'
    : /^(let s |lets |let us )(continue|resume|carry on)$/.test(w) ? 'resume'
    : CUSTOM.get(w) || null;
  return cmd ? { cmd } : null;
}
async function startWebSpeech({ stream, micPerm, keep }) {
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SR) throw new Error('no offline model and no Web Speech API in this browser (Chrome or Safari have it)');
  rec = new SR(); rec.continuous = true; rec.interimResults = true; rec.lang = 'en-US'; rec.maxAlternatives = 3;
  // on-device recognition and phrase boosting, where the browser has them
  try { if ('processLocally' in rec && SR.available && await SR.available({ langs: ['en-US'], processLocally: true }) === 'available') rec.processLocally = true; } catch (e) { /* not supported */ }
  try { if (window.SpeechRecognitionPhrase && 'phrases' in rec) rec.phrases = [...LOOKUP.keys(), 'claude'].map(p => new window.SpeechRecognitionPhrase(p, 3)); } catch (e) { /* not supported */ }
  let pend = 0, fired = new Set(), gen = 0;
  rec.onresult = e => {
    clearTimeout(pend);
    for (let i = e.resultIndex; i < e.results.length; i++) {
      const r = e.results[i], alts = Array.from(r, a => a.transcript), key = gen + ':' + i;
      heard = alts[0].trim(); backoff = 250;
      const p = alts.map(parseText).find(Boolean); if (!p || fired.has(key)) continue;
      const fire = () => { fired.add(key); p.wake ? (r.isFinal && askClaude(heard)) : Deck.snap?.act(p.cmd, heard, 'voice'); };
      if (r.isFinal) fire(); else if (!p.wake) pend = setTimeout(fire, 900);
    }
    Deck.snap?.refresh?.();
  };
  rec.onerror = e => {
    if (e.error === 'not-allowed' || e.error === 'service-not-allowed') { say('speech recognition is blocked for this page'); recOn = false; }
    else if (e.error === 'network') { say('speech recognition needs an internet connection'); backoff = 4000; }
    else if (e.error === 'audio-capture') say('no microphone for speech recognition');
  };
  const begin = () => {
    const tr = stream?.getAudioTracks()[0];
    try { tr && tr.readyState === 'live' ? rec.start(tr) : rec.start(); }
    catch (e) { if (e.name !== 'InvalidStateError') { try { rec.start(); } catch (err) { /* already running */ } } }
  };
  // Chrome ends recognition after pauses; restart it, but only when the permission is remembered (else it would ask again)
  rec.onend = () => {
    if (!recOn) return;
    if (micPerm() !== 'granted') { recOn = false; say('paused: restarting it would make the browser ask for the microphone again. ' + keep); return; }
    setTimeout(() => { if (recOn) { gen++; begin(); } }, backoff);
  };
  recOn = true; begin();
  engine = rec.processLocally ? 'web speech (on device)' : 'web speech'; say('');
}

/* ---- Claude: serve.py relays the request to the Anthropic API and returns one action */
if (location.protocol !== 'file:') fetch('claude/status').then(r => (r.ok ? r.json() : null)).then(j => { claude = j; Deck.snap?.refresh?.(); }).catch(() => {});   // only serve.py has it
const titleOf = s => s.dataset.title || s.querySelector('h1, h2')?.textContent.trim() || s.id;
async function askClaude(utterance) {
  if (!claude?.enabled) { Deck.snap?.note(false, `“${utterance}”: Claude control is off (serve.py needs ANTHROPIC_API_KEY)`); return; }
  Deck.snap?.thinking(true);
  const slides = Deck.slides.map((s, i) => ({ n: i + 1, id: s.id, title: titleOf(s), section: s.dataset.kicker || s.dataset.sec || '', steps: s._steps,
    notes: (s.querySelector('aside.notes')?.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 200) }));
  const cur = Deck.slides[Deck.idx];
  const theme = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  try {
    const r = await fetch('claude/command', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ utterance, slides, theme, current: { n: Deck.idx + 1, title: titleOf(cur), step: Deck.step, steps: cur._steps } }) });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || 'HTTP ' + r.status);
    Deck.snap?.claudeAct(j.action, j.input || {}, utterance);
  } catch (e) { Deck.snap?.note(false, `Claude: ${e.message}`); }
  finally { Deck.snap?.thinking(false); }
}

/* ---- start / stop, called by snap.js once it has the microphone */
async function start(o) {
  if (engine !== 'off') return;
  engine = 'starting'; ctxRef = o.ctx;
  try { await startVosk(o); }
  catch (e) {
    console.warn('voice: offline recogniser unavailable, using Web Speech', e);
    if (engine !== 'starting') return;
    try { await startWebSpeech(o); } catch (e2) { engine = 'off'; say(e2.message); }
  }
}
function stop() {
  engine = 'off'; recOn = false; wakeAt = 0;
  try { rec?.stop(); } catch (e) { /* not running */ }
  try { tap?.disconnect(); sink?.disconnect(); } catch (e) { /* already gone */ }
  try { recG?.remove(); recF?.remove(); model?.terminate(); } catch (e) { /* already gone */ }
  rec = recG = recF = tap = sink = model = null; status = ''; heard = '';
}
function describe() {
  const c = claude?.enabled ? ` · Claude: on (${claude.model})` : '';
  if (engine === 'off') return 'Voice: off. Phrases: “next slide”, “previous slide”, “run it back”, “dark/light mode please”, “let’s pause here”, “let’s continue”' + (claude?.enabled ? ', or “Claude, …”' : '') + '.';
  if (engine === 'starting') return 'Voice: ' + (status || 'starting…');
  return `Voice: ${engine === 'vosk' ? 'offline recogniser' : engine}${c}${status ? ' · ' + status : ''}${heard ? ` · heard “${heard.slice(-60)}”` : ''}`;
}
Deck.voice = { start, stop, describe, parse, parseText, GRAMMAR, recent, get engine() { return engine; } };
})();
