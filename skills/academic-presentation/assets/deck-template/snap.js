/* ==========================================================================
   snap.js — advance the deck by snapping your fingers (microphone)
   s = listen / stop · S = calibration panel (levels, last sounds, sensitivity, slide changes)
   This file owns the microphone, detects snaps, and executes every sound command; voice.js (loaded alongside)
   recognises the spoken phrases and "Claude, …" requests and calls act() / claudeAct() here. "Let's pause here"
   makes snaps and spoken commands do nothing until "let's continue".
   ========================================================================== */
'use strict';

/* RBJ biquad, 'hp' or 'lp' */
function snapBiquad(type, f, q, sr) {
  const w = 2 * Math.PI * f / sr, c = Math.cos(w), al = Math.sin(w) / (2 * q), a0 = 1 + al;
  const b = type === 'hp' ? [(1 + c) / 2, -(1 + c), (1 + c) / 2] : [(1 - c) / 2, 1 - c, (1 - c) / 2];
  return { b0: b[0] / a0, b1: b[1] / a0, b2: b[2] / a0, a1: -2 * c / a0, a2: (1 - al) / a0, x1: 0, x2: 0, y1: 0, y2: 0 };
}
function snapRun(f, x) { const y = f.b0 * x + f.b1 * f.x1 + f.b2 * f.x2 - f.a1 * f.y1 - f.a2 * f.y2; f.x2 = f.x1; f.x1 = x; f.y2 = f.y1; f.y1 = y; return y; }

/* A finger snap is short, sharp and bright. Per block of samples it tracks the energy above 2 kHz (h) and below
   700 Hz (l). A candidate starts when h jumps within a few ms far above its noise floor; ~85 ms later it is judged:
     over   — peak above the noise floor (loud enough)
     lead   — peak above the 100 ms before it (not a consonant inside running speech)
     tone   — high band over the low band it added (plosive + vowel, knocks, coughs and most claps are dull)
     decay  — how far it has died 37–70 ms after the peak (fricatives and hums go on)
     width  — time spent within 10 dB of the peak (a snap is a few ms)
     alone  — no second click 40–350 ms later (a key makes two, press and release; typing makes many)
   The verdict comes ~0.35 s after the snap.                                                            */
class SnapDetector {
  constructor(sr, sens = .5) {
    this.sr = sr; this.W = Math.round(.085 * sr / 128); this.P = Math.round(.1 * sr / 128) + 4;
    this.HOLD = Math.round(.35 * sr / 128); this.GAP = Math.round(.04 * sr / 128);
    this.h = [snapBiquad('hp', 2000, .707, sr), snapBiquad('hp', 2000, .707, sr)];
    this.l = [snapBiquad('lp', 700, .707, sr), snapBiquad('lp', 700, .707, sr)];
    this.hist = new Float64Array(this.P); this.histL = new Float64Array(this.P); this.hi = 0; this.floor = 1e-9; this.cand = null; this.dead = 0; this.last = 0; this.warm = Math.round(.4 * sr / 128);
    this.setSens(sens);
  }
  setSens(s) {
    this.sens = s = Math.max(0, Math.min(1, s));
    this.overDb = 26 - 12 * s; this.leadDb = 18 - 8 * s; this.toneDb = 6 - 6 * s; this.decDb = 10 - 5 * s; this.wideMs = 28 + 30 * s;
  }
  push(x) {
    let eh = 0, el = 0;
    for (let i = 0; i < x.length; i++) {
      const v = x[i], h = snapRun(this.h[1], snapRun(this.h[0], v)), l = snapRun(this.l[1], snapRun(this.l[0], v));
      eh += h * h; el += l * l;
    }
    eh /= x.length; el /= x.length; this.last = eh;
    const P = this.P, at = k => this.hist[(this.hi + P - k) % P], atL = k => this.histL[(this.hi + P - k) % P];   // k blocks ago
    let ev = null;
    if (this.warm > 0) this.warm--;
    else if (this.cand) {
      const c = this.cand; c.k++;
      if (c.h.length < this.W) { c.h.push(eh); c.l.push(el); }
      // a second sharp click soon after: a key (press and release) or typing, not a snap
      if (c.k <= 6) c.pk = Math.max(c.pk, eh);
      if (c.k > this.GAP && eh > c.pk * .01 && eh > 2 * el && eh > 6 * Math.max(at(1), at(2))) c.after++;   // bright, and within 20 dB of the snap
      if (c.k >= this.HOLD) { ev = this.judge(c); this.cand = null; this.dead = Math.round((ev.ok ? .3 : .02) * this.sr / 128); }
    } else if (this.dead > 0) this.dead--;
    else if (eh > 1e-9 && eh > this.floor * Math.pow(10, (this.overDb - 4) / 10) && eh > 6 * Math.max(at(1), at(2))) {
      let pre = 0, preL = 0; for (let k = 3; k < P; k++) { pre += at(k); preL += atL(k); }
      this.cand = { h: [eh], l: [el], pre: pre / (P - 3), preL: preL / (P - 3), floor: this.floor, k: 0, after: 0, pk: eh };
    }
    // the noise floor: falls quickly, rises slowly (so a snap never lifts it much)
    this.floor = eh < this.floor ? this.floor * .8 + eh * .2 : Math.min(this.floor * 1.002, Math.max(this.floor, eh));
    this.hist[this.hi] = eh; this.histL[this.hi] = el; this.hi = (this.hi + 1) % P;
    return ev;
  }
  judge(c) {
    const H = c.h, L = c.l, db = v => 10 * Math.log10(v + 1e-20);
    let pk = 0, pi = 0; for (let i = 0; i < 6; i++) if (H[i] > pk) { pk = H[i]; pi = i; }
    let hs = 0, ls = 0, wide = 0; for (let i = 0; i < H.length; i++) { hs += H[i]; ls += L[i]; if (H[i] > pk / 10) wide++; }
    const a = pi + Math.round(.037 * this.sr / 128), b = Math.min(H.length, pi + Math.round(.07 * this.sr / 128));
    let tail = 0; for (let i = a; i < b; i++) tail += H[i]; tail /= Math.max(1, b - a);
    // brightness counts only the low band this sound added (a snap over running speech is still a snap)
    const exL = Math.max(ls - c.preL * H.length, .1 * ls);
    const f = { over: db(pk) - db(c.floor), lead: db(pk) - db(c.pre), tone: db(hs) - db(exL), decay: db(pk) - db(tail), width: wide * 128 / this.sr * 1000 };
    f.why = f.over < this.overDb ? 'too quiet' : f.lead < this.leadDb ? 'inside other sound' : f.tone < this.toneDb ? 'too dull' : f.decay < this.decDb || f.width > this.wideMs ? 'too long' : c.after ? 'two clicks (a key?)' : null;
    f.ok = !f.why;
    return f;
  }
}

if (typeof window !== 'undefined') (() => {
  const KEY = 'deck-snap', SKEY = 'deck-snap-sens';
  let lastInput = -1e9;
  ['keydown', 'pointerdown', 'wheel'].forEach(t => addEventListener(t, () => { lastInput = performance.now(); }, { capture: true, passive: true }));
  let ctx = null, node = null, stream = null, state = 'off', sens = .5, ind = null, panel = null, log = [], lvl = null;
  try { const v = localStorage.getItem(SKEY); if (v != null) sens = +v; } catch (e) { /* storage unavailable */ }
  const save = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* storage unavailable */ } };
  const WORKLET = `${snapBiquad}\n${snapRun}\n${SnapDetector}
    class SnapProc extends AudioWorkletProcessor {
      constructor(o) { super(); this.d = new SnapDetector(sampleRate, o.processorOptions.sens); this.k = 0; this.mx = 0;
        this.port.onmessage = e => { if (e.data.sens != null) this.d.setSens(e.data.sens); }; }
      process(inputs) {
        const x = inputs[0] && inputs[0][0]; if (!x) return true;
        const ev = this.d.push(x); if (ev) this.port.postMessage(Object.assign({ type: 'cand' }, ev));
        this.mx = Math.max(this.mx, this.d.last);
        if (++this.k >= 16) { this.port.postMessage({ type: 'level', h: this.mx, floor: this.d.floor, over: this.d.overDb }); this.k = 0; this.mx = 0; }
        return true;
      }
    }
    registerProcessor('snap-detector', SnapProc);`;

  // say what actually went wrong, and where to fix it
  const explain = (e, step) => {
    const n = e?.name || '', m = e?.message || String(e);
    if (n === 'NotAllowedError' || n === 'SecurityError') return /system/i.test(m)
      ? 'Microphone blocked by macOS: System Settings → Privacy & Security → Microphone → allow this browser'
      : 'Microphone blocked for this page: allow it in the address bar (site settings)';
    if (n === 'NotFoundError' || n === 'OverconstrainedError') return 'No microphone found';
    if (n === 'NotReadableError' || n === 'AbortError') return 'Microphone busy or blocked by the system (another app, or System Settings → Privacy → Microphone)';
    if (n === 'insecure') return 'The microphone needs https or localhost: open the deck from http://localhost';
    return `Microphone unavailable (${step}: ${n ? n + ': ' : ''}${m})`;
  };
  let lastErr = '';
  // the same detector on the main thread, for browsers or pages where the AudioWorklet will not load (e.g. file://)
  const mainThread = c => {
    const sp = c.createScriptProcessor(1024, 1, 1), d = new SnapDetector(c.sampleRate, sens);
    let k = 0, mx = 0;
    sp.onaudioprocess = e => {
      const x = e.inputBuffer.getChannelData(0);
      for (let i = 0; i + 128 <= x.length; i += 128) {
        const ev = d.push(x.subarray(i, i + 128)); if (ev) onMsg({ type: 'cand', ...ev });
        mx = Math.max(mx, d.last);
        if (++k >= 16) { onMsg({ type: 'level', h: mx, floor: d.floor, over: d.overDb }); k = 0; mx = 0; }
      }
    };
    sp.port = { postMessage: m => { if (m.sens != null) d.setSens(m.sens); } };
    return sp;
  };
  async function start() {
    if (state !== 'off') return;
    setState('wait'); lastErr = '';
    let step = 'microphone';
    try {
      if (!navigator.mediaDevices?.getUserMedia) throw Object.assign(new Error('no mediaDevices'), { name: 'insecure' });
      const AC = window.AudioContext || window.webkitAudioContext;
      ctx = new AC(); ctx.resume?.().catch(() => {});      // made during the key press, so it is allowed to start
      const gum = audio => navigator.mediaDevices.getUserMedia({ audio });
      try { stream = await gum({ echoCancellation: false, noiseSuppression: false, autoGainControl: false }); }
      catch (e) { if (e.name === 'NotAllowedError' || e.name === 'SecurityError') throw e; stream = await gum(true); }
      step = 'audio';
      let src;
      try { src = ctx.createMediaStreamSource(stream); }
      catch (e) {                                          // e.g. Firefox: the context must match the microphone's sample rate
        const sr = stream.getAudioTracks()[0]?.getSettings?.().sampleRate;
        ctx.close().catch(() => {}); ctx = new AC(sr ? { sampleRate: sr } : undefined); src = ctx.createMediaStreamSource(stream);
      }
      const mute = ctx.createGain(); mute.gain.value = 0; mute.connect(ctx.destination);
      try {
        if (!ctx.audioWorklet) throw new Error('no AudioWorklet');
        await ctx.audioWorklet.addModule(URL.createObjectURL(new Blob([WORKLET], { type: 'text/javascript' })));
        node = new AudioWorkletNode(ctx, 'snap-detector', { processorOptions: { sens } });
        node.port.onmessage = e => onMsg(e.data);
      } catch (e) {
        console.warn('snap: AudioWorklet unavailable, listening on the main thread instead', e);
        node = mainThread(ctx);
      }
      src.connect(node); node.connect(mute);
      if (ctx.state !== 'running') { const go = () => ctx?.resume(); addEventListener('pointerdown', go, { once: true }); addEventListener('keydown', go, { once: true }); }
      // if the microphone stops (permission withdrawn, device unplugged), say so instead of going quietly deaf
      stream.getAudioTracks()[0]?.addEventListener('ended', () => { if (state === 'on') { stop(true); lastErr = 'The microphone stopped. Press s to listen again. ' + KEEP; Deck.toast(lastErr, 8000); renderPanel(); } });
      await watchPerm();
      setState('on'); save(KEY, '1');
      Deck.voice?.start({ ctx, src, stream, micPerm: () => micPerm, keep: KEEP });
      Deck.toast(location.protocol === 'file:' ? 'Listening. ' + KEEP : 'Listening for snaps and voice', location.protocol === 'file:' ? 8000 : 1800);
    } catch (err) {
      console.warn('snap:', err); stop(true);
      lastErr = explain(err, step); Deck.toast(lastErr, 7000); renderPanel();
    }
  }
  /* failsafe: "let's pause here" stops snaps and spoken commands from doing anything until "let's continue"
     (keys and clicks still work) */
  let paused = false;
  function setPaused(p) {
    paused = p; ind.classList.toggle('paused', p); renderPanel();
    Deck.toast(p ? 'Sound control paused · say “let’s continue”' : 'Sound control on', p ? 4000 : 1800);
  }
  function stop(quiet) {
    if (paused) { paused = false; ind.classList.remove('paused'); }
    Deck.voice?.stop();
    stream?.getTracks().forEach(t => t.stop()); ctx?.close().catch(() => {});
    if (node) node.onaudioprocess = null;
    ctx = node = stream = null; setState('off');
    if (!quiet) { save(KEY, '0'); Deck.toast('Snaps off'); }
  }
  function setState(s) { state = s; ind.dataset.state = s; renderPanel(); }
  function onMsg(m) {
    if (m.type === 'level') { lvl = m; if (panel.classList.contains('open')) meter(); return; }
    if (m.ok && performance.now() - lastInput < 650) { m.ok = false; m.why = 'a key or click'; }
    if (m.ok && !Deck.focused()) { m.ok = false; m.why = 'deck window not in front'; }
    if (m.ok && paused) { m.ok = false; m.why = 'paused (say “let’s continue”)'; }
    if (m.ok && performance.now() - (Deck.lastAuto || -1e9) < 1000) { m.ok = false; m.why = 'build just appeared'; }
    log.unshift({ ...m, t: Date.now() }); log.length = Math.min(log.length, 7);
    if (m.ok) {
      ind.classList.remove('hit'); void ind.offsetWidth; ind.classList.add('hit');
      if (!panel.classList.contains('open') && !document.querySelector('.overlay.open'))
        Deck.via(`snap (loud +${m.over.toFixed(0)}, lead +${m.lead.toFixed(0)}, bright ${m.tone.toFixed(0)}, ${m.width.toFixed(0)} ms)`, Deck.next);
    }
    if (panel.classList.contains('open')) renderPanel();
  }
  const dB = v => 10 * Math.log10(v + 1e-20);
  function meter() {
    if (!lvl) return;
    const lo = -100, hi = -10, pct = v => Math.max(0, Math.min(100, (v - lo) / (hi - lo) * 100));
    panel.querySelector('.bar i').style.width = pct(dB(lvl.h)) + '%';
    panel.querySelector('.bar b').style.left = pct(dB(lvl.floor) + lvl.over) + '%';
  }
  function renderPanel() {
    if (!panel) return;
    panel.querySelector('.st').textContent = state === 'on' ? (paused ? 'paused · say “let’s continue”' : 'listening') : state === 'wait' ? 'asking for the microphone…' : 'off';
    panel.querySelector('.err').textContent = state === 'off' ? lastErr : '';
    const hm = d => d.toTimeString().slice(0, 8);
    panel.querySelector('.moves').innerHTML = Deck.moves.length ? '<div class="h">Slide changes</div>' + Deck.moves.slice(0, 6).map(m => `<div><span>${hm(m.t)} · ${m.from + 1} → ${m.to + 1}</span><span>${m.cause}</span></div>`).join('') : '';
    panel.querySelector('.voice').textContent = Deck.voice ? Deck.voice.describe() : 'Voice: voice.js is not loaded';
    panel.querySelector('.tog').textContent = state === 'off' ? 'start listening' : 'stop';
    const n = v => (v >= 0 ? '+' : '') + v.toFixed(0);
    panel.querySelector('.log').innerHTML = log.length ? log.map(e => e.voice ? `<div class="${e.ok ? 'ok' : 'no'}"><span>${e.ok ? '✓' : '✗'} ${e.text}</span><span>voice</span></div>` : `<div class="${e.ok ? 'ok' : 'no'}"><span>${e.ok ? '✓ snap' : '✗ ' + e.why}</span>
      <span>loud ${n(e.over)} · lead ${n(e.lead)} · bright ${n(e.tone)} · decay ${n(e.decay)} dB · ${e.width.toFixed(0)} ms</span></div>`).join('')
      : '<div class="muted">Snap a few times: each snap should get a ✓. Talk, clap, type, knock: they should get ✗.</div>';
  }
  function togglePanel(force) {
    const open = force ?? !panel.classList.contains('open');
    panel.classList.toggle('open', open);
    if (open) { renderPanel(); meter(); }
  }
  function build() {
    ind = U.html('div', { id: 'snapind', title: 'Finger snaps (s · S)' }, document.getElementById('chrome'));
    ind.dataset.state = 'off';
    panel = U.html('div', { id: 'snappanel', cls: 'overlay' }, document.body);
    panel.innerHTML = `<div class="box"><h3>Finger snaps <span class="st"></span></h3>
      <div class="err"></div>
      <div class="voice"></div>
      <div class="bar"><i></i><b title="threshold"></b></div>
      <label class="sens">strict <input type="range" min="0" max="100" value="${Math.round(sens * 100)}" aria-label="sensitivity"> lenient</label>
      <div class="log"></div>
      <div class="moves"></div>
      <div class="row"><button class="tog"></button><span class="muted">s: listen / stop · S or esc: close</span></div></div>`;
    panel.addEventListener('click', e => { if (e.target === panel) togglePanel(false); });
    panel.querySelector('.tog').addEventListener('click', () => (state === 'off' ? start() : stop()));
    panel.querySelector('input').addEventListener('input', e => { sens = e.target.value / 100; save(SKEY, sens); node?.port.postMessage({ sens }); });
    addEventListener('keydown', e => { if (e.key === 'Escape' && panel.classList.contains('open')) togglePanel(false); });
    // listening was on last time: resume (the browser remembers the permission)
    let was = '0'; try { was = localStorage.getItem(KEY) || '0'; } catch (e) { /* storage unavailable */ }
    if (was === '1') start();
  }
  /* every sound command lands here: a spoken phrase (from voice.js) or Claude's choice of action */
  let lastCmd = -1e9;
  const SAID = { next: '“next slide”', prev: '“previous slide”', undo: '“run it back”', dark: '“dark mode please”', light: '“light mode please”',
    pause: '“let’s pause here”', resume: '“let’s continue”' };
  const BUILTIN = new Set(['next', 'prev', 'undo', 'dark', 'light', 'pause', 'resume']);
  function note(ok, text) { log.unshift({ ok, voice: true, text, t: Date.now() }); log.length = Math.min(log.length, 7); renderPanel(); }
  const flash = () => { ind.classList.remove('hit'); void ind.offsetWidth; ind.classList.add('hit'); };
  function act(cmd, heard) {
    const now = performance.now(); if (now - lastCmd < 1200) return; lastCmd = now;
    const said = SAID[cmd] || `“${window.DECK_PHRASES?.[cmd]?.[0] || cmd}”`;
    if (!Deck.focused()) return note(false, `${said}: deck window not in front`);
    if (cmd === 'pause' || cmd === 'resume') { setPaused(cmd === 'pause'); return note(true, said); }
    if (paused) return note(false, `${said}: paused`);
    note(true, said); flash();
    if (cmd === 'dark' || cmd === 'light') Deck.setTheme(cmd);
    else if (!BUILTIN.has(cmd)) dispatchEvent(new CustomEvent('deck:' + cmd, { detail: { heard } }));   // a deck's own phrase (DECK_PHRASES)
    else if (!panel.classList.contains('open') && !document.querySelector('.overlay.open')) {
      if (cmd === 'undo') Deck.runBack();
      else Deck.via(`voice ${said}`, () => { if (cmd === 'next') Deck.go(Deck.idx + 1, 0); else if (Deck.idx > 0) Deck.go(Deck.idx - 1, Deck.slides[Deck.idx - 1]._steps); });
    }
  }
  function claudeAct(action, inp, utterance) {
    if (!Deck.focused()) return note(false, `Claude: deck window not in front`);
    if (paused) return note(false, `Claude: paused`);
    const via = `Claude, “${utterance}”`, N = Deck.slides.length, name = i => `${i + 1} · ${Deck.slides[i].dataset.title || Deck.slides[i].id}`;
    if (action === 'go_to_slide') {
      const i = Math.max(0, Math.min(N - 1, (inp.slide | 0) - 1));
      Deck.via(via, () => Deck.go(i, inp.build === 'last' ? Deck.slides[i]._steps : 0)); note(true, `Claude → ${name(i)}`);
    } else if (action === 'step') {
      const back = inp.direction === 'previous';
      Deck.via(via, () => (inp.unit === 'slide' ? Deck.go(Deck.idx + (back ? -1 : 1), 0) : back ? Deck.prev() : Deck.next()));
      note(true, `Claude: ${inp.direction} ${inp.unit}`);
    } else if (action === 'set_theme') { Deck.setTheme(inp.theme === 'dark' ? 'dark' : 'light'); note(true, `Claude: ${inp.theme} theme`); }
    else if (action === 'replay_slide') { Deck.replay(); note(true, 'Claude: replay slide'); }
    else return note(false, `Claude: ${inp.reason || 'nothing to do'} (“${utterance}”)`);
    flash();
  }
  const thinking = on => ind?.classList.toggle('thinking', on);

  // whether the browser will remember the microphone for this page (and so never ask again mid-talk)
  let micPerm = 'unknown';
  const KEEP = location.protocol === 'file:' ? 'The deck is open as a file, which browsers never remember: open it with start-deck.command (http://localhost:8765).'
    : 'Allow the microphone for this site permanently (address bar → site settings → Microphone → Allow).';
  const watchPerm = () => navigator.permissions?.query({ name: 'microphone' }).then(p => {
    micPerm = p.state;
    p.onchange = () => { micPerm = p.state; if (p.state !== 'granted' && state === 'on') Deck.toast('Microphone permission was withdrawn. ' + KEEP, 8000); };
  }).catch(() => { micPerm = 'unknown'; });
  function stopVoice() { recOn = false; clearTimeout(pend); try { rec?.stop(); } catch (e) { /* not running */ } rec = null; }

  Deck.snap = { start, stop, toggle: () => (state === 'off' ? start() : stop()), panel: togglePanel, get state() { return state; },
    act, claudeAct, note, thinking, refresh: () => { if (panel?.classList.contains('open')) renderPanel(); } };
  if (document.getElementById('chrome')) build(); else document.addEventListener('DOMContentLoaded', () => setTimeout(build));   // after the deck has built its chrome
})();
