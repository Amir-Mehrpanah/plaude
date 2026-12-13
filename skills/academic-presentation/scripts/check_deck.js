/* check_deck.js — paste into the page (e.g. a browser javascript tool) with the deck open.
   Synchronous on purpose: a hidden/background browser pane throttles timers and
   requestAnimationFrame, so awaits and setTimeout can stall a test script.

   It visits every slide and every build, ticks each slide's frame() a few times,
   and returns JSON with:
     errors     — exceptions thrown by hooks (init/enter/step/frame)
     multiLine  — slides whose <h2> title wraps to more than one line
     outside    — text boxes that leave the safe area (x 80..1520, bottom < 852)
     slowFrames — slides whose frame() costs more than 2 ms on average
   Run it, fix what it reports, run it again. */
(() => {
  const errors = [], outside = [], slow = [];
  const oe = console.error; console.error = (...a) => { errors.push(a.map(String).join(' ')); oe(...a); };
  const st = Deck.stage.getBoundingClientRect(), k = st.width / 1600;
  const SEL = '.lbl, h2, .sub, .takeaway, .chip, .item, .pt, .tk li, .ag-d, .eq, .tag, .card-text, .next-tag';
  let t = performance.now();
  for (let i = 0; i < Deck.slides.length; i++) {
    const s = Deck.slides[i], h = Deck.hooks[s.id];
    for (let n = 0; n <= s._steps; n++) {
      Deck.go(i, n);
      for (let f = 0; f < 3; f++) { t += 16.7; try { h?.frame?.(t, 16.7, s); } catch (e) { errors.push(`${s.id}: ${e.message}`); } }
    }
    if (h?.frame) {
      const t0 = performance.now();
      for (let f = 0; f < 30; f++) { t += 16.7; try { h.frame(t, 16.7, s); } catch (e) { /* reported above */ } }
      const ms = (performance.now() - t0) / 30;
      if (ms > 2) slow.push(`${s.id}: ${ms.toFixed(2)} ms/frame`);
    }
    s.querySelectorAll(SEL).forEach(e => {
      const r = e.getBoundingClientRect();
      if (!r.width || getComputedStyle(e).opacity === '0') return;
      const x0 = (r.left - st.left) / k, x1 = (r.right - st.left) / k, y1 = (r.bottom - st.top) / k;
      if (x0 < 80 || x1 > 1520 || y1 > 852) outside.push(`${s.id} [${e.textContent.trim().slice(0, 32)}] x0=${x0 | 0} x1=${x1 | 0} bottom=${y1 | 0}`);
    });
  }
  console.error = oe;
  const multiLine = Deck.slides.filter(s => { const h2 = s.querySelector('h2'); return h2 && Math.round(h2.offsetHeight / parseFloat(getComputedStyle(h2).lineHeight)) > 1; }).map(s => s.id);
  const hookErrors = Object.keys(Deck.hooks).filter(id => Deck.hooks[id]._err);
  Deck.go(0, 0);
  return JSON.stringify({ slides: Deck.slides.length, errors, hookErrors, multiLine, outside, slowFrames: slow }, null, 1);
})();
