/* ==========================================================================
   slides-contrastive.js — §5 contrastive methods
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, trap, flow } = U;
const PAL = ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl', '--c-pre'];
const NEG = ['🐈', '🚗', '🌻', '🍎', '⛵', '🦊', '🎸', '🚲'];
const at = (el, o) => { for (const k in o) el.setAttribute(k, typeof o[k] === 'number' ? o[k].toFixed(1) : o[k]); };
const onCircle = (c, R, a) => [c[0] + R * Math.cos(a), c[1] - R * Math.sin(a)];
/* arc arrow along a circle from angle a0 to a1 */
const arcD = (c, R, a0, a1) => {
  const p0 = onCircle(c, R, a0), p1 = onCircle(c, R, a1), sweep = a1 > a0 ? 0 : 1;
  return `M${p0[0].toFixed(1)},${p0[1].toFixed(1)} A${R},${R} 0 0 ${sweep} ${p1[0].toFixed(1)},${p1[1].toFixed(1)}`;
};

/* InfoNCE on angles (2-D unit vectors): returns gradient wrt angles and mean loss */
function nceGrad(th, pos, cand, tau) {
  const n = th.length, g = new Array(n).fill(0); let L = 0;
  for (let a = 0; a < n; a++) {
    const C = cand(a), s = C.map(k => Math.cos(th[a] - th[k]) / tau), w = U.softmax(s);
    L += -Math.log(Math.max(1e-12, w[C.indexOf(pos[a])]));
    C.forEach((k, j) => {
      const dl = (w[j] - (k === pos[a] ? 1 : 0)) / tau, sn = Math.sin(th[a] - th[k]);
      g[a] -= dl * sn; g[k] += dl * sn;
    });
  }
  return { g, L: L / n };
}

/* a "train, hold, scramble" loop over angles */
function trainer(n, pos, cand, tau, seed, o = {}) {
  const r = U.rng(seed), LR = o.lr ?? .035, CLIP = o.clip ?? 6, TRAIN = o.train ?? 4500, HOLD = o.hold ?? 2200, SCR = o.scramble ?? 1100;
  const T = { th: Array.from({ length: n }, () => r() * 6.28), from: null, to: null, ph: 'train', t0: 0, L: 0,
    reset(t) { T.from = T.th.slice(); T.to = T.th.map(() => r() * 6.28); T.ph = 'scramble'; T.t0 = t; },
    tick(t, dt, active, onScramble) {
      if (!active) { T.ph = 'train'; T.t0 = t; T.L = nceGrad(T.th, pos, cand, tau).L; return; }
      if (T.ph === 'scramble') {
        const e = U.ease(U.clamp((t - T.t0) / SCR));
        T.th = T.from.map((a, i) => a + U.wrap(T.to[i] - a) * e);
        if (e >= 1) { T.ph = 'train'; T.t0 = t; }
      } else {
        const { g, L } = nceGrad(T.th, pos, cand, tau); T.L = L;
        const lr = LR * Math.min(dt, 34) / 16.7;
        T.th = T.th.map((a, i) => a - lr * U.clamp(g[i], -CLIP, CLIP));
        if (T.ph === 'train' && t - T.t0 > TRAIN) { T.ph = 'hold'; T.t0 = t; }
        if (T.ph === 'hold' && t - T.t0 > HOLD) { T.reset(t); onScramble?.(); }
      }
    } };
  return T;
}

/* ------------------------------------------------------------- pullpush -- */
/* Builds 0–2: one anchor on the circle. Everything moves continuously along the anchor's InfoNCE gradient: the
   positive is pulled with (1 − p⁺), each negative is pushed with its softmax weight p_k (the closest, hardest
   negatives hardest), and the negatives also spread among themselves. Arrow lengths are those forces. Every few
   seconds the positive gets a new view and drifts off, and the farthest negative is swapped for a new image
   near the anchor, so the forces keep acting without any reset.
   Build 3: the figure moves left and the same toy encoder is trained twice, with the pull alone and with
   pull + push. Its only weight is a scale shared by all images, so the pull alone shrinks it to zero. */
Deck.register('pullpush', (() => {
  const C = [704, 326], R = 230, A = Math.PI, tau = .25, r = U.rng(3), NN = 5, TS = 66;
  const N0 = [0.55, 0.85, 1.15, 1.45, 1.75].map(d => A + d);
  let main, anc, pos, negs = [], halo = [], arrP, arrN = [], chP, chN = [], lblP = [], stepN = 0;
  let thP = A - 2.1, thN = N0.slice(), nsc = [1, 1, 1, 1, 1], kickP = null, swap = null, lastP = 0, lastN = 0, emo = 5;
  // the two toy runs (build 3)
  const CN = 8, ctau = .3, S0 = .55, CC = [[996, 330], [1268, 330]], CR = 112;
  const ca = Array.from({ length: CN }, (_, i) => -Math.PI + 2 * Math.PI * (i + .5) / CN + (r() - .5) * .3);
  const noise = () => Array.from({ length: 2 * CN }, () => .16 * U.gauss(r));
  let nA = noise(), nB = noise(), augT = 0, cA = [], cs = [S0, S0], cpts = [[], []], cch = [[], []], res = [], c0 = 0;
  const lossPull = s => { let L = 0; for (let i = 0; i < CN; i++) L += 1 - Math.cos(s * (cA[i] - cA[i + CN])); return L / CN; };
  const lossNce = s => {
    let L = 0;
    for (let i = 0; i < 2 * CN; i++) {
      const p = i < CN ? i + CN : i - CN; let m = -1e9, Z = 0;
      for (let k = 0; k < 2 * CN; k++) if (k !== i) m = Math.max(m, Math.cos(s * (cA[i] - cA[k])) / ctau);
      for (let k = 0; k < 2 * CN; k++) if (k !== i) Z += Math.exp(Math.cos(s * (cA[i] - cA[k])) / ctau - m);
      L -= Math.cos(s * (cA[i] - cA[p])) / ctau - m - Math.log(Z);
    }
    return L / (2 * CN);
  };
  const grad = (f, s) => (f(s + 1e-4) - f(s - 1e-4)) / 2e-4;
  const place = (tl, x, y, k = 1) => { tl.el.style.transform = `translate(${(x - tl.size / 2).toFixed(1)}px, ${(y - tl.size / 2).toFixed(1)}px) scale(${k.toFixed(3)})`; };
  return {
    init(s) {
      const fig = s.querySelector('.fig');
      main = U.html('div', { cls: 'abs pp-main' }, fig);
      const g = svg('svg', { viewBox: '0 0 1408 620' }, main);
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, g);
      label(main, C[0], C[1] + R + 62, 'unit hypersphere', { cls: 'mono' });
      const gp = svg('g', { 'data-step': 1 }, g), gn = svg('g', { 'data-step': 2 }, g);
      halo = N0.map(() => svg('circle', { r: 50, style: 'fill:var(--rep)' }, gn));
      chN = N0.map(() => svg('line', { cls: 'edge rep dash thin' }, gn));
      chP = svg('line', { cls: 'edge pos dash', 'stroke-width': 2 }, gp);
      arrP = svg('path', { cls: 'edge pos', 'stroke-width': 4, 'marker-end': 'url(#ah-pos)' }, gp);
      arrN = N0.map(() => svg('path', { cls: 'edge rep', 'stroke-width': 3.5, 'marker-end': 'url(#ah-rep)' }, gn));
      anc = U.tile(main, 'puffin', 96); anc.ring('var(--v1)');
      pos = U.tile(main, 'puffin', 78, { step: 1 }); pos.view(U.view(r, .6)); pos.ring('var(--pos)');
      negs = NEG.slice(0, NN).map(e => U.tile(main, e, TS, { step: 2 }));
      negs.forEach(n => { n.el.style.transition = 'opacity .6s'; });
      const pa = onCircle(C, R, A); anc.move(pa[0], pa[1]);
      label(main, pa[0] - 100, pa[1] - 16, 'x^*', { tex: true, cls: 'big c-v1' });
      label(main, pa[0] - 100, pa[1] + 22, 'anchor', { cls: 'mono c-v1' });
      lblP = [label(main, 0, 0, 'x^+', { tex: true, cls: 'big c-pos', step: 1 }), label(main, 0, 0, 'positive', { cls: 'mono c-pos', step: 1 }),
              label(main, 0, 0, 'same image', { cls: 'mono', step: 1 })];
      label(main, C[0] + R + 96, C[1] - 34, 'x^-', { tex: true, cls: 'big c-neg', step: 2 });
      label(main, C[0] + R + 96, C[1] + 4, 'negatives', { cls: 'mono c-neg', step: 2 });
      label(main, C[0] + R + 96, C[1] + 26, 'other images', { cls: 'mono', step: 2 });
      // build 3: pull only vs pull + push
      const cg = svg('g', { 'data-step': 3 }, fig.querySelector(':scope > svg'));
      ['pull only', 'pull + push'].forEach((nm, j) => {
        const [x, y] = CC[j];
        svg('circle', { cx: x, cy: y, r: CR, cls: 'panel' }, cg);
        label(fig, x, y - CR - 42, nm, { cls: 'serif-l', step: 3, style: { fontSize: '30px' } });
        const lg = svg('g', {}, cg), pg = svg('g', {}, cg);
        for (let i = 0; i < CN; i++) cch[j].push(svg('line', { cls: 'edge thin', style: `stroke:var(${PAL[i % 7]});opacity:.55` }, lg));
        for (let i = 0; i < 2 * CN; i++) {
          const col = `var(${PAL[i % CN % 7]})`;
          cpts[j].push(svg('circle', { r: i < CN ? 8 : 7, style: i < CN ? `fill:${col}` : `fill:var(--card);stroke:${col};stroke-width:3` }, pg));
        }
        res.push(label(fig, x, y + CR + 42, j ? 'spread out' : 'collapse', { cls: 'serif-l pp-res ' + (j ? 'c-pos' : 'c-rep'), step: 3, style: { fontSize: '28px' } }));
      });
    },
    step(s, n, prev) {
      stepN = n;
      main.classList.toggle('left', n >= 3);
      const now = performance.now();
      if (n >= 1 && prev < 1) { thP = A - 2.1; kickP = null; lastP = now; }             // appears far away, then gets pulled in
      if (n >= 2 && prev < 2) { thN = N0.slice(); nsc = nsc.map(() => 1); swap = null; lastN = now; }   // appears crowded around the anchor
      if (n >= 3 && prev < 3) { cs = [S0, S0]; c0 = now; }
    },
    frame(t, dt) {
      const k = Math.min(dt, 34) / 16.7, pa = onCircle(C, R, A);
      // ---- forces from the anchor's InfoNCE row (positive first)
      const p = U.softmax([Math.cos(A - thP), ...thN.map(a => Math.cos(A - a))].map(v => v / tau));
      const pull = stepN >= 2 ? (1 - p[0]) / tau : 1.6;                                // with no negatives: plain alignment
      const fP = pull * Math.sin(A - thP);
      if (kickP) {                                                                       // a new view of the image drifts off
        const q = U.clamp((t - kickP.t) / 1600); thP = U.lerp(kickP.a, kickP.b, U.ease(q)); if (q >= 1) kickP = null;
      } else thP = U.clamp(thP + .0055 * fP * k, A - 2.6, A - .42);
      if (stepN >= 1 && !kickP && t - lastP > 5600) { lastP = t; kickP = { t, a: thP, b: A - (1.5 + .6 * r()) }; pos.view(U.view(r, .6)); }
      const fN = thN.map((a, i) => {
        let f = -p[i + 1] / tau * Math.sin(A - a);
        thN.forEach((b, j) => { if (j !== i) { const d = a - b; f += .9 * Math.sin(d) * Math.exp(3 * (Math.cos(d) - 1)); } });
        return f;
      });
      if (stepN >= 2) {
        thN = thN.map((a, i) => U.clamp(a + .013 * fN[i] * k, A + .45, A + 2 * Math.PI - 1));
        // swap the farthest negative for a new image close to the anchor (shrinks out, grows in)
        if (!swap && t - lastN > 3800) { lastN = t; let j = 0; thN.forEach((a, i) => { if (p[i + 1] < p[j + 1]) j = i; }); swap = { j, t }; }
        if (swap) {
          const q = (t - swap.t) / 900, j = swap.j;
          if (q < .4) nsc[j] = 1 - U.ease(q / .4);
          else {
            if (!swap.moved) {
              swap.moved = true;
              const free = [.5, .62, .74].map(d => A + d).find(c => thN.every((b, i) => i === j || Math.abs(b - c) > .26)) ?? A + .5;
              thN[j] = free; const em = NEG[emo++ % NEG.length], tl = negs[j]; tl.inner.textContent = em; tl.el.style.setProperty('--h', U.hue(em));
            }
            nsc[j] = U.ease(U.clamp((q - .45) / .55)); if (q >= 1) { nsc[j] = 1; swap = null; }
          }
        }
      }
      // ---- draw
      const pp = onCircle(C, R, thP);
      pos.move(pp[0], pp[1]);
      at(chP, { x1: pa[0], y1: pa[1], x2: pp[0], y2: pp[1] });
      const lp = onCircle(C, R + 51 + 55 * Math.abs(Math.cos(thP)) + 44 * Math.abs(Math.sin(thP)), thP);   // clear of the tile in any direction
      lblP.forEach((l, i) => Object.assign(l.style, { left: lp[0] + 'px', top: (lp[1] + [-22, 8, 28][i]) + 'px' }));
      const fp = kickP ? 0 : Math.abs(fP) / pull;
      arrP.setAttribute('d', arcD(C, R + 48, thP + .16, thP + .16 + .06 + .5 * (stepN >= 2 ? 1 - p[0] : Math.abs(Math.sin((A - thP) / 2)))));
      arrP.style.opacity = U.clamp(fp * 5).toFixed(2);
      negs.forEach((nt, i) => {
        const pt = onCircle(C, R, thN[i]), w = p[i + 1] * nsc[i];
        place(nt, pt[0], pt[1], nsc[i]);
        at(chN[i], { x1: pa[0], y1: pa[1], x2: pt[0], y2: pt[1] }); chN[i].style.opacity = nsc[i].toFixed(2);
        at(halo[i], { cx: pt[0], cy: pt[1] }); halo[i].style.opacity = (.32 * Math.sqrt(w)).toFixed(3);
        arrN[i].setAttribute('d', arcD(C, R + 46, thN[i] + .15, thN[i] + .15 + .05 + .9 * w));
        arrN[i].style.opacity = U.clamp(w * 8).toFixed(2);
      });
      if (stepN < 3) return;
      // ---- toy encoder θ = s·a + π/2, trained by gradient descent on each loss; views re-augment smoothly
      if (t - augT > 1600) { augT = t; nA = cA.length ? cA.map((x, i) => x - ca[i % CN]) : noise(); nB = noise(); }
      const qa = U.ease(U.clamp((t - augT) / 1000));
      cA = nA.map((x, i) => ca[i % CN] + x + (nB[i] - x) * qa);
      const v = ((t - c0) / 1000) % 11.5;
      if (v < .8) cs = [S0, S0];
      else if (v < 9.5) { cs[0] = Math.max(0, cs[0] - .14 * grad(lossPull, cs[0]) * k); cs[1] = U.clamp(cs[1] - .004 * U.clamp(grad(lossNce, cs[1]), -3, 3) * k, 0, 1.2); }
      else if (v < 11.1) { const q = U.ease((v - 9.5) / 1.6); cs = cs.map(x => U.lerp(x, S0, q * .15 + (v > 11 ? 1 : 0))); }
      else cs = [S0, S0];
      cs.forEach((sc, j) => {
        const th = cA.map(a => sc * a + Math.PI / 2), P = th.map(a => onCircle(CC[j], CR, a));
        P.forEach((q, i) => at(cpts[j][i], { cx: q[0], cy: q[1] }));
        cch[j].forEach((l, i) => at(l, { x1: P[i][0], y1: P[i][1], x2: P[i + CN][0], y2: P[i + CN][1] }));
      });
      res[0].classList.toggle('on', cs[0] < .05 && v < 9.5); res[1].classList.toggle('on', cs[1] > .8 && v < 9.5);
    },
  };
})());

/* -------------------------------------------------------------- InfoNCE -- */
/* A line-up of candidates scored against the anchor. Build 1: NCE decides "positive or noise?" for each
   candidate on its own. Build 2: InfoNCE instead splits one unit of probability among all candidates
   (softmax): the ribbons show each candidate's share. Over "training" the positive's score rises. */
Deck.register('infonce', (() => {
  const n = 6, PI = 2, Y = c => 62 + c * 82, X0 = 560, SC = 32, BX = 1056, BW = 46, BY = 40, BH = 450;
  const s0 = [1.5, 2.1, .6, 1.7, .25, -.4], s1 = [-1.25, 2.4, 4.65, -.25, -1.9, -2.75];
  let E = [], wires = [], ribs = [], segs = [], pEl, lEl;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const a = U.tile(fig, 'puffin', 130); a.move(80, 267); a.ring('var(--v1)');
      label(fig, 80, 362, 'anchor', { cls: 'mono c-v1' });
      label(fig, 330, 14, 'candidates', { cls: 'mono' });
      label(fig, X0, 14, 'score s(y*, y_c)', { cls: 'mono', style: { textTransform: 'none' } });
      svg('line', { x1: X0, y1: 34, x2: X0, y2: 500, cls: 'edge line thin' }, g);
      const ems = NEG.slice(0, 5); let ei = 0;
      const ng = svg('g', { 'data-step': 1, 'data-until': 1 }, g), ig = svg('g', { 'data-step': 2 }, g);
      label(fig, 950, 14, 'NCE · positive or noise?', { cls: 'mono', step: 1, until: 1 });
      label(fig, 1150, 14, 'InfoNCE · which one is the positive?', { cls: 'mono', step: 2 });
      for (let c = 0; c < n; c++) {
        const y = Y(c), isP = c === PI;
        wires.push(svg('line', { x1: 148, y1: 267, x2: 290, y2: y, cls: 'edge thin' }, g));
        const tl = U.tile(fig, isP ? 'puffin' : ems[ei++], 62); tl.move(330, y);
        if (isP) { tl.view(U.view(U.rng(4), .9)); tl.ring('var(--pos)'); }
        const sb = svg('rect', { y: y - 11, height: 22, rx: 5, cls: isP ? 'f-pos' : 'f-neg' }, g);
        const sv = label(fig, 770, y, '', { cls: 'mono r' });
        svg('rect', { x: 820, y: y - 13, width: 240, height: 26, rx: 13, cls: 'f-bg3' }, ng);
        const nb = svg('rect', { x: 820, y: y - 13, height: 26, rx: 13, cls: isP ? 'f-pos' : 'f-neg' }, ng);
        const nv = label(fig, 1120, y, '', { cls: 'mono r', step: 1, until: 1 });
        ribs.push(svg('path', { style: `fill:var(${isP ? '--pos' : '--neg'});opacity:${isP ? .32 : .2}` }, ig));
        segs.push(svg('rect', { x: BX, width: BW, rx: 4, cls: isP ? 'f-pos' : 'f-neg' }, ig));
        E.push({ sb, sv, nb, nv });
      }
      svg('rect', { x: BX - 4, y: BY - 4, width: BW + 8, height: BH + 8, rx: 9, cls: 'f-none s-line', 'stroke-width': 1.5 }, ig);
      label(fig, BX + BW / 2, BY + BH + 30, 'sums to 1', { cls: 'mono', step: 2 });
      pEl = label(fig, 1160, 230, '', { cls: 'l c-pos', step: 2, style: { font: '500 40px/1 var(--mono)' } });
      lEl = label(fig, 1160, 292, '', { cls: 'l c-rep', step: 2, style: { font: '500 20px/1 var(--mono)' } });
      label(fig, 1160, 196, 'p⁺', { cls: 'mono l c-pos', step: 2, style: { textTransform: 'none', fontSize: '16px' } });
      label(fig, 704, 586, '\\InfoNCE=-\\log\\frac{e^{\\,\\cacc{s}(\\cvone{y^*},\\,\\cpos{y^+})}}{e^{\\,\\cacc{s}(\\cvone{y^*},\\,\\cpos{y^+})}+\\sum_{\\cneg{\\bar y}\\in\\cneg{\\bar Y}}e^{\\,\\cacc{s}(\\cvone{y^*},\\,\\cneg{\\bar y})}}', { tex: true, display: true, step: 3, cls: 'eqlbl' });
    },
    frame(t) {
      const P = 7.5, u0 = (t / 1000) % P, u = u0 < 5 ? U.ease(u0 / 5) : u0 < 6.6 ? 1 : 1 - U.ease((u0 - 6.6) / .9);
      const sc = s0.map((v, i) => U.lerp(v, s1[i], u)), p = U.softmax(sc);
      let y0 = BY;
      sc.forEach((v, c) => {
        const e = E[c], w = v * SC, y = Y(c);
        at(e.sb, { x: w >= 0 ? X0 : X0 + w, width: Math.abs(w) });
        e.sv.textContent = (v >= 0 ? ' ' : '') + v.toFixed(1);
        const q = 1 / (1 + Math.exp(-(v - 2.2)));
        at(e.nb, { width: Math.max(26, 240 * q) }); e.nv.textContent = q.toFixed(2);
        const h = p[c] * BH, gap = h > 6 ? 1.5 : h / 4, hs = Math.min(52, Math.max(3, h));
        at(segs[c], { y: y0 + gap, height: Math.max(.5, h - 2 * gap) });
        const xa = 800, xb = BX - 6, a0 = y - hs / 2, a1 = y + hs / 2, b0 = y0 + gap, b1 = y0 + h - gap, xm = (xa + xb) / 2;
        ribs[c].setAttribute('d', `M${xa},${a0.toFixed(1)} C${xm},${a0.toFixed(1)} ${xm},${b0.toFixed(1)} ${xb},${b0.toFixed(1)} L${xb},${b1.toFixed(1)} C${xm},${b1.toFixed(1)} ${xm},${a1.toFixed(1)} ${xa},${a1.toFixed(1)} Z`);
        y0 += h;
        wires[c].style.opacity = (.12 + .75 * U.clamp((v + 1.5) / 6)).toFixed(2);
      });
      pEl.textContent = p[PI].toFixed(2);
      lEl.textContent = `loss −log p⁺ = ${(-Math.log(p[PI])).toFixed(2)}`;
    },
  };
})());

/* ---------------------------------------------------------------- ratio -- */
/* 1-D representation space. Grey: where all images land (p_neg), with sampled negatives under the axis.
   Green: where views of the anchor land (p_pos). Violet: their ratio, drawn on a fixed scale, so the peak
   grows when the anchor sits where few other images are and shrinks where many are. The stems are the
   candidates' optimal scores. */
Deck.register('ratio', (() => {
  const X0 = 40, X1 = 980, B = 430, N = 220, SIG = .3, r = U.rng(31);
  const xs = Array.from({ length: N }, (_, i) => -4 + 8 * i / (N - 1));
  const px = y => X0 + (y + 4) / 8 * (X1 - X0);
  const g1 = (y, m, s) => Math.exp(-.5 * ((y - m) / s) ** 2) / (s * 2.5066);
  const pneg = y => .4 * g1(y, -1.7, .95) + .35 * g1(y, 1.3, 1.05) + .25 * g1(y, .1, .7);
  const sneg = () => { const u = r(); return u < .4 ? -1.7 + .95 * U.gauss(r) : u < .75 ? 1.3 + 1.05 * U.gauss(r) : .1 + .7 * U.gauss(r); };
  const anc = T => 2.3 * Math.sin(T * .28);
  let E = {}, rug = [], RS = 1, last = 0, k = 0, yp = 0, lastP = 0;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      E.neg = svg('path', { style: 'fill:color-mix(in oklab, var(--ink-3) 20%, transparent);stroke:var(--ink-3);stroke-width:1.5' }, g);
      const gp = svg('g', { 'data-step': 1 }, g), gr = svg('g', { 'data-step': 2 }, g);
      E.pos = svg('path', { style: 'fill:color-mix(in oklab, var(--pos) 22%, transparent);stroke:var(--pos);stroke-width:2' }, gp);
      E.rat = svg('path', { cls: 'edge acc', 'stroke-width': 4 }, gr);
      svg('line', { x1: X0 - 10, y1: B, x2: X1 + 10, y2: B, cls: 'edge', 'stroke-width': 2 }, g);
      label(fig, X1 + 10, B + 64, 'representation y', { cls: 'mono r' });
      E.anc = svg('line', { y1: 50, y2: B, cls: 'edge v1 dash' }, g);
      E.tile = U.tile(fig, 'puffin', 54); E.tile.ring('var(--v1)');
      E.ancL = label(fig, 0, 0, 'y^*', { tex: true, cls: 'c-v1' });
      // stems (optimal scores) under the rug dots
      E.stems = svg('g', { 'data-step': 2 }, g);
      for (let i = 0; i < 14; i++) {
        const y = sneg();
        rug.push({ y, born: -1e9, d: svg('circle', { r: 6.5, cy: B + 24, cls: 'f-neg' }, g), st: svg('line', { cls: 'edge', 'stroke-width': 2.5, style: 'stroke:var(--neg)' }, E.stems) });
      }
      E.pst = svg('line', { cls: 'edge pos', 'stroke-width': 3.5 }, E.stems);
      E.pd = svg('circle', { r: 8, cy: B + 24, cls: 'f-pos' }, gp);
      // fixed scale for the ratio over the anchor's whole sweep
      let m = 0; for (let a = -2.3; a <= 2.3; a += .05) m = Math.max(m, g1(a, a, SIG) / pneg(a));
      RS = 340 / m;
      // legend in plain words
      const L = U.html('div', { cls: 'abs rleg' }, fig); Object.assign(L.style, { left: '1060px', top: '60px', width: '350px' });
      L.innerHTML = `
        <div class="rl"><i style="--c:var(--ink-3)"></i><div><b class="tex">\\cneg{p_{\\text{neg}}(y)}</b><span class="rl-d">where all images land</span></div></div>
        <div class="rl" data-step="1"><i style="--c:var(--pos)"></i><div><b class="tex">\\cpos{p_{\\text{pos}}(y\\mid}\\,\\cvone{y^*}\\cpos{)}</b><span class="rl-d">where views of the anchor land</span></div></div>
        <div class="rl" data-step="2"><i style="--c:var(--acc)"></i><div><b class="tex">\\cacc{p_{\\text{pos}}\\,/\\,p_{\\text{neg}}}</b><span class="rl-d">density ratio</span></div></div>`;
      L.querySelectorAll('.tex').forEach(e => U.tex(e, e.textContent));
      label(fig, 1060, 470, 'e^{\\,\\cacc{s_\\psi}(\\cvone{y^*},\\,y)}\\;\\propto\\;\\frac{\\cpos{p_{\\text{pos}}(y\\mid}\\,\\cvone{y^*}\\cpos{)}}{\\cneg{p_{\\text{neg}}(y)}}', { tex: true, display: true, step: 3, cls: 'l eqlbl' });
      label(fig, 1060, 540, 'optimal InfoNCE score', { cls: 'mono l', step: 3 });
    },
    frame(t) {
      const T = t / 1000, a = anc(T);
      if (t - lastP > 1300) { lastP = t; yp = a + SIG * U.gauss(r) * .8; }
      const ypos = U.clamp(yp, a - 2 * SIG, a + 2 * SIG);
      const pp = y => g1(y, a, SIG), rat = y => Math.min(400, pp(y) / pneg(y) * RS);
      const mN = .33, area = (f, sc) => `M${X0},${B} ` + xs.map(y => `L${px(y).toFixed(1)},${(B - f(y) * sc).toFixed(1)}`).join(' ') + ` L${X1},${B} Z`;
      E.neg.setAttribute('d', area(pneg, 150 / mN)); E.pos.setAttribute('d', area(pp, 200 * SIG * 2.5066));
      E.rat.setAttribute('d', 'M' + xs.map(y => `${px(y).toFixed(1)},${(B - rat(y)).toFixed(1)}`).join(' L'));
      const ax = px(a);
      at(E.anc, { x1: ax, x2: ax }); E.tile.move(ax, 18); Object.assign(E.ancL.style, { left: (ax + 46) + 'px', top: '20px' });
      // negatives under the axis: one is redrawn every 0.4 s
      if (t - last > 400) { last = t; const d = rug[k++ % rug.length]; d.y = sneg(); d.born = t; }
      rug.forEach(d => {
        const x = px(U.clamp(d.y, -3.9, 3.9)), age = (t - d.born) / 500;
        at(d.d, { cx: x }); d.d.setAttribute('opacity', U.clamp(age).toFixed(2));
        at(d.st, { x1: x, x2: x, y1: B, y2: B - rat(d.y) });
      });
      const xpos = px(ypos);
      at(E.pd, { cx: xpos }); at(E.pst, { x1: xpos, x2: xpos, y1: B, y2: B - rat(ypos) });
    },
  };
})());

/* ------------------------------------------------------ mutual information -- */
/* Training curves of the bound log n − InfoNCE for three numbers of candidates. The loss starts at log n
   (a uniform guess) and can never go below 0, so each bound saturates at min(log n, I). */
Deck.register('mi', (() => {
  const OX = 80, OY = 500, W = 820, H = 440, I = 5.2, YM = 7.6, ns = [4, 32, 1024], COL = ['--v2', '--hl', '--pos'];
  const Yv = v => OY - v / YM * H, Xu = u => OX + u * W, K = 160;
  let C = [], stepN = 0, t0 = 0;
  const curve = (j, u) => {
    const ln = Math.log(ns[j]), top = Math.min(ln - .06, I * .93), rate = 4.2 - j * .9;
    const w = .045 * Math.sin(u * 31 + j * 2) + .03 * Math.sin(u * 67 + j) + .012 * Math.sin(u * 141 + 3 * j);
    return Math.min(ln - .02, top * (1 - Math.exp(-u * rate)) + w * U.clamp(u * 4));
  };
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      path(g, `M${OX},${OY} L${OX + W + 20},${OY}`, 'edge', { arrow: true });
      path(g, `M${OX},${OY} L${OX},${OY - H - 20}`, 'edge', { arrow: true });
      label(fig, OX + W + 20, OY + 34, 'training →', { cls: 'mono r' });
      label(fig, OX - 14, OY - H - 30, 'nats', { cls: 'mono l', style: { textTransform: 'none' } });
      svg('line', { x1: OX, x2: OX + W, y1: Yv(I), y2: Yv(I), cls: 'edge acc dash', 'stroke-width': 2.5 }, g);
      label(fig, OX + 18, Yv(I) - 22, '\\text{true }I(y^*;x^+)', { tex: true, cls: 'l c-acc' });
      ns.forEach((n, j) => {
        const G = svg('g', {}, g), ln = Math.log(n), col = `var(${COL[j]})`;
        svg('line', { x1: OX, x2: OX + W, y1: Yv(ln), y2: Yv(ln), style: `stroke:${col};stroke-width:1.5;stroke-dasharray:2 6;opacity:.9` }, G);
        label(fig, OX - 16, Yv(ln), `\\log ${n}`, { tex: true, cls: 'r', style: { color: col, fontSize: '19px' } });
        const pl = svg('path', { style: `fill:none;stroke:${col};stroke-width:4;stroke-linecap:round;stroke-linejoin:round` }, G);
        const hd = svg('circle', { r: 7, style: `fill:${col}` }, G);
        const tag = label(fig, 0, 0, `n = ${n >= 1024 ? '1024' : n}`, { cls: 'mono l', style: { color: col, textTransform: 'none', fontSize: '15px' } });
        C.push({ pl, hd, tag });
      });
      label(fig, 1000, 150, 'I(\\cvone{y^*};\\cpos{x^+})\\;\\ge\\;\\log n-\\Lc_{\\text{InfoNCE}}', { tex: true, display: true, cls: 'l eqlbl' });
      label(fig, 1000, 250, '\\Lc_{\\text{InfoNCE}}\\ge 0\\;\\Rightarrow\\;\\text{bound}\\le\\log n', { tex: true, cls: 'l', step: 1, style: { fontSize: '24px', color: 'var(--ink-2)' } });
      label(fig, 1000, 330, 'more negatives, tighter bound', { cls: 'serif-l l', step: 2, style: { fontSize: '30px' } });
    },
    step(s, n) { stepN = n; },
    enter() { t0 = performance.now(); },
    frame(t) {
      const v = ((t - t0) / 1000) % 9, u = v < 5.5 ? U.easeOut(v / 5.5) : 1, fade = v < 7.8 ? 1 : 1 - U.ease((v - 7.8) / 1.2);
      C.forEach((c, j) => {
        const m = Math.max(1, Math.round(u * K)), pts = [];
        for (let i = 0; i <= m; i++) { const q = i / K; pts.push(`${Xu(q).toFixed(1)},${Yv(curve(j, q)).toFixed(1)}`); }
        c.pl.setAttribute('d', 'M' + pts.join(' L')); c.pl.style.opacity = fade.toFixed(2);
        const hx = Xu(m / K), hy = Yv(curve(j, m / K));
        at(c.hd, { cx: hx, cy: hy }); c.hd.style.opacity = fade.toFixed(2);
        Object.assign(c.tag.style, { left: (hx + 16) + 'px', top: (hy - (j === 2 ? 22 : 18)) + 'px' });   // no inline opacity: it would override the build
      });
    },
  };
})());

/* ---------------------------------------------------------- temperature -- */
/* Negatives sit on the circle at their cosine similarity to the anchor. The bars show each negative's
   share of the push (its softmax weight among the negatives); the arrows on the circle have the same
   lengths. The slider sweeps by itself until it is touched. */
Deck.register('temp', (() => {
  const S = [.72, .55, .38, .2, .05, -.15, -.4, -.7], SP = .9, C = [1090, 318], R = 218, A = Math.PI;
  let bars = [], vals = [], halos = [], arrs = [], ang = [], inp, out, auto = true;
  const toTau = v => Math.exp(Math.log(.03) + (Math.log(1.5) - Math.log(.03)) * v / 1000);
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      inp = s.querySelector('#tau-in'); out = s.querySelector('#tau-val');
      inp.addEventListener('input', () => { auto = false; });
      inp.addEventListener('pointerdown', () => { auto = false; });
      label(fig, 0, 188, 'share of the push', { cls: 'mono l' });
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, g);
      const hg = svg('g', {}, g), ag = svg('g', {}, g);
      S.forEach((v, i) => {
        const y = 230 + i * 46, em = NEG[i];
        const tl = U.tile(fig, em, 38); tl.move(19, y);
        svg('rect', { x: 56, y: y - 13, width: 460, height: 26, rx: 6, cls: 'f-bg3' }, g);
        bars.push(svg('rect', { x: 56, y: y - 13, height: 26, rx: 6, cls: 'f-rep' }, g));
        vals.push(label(fig, 600, y, '', { cls: 'mono r' }));
        const a = A + (i % 2 ? 1 : -1) * Math.acos(v), p = onCircle(C, R, a); ang.push(a);
        halos.push(svg('circle', { cx: p[0], cy: p[1], r: 40, style: 'fill:var(--rep)' }, hg));
        arrs.push(svg('path', { cls: 'edge rep', 'stroke-width': 3.5, 'marker-end': 'url(#ah-rep)' }, ag));
        U.tile(fig, em, 46).move(p[0], p[1]);
      });
      const an = onCircle(C, R, A);
      const at0 = U.tile(fig, 'puffin', 60); at0.move(an[0], an[1]); at0.ring('var(--v1)');
      const pt = U.tile(fig, 'puffin', 44); pt.view(U.view(U.rng(8), .7)); pt.ring('var(--pos)');
      const apos = onCircle(C, R, A - Math.acos(SP)); pt.move(apos[0], apos[1]);
      label(fig, an[0] - 62, an[1], 'y^*', { tex: true, cls: 'big c-v1' });
      label(fig, 0, 98, 'p_k=\\dfrac{e^{\\,\\cacc{\\scos}(\\cvone{y^*},\\,\\cneg{y_k})/\\chl{\\tau}}}{\\sum_j e^{\\,\\cacc{\\scos}(\\cvone{y^*},\\,y_j)/\\chl{\\tau}}}', { tex: true, cls: 'l eqlbl' });
    },
    enter() { auto = true; },
    frame(t) {
      if (auto) { const v = 500 + 500 * Math.sin(t / 2600); inp.value = v; }
      const tau = toTau(+inp.value); out.textContent = `τ = ${tau.toFixed(2)}`;
      const p = U.softmax(S.map(v => v / tau)), mx = Math.max(...p);
      p.forEach((q, i) => {
        at(bars[i], { width: Math.max(3, 460 * q) }); vals[i].textContent = Math.round(q * 100) + '%';
        const away = i % 2 ? 1 : -1, a = ang[i];
        arrs[i].setAttribute('d', arcD(C, R + 34, a + away * .13, a + away * (.13 + .03 + 1.1 * q)));
        arrs[i].style.opacity = U.clamp(q * 12).toFixed(2);
        halos[i].style.opacity = (.35 * q / mx * U.clamp(q * 6)).toFixed(3);
      });
    },
  };
})());

/* ------------------------------------------------------------------ CPC -- */
Deck.register('cpc', (() => {
  const GX = 520, GY = 100, CS = 46, GP = 6, ST = CS + GP, K = 3;
  let patches = [], cells = [], probe, futs = [], cur = 0, last = null, stepN = 0;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const pc = U.html('div', { cls: 'abs' }, fig); Object.assign(pc.style, { left: '20px', top: GY + 'px', width: '306px', height: '306px' });
      for (let r = 0; r < 6; r++) for (let c = 0; c < 6; c++) {
        const d = U.html('div', { cls: 'patch' }, pc);
        Object.assign(d.style, { backgroundImage: `url(${IMG.puffin})`, backgroundPosition: `${-c * 46}px ${-r * 46}px`, transitionDelay: `${(r * 6 + c) * 14}ms` });
        patches.push({ d, r, c });
      }
      const fg = svg('g', { 'data-step': 2 }, g);
      const fp = path(fg, `M346,${GY + 153} L498,${GY + 153}`, 'edge', { arrow: true });
      this._f = flow(fp, { n: 3 });
      label(fig, 422, GY + 124, 'f_\\theta', { tex: true, cls: 'big', step: 2 });
      for (let r = 0; r < 6; r++) {
        cells.push([]);
        for (let c = 0; c < 6; c++) cells[r].push(svg('rect', { x: GX + c * ST, y: GY + r * ST, width: CS, height: CS, rx: 7, cls: 'cc', 'data-step': 2, style: `transition-delay:${(r * 6 + c) * 22}ms` }, g));
      }
      label(fig, GX + 3 * ST - 3, GY - 30, 'patch embeddings y', { cls: 'mono', step: 2 });
      probe = svg('g', { 'data-step': 3, cls: 'probe' }, g);
      svg('rect', { x: -4, y: -4, width: CS + 8, height: CS + 8, rx: 9, cls: 'zbox' }, probe);
      svg('text', { x: CS / 2, y: CS / 2 + 6, text: 'z', 'text-anchor': 'middle', style: 'font:italic 600 22px var(--serif);fill:var(--card)' }, probe);
      for (let k = 1; k <= K; k++) {
        futs.push(svg('rect', { x: -3, y: k * ST - 3, width: CS + 6, height: CS + 6, rx: 9, cls: 'fbox' }, probe));
        const bend = CS + 18 + k * 13;
        svg('path', { d: `M${CS + 2},${CS / 2} C${bend},${CS / 2} ${bend},${k * ST + CS / 2} ${CS + 6},${k * ST + CS / 2}`, cls: 'edge acc', 'stroke-width': 2, 'marker-end': 'url(#ah-acc)' }, probe);
        svg('text', { x: bend + 4, y: (k * ST) / 2 + CS / 2 + 4, text: `q${'₁₂₃'[k - 1]}`, style: 'font:italic 600 16px var(--serif);fill:var(--acc)' }, probe);
      }
      // legend
      const L = U.html('div', { cls: 'abs cpc-leg' }, fig); Object.assign(L.style, { left: '930px', top: '80px', width: '470px' });
      L.innerHTML = `
        <div class="lg" data-step="3"><i class="sw ctx"></i><span>context: rows above</span></div>
        <div class="lg" data-step="3"><i class="sw z"></i><span><b class="tex">z=g_\\phi(\\text{context})</b> · masked CNN</span></div>
        <div class="lg" data-step="3"><i class="sw pr"></i><span>predictions <b class="tex">\\cacc{\\hat y_k}=q_{\\psi_k}(z)</b></span></div>
        <div class="lg" data-step="4"><i class="sw fu"></i><span>positive: the true future patch</span></div>
        <div class="lg" data-step="4"><i class="sw ng"></i><span>negatives: other patches, other images</span></div>`;
      L.querySelectorAll('.tex').forEach(e => U.tex(e, e.textContent));
      const og = svg('g', { 'data-step': 4 }, g);
      [0, 1, 2].forEach(i => { for (let r = 0; r < 5; r++) for (let c = 0; c < 5; c++) svg('rect', { x: GX + i * 96 + c * 15, y: GY + 340 + r * 15, width: 12, height: 12, rx: 2, cls: 'f-bg3 s-line' }, og); });
      label(fig, 1135, 440, '\\Lc_{\\mathrm{CPC}}=\\frac1n\\sum_{i}\\frac1m\\sum_{j}\\sum_{k\\in F^{(j)}_i}\\InfoNCE_{\\cacc{s}}\\big(\\cacc{\\hat y^{(k)}_i},\\,\\cpos{y^{(k)}_i},\\,\\cneg{\\bar Y^{(j)}_i}\\big)', { tex: true, display: true, step: 5, cls: 'eqlbl', style: { fontSize: '22px' } });
      label(fig, 1135, 520, '\\cacc{s}(\\cacc{\\hat y},\\cpos{y})=\\cacc{\\hat y}^{\\top}\\cpos{y}', { tex: true, step: 5, style: { fontSize: '24px' } });
    },
    step(s, n) {
      stepN = n;
      patches.forEach(p => { const gpx = n >= 1 ? 6 : 0, off = n >= 1 ? 0 : 15; p.d.style.transform = `translate(${off + p.c * (46 + gpx)}px, ${off + p.r * (46 + gpx)}px)`; });
      if (n < 3) cells.flat().forEach(c => c.classList.remove('ctx', 'fut', 'ng'));
      last = null;
    },
    frame(t) {
      this._f?.tick(t);
      if (stepN < 3) return;
      if (last == null || t - last > 1150) {
        last = t; cur = (cur + 1) % 18;
        const r = Math.floor(cur / 6), c = cur % 6;
        probe.style.transform = `translate(${GX + c * ST}px, ${GY + r * ST}px)`;
        for (let i = 0; i < 6; i++) for (let j = 0; j < 6; j++) {
          const ctx = i < r || (i === r && j < c), fut = j === c && i > r && i <= r + K;
          cells[i][j].classList.toggle('ctx', ctx);
          cells[i][j].classList.toggle('fut', fut && stepN >= 4);
          cells[i][j].classList.toggle('ng', !ctx && !fut && !(i === r && j === c) && stepN >= 4);
        }
        futs.forEach(f => f.classList.toggle('solid', stepN >= 4));
      }
    },
  };
})());

/* --------------------------------------------------------------- CPC v2 -- */
Deck.register('cpc2', (() => {
  const X = 60, Y = 60, CS = 56, ST = 64;
  let dirs = [], V = {}, stepN = 0, r = U.rng(23);
  return {
    init(s) {
      const g = s.querySelector('.fig svg');
      for (let rr = 0; rr < 5; rr++) for (let c = 0; c < 5; c++) svg('rect', { x: X + c * ST, y: Y + rr * ST, width: CS, height: CS, rx: 8, cls: 'cc' }, g);
      const ctr = [X + 2 * ST + CS / 2, Y + 2 * ST + CS / 2];
      [[0, 1, 0], [0, -1, 4], [-1, 0, 4], [1, 0, 4]].forEach(([dx, dy, st]) => {
        const G = svg('g', { 'data-step': st || null }, g);
        for (let k = 1; k <= 2; k++) {
          svg('rect', { x: ctr[0] + dx * k * ST - CS / 2, y: ctr[1] + dy * k * ST - CS / 2, width: CS, height: CS, rx: 8, cls: 'f-none s-pos', 'stroke-width': 3 }, G);
          const p0 = [ctr[0] + dx * 22, ctr[1] + dy * 22], p1 = [ctr[0] + dx * (k * ST - 22), ctr[1] + dy * (k * ST - 22)];
          const bend = 12 + k * 10, nx = -dy * bend, ny = dx * bend;
          svg('path', { d: `M${p0[0]},${p0[1]} Q${(p0[0] + p1[0]) / 2 + nx},${(p0[1] + p1[1]) / 2 + ny} ${p1[0]},${p1[1]}`, cls: 'edge acc', 'stroke-width': 2.5, 'marker-end': 'url(#ah-acc)' }, G);
        }
        dirs.push(G);
      });
      svg('rect', { x: ctr[0] - CS / 2, y: ctr[1] - CS / 2, width: CS, height: CS, rx: 8, cls: 'zbox' }, g);
      svg('text', { x: ctr[0], y: ctr[1] + 7, text: 'z', 'text-anchor': 'middle', style: 'font:italic 600 24px var(--serif);fill:var(--card)' }, g);
      label(s.querySelector('.fig'), X + 2 * ST + CS / 2, Y + 5 * ST + 26, 'v1: top → bottom only', { cls: 'mono', step: 0, until: 3 });
      label(s.querySelector('.fig'), X + 2 * ST + CS / 2, Y + 5 * ST + 26, 'v2: all four directions', { cls: 'mono c-pos', step: 4 });

      const rows = [...s.querySelectorAll('.c2')], viz = rows.map(row => U.html('div', { cls: 'c2-viz' }, row));
      // 1. bigger encoders: a stack of layers that grows, with a signal running through it
      {
        const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[0]);
        V.enc = { grow: U.tw(0), bars: Array.from({ length: 11 }, (_, i) => svg('rect', { x: 14 + i * 22, width: 14, rx: 4, class: 'enc' }, sv)) };
      }
      // 2. batch norm (statistics across patches) vs layer norm (within each patch)
      {
        const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[1]);
        const gx = 118, gy = 8, c = 14, gp = 3;
        V.norm = { gx, gy, step: c + gp, t0: 0, cells: [] };
        for (let i = 0; i < 5; i++) for (let j = 0; j < 8; j++) V.norm.cells.push(svg('rect', { x: gx + j * (c + gp), y: gy + i * (c + gp), width: c, height: c, rx: 3, class: 'f-bg3' }, sv));
        V.norm.hl = svg('rect', { rx: 6, class: 'f-none', 'stroke-width': 3 }, sv);
        V.norm.lbl = svg('text', { x: 92, y: 54, 'text-anchor': 'end', style: 'font:600 22px var(--mono)' }, sv);
        V.norm.sub = svg('text', { x: 92, y: 74, 'text-anchor': 'end', style: 'font:500 11px var(--mono);letter-spacing:1px' }, sv);
      }
      // 3. stronger augmentations: three patches, each re-augmented
      {
        const offs = [[-130, -25], [-100, -110], [-120, -205]];
        V.aug = { last: 0, k: 0, tiles: offs.map(([bx, by], i) => {
          const d = U.html('div', { cls: 'c2-patch' }, viz[2]); d.style.left = (20 + i * 84) + 'px';
          const im = U.html('i', {}, d); im.style.backgroundImage = `url(${IMG.puffin})`; im.style.backgroundPosition = `${bx}px ${by}px`;
          return im;
        }) };
      }
      // 4. predictions in four directions
      {
        const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[3]);
        const cx = 160, cy = 48, c = 24, st = 30;
        for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) svg('rect', { x: cx + j * st - c / 2, y: cy + i * st - c / 2, width: c, height: c, rx: 5, class: i || j ? 'cc' : 'zbox' }, sv);
        V.dir = [[0, 1], [1, 0], [0, -1], [-1, 0]].map(([dx, dy]) => {
          const G = svg('g', {}, sv);
          svg('rect', { x: cx + dx * st - c / 2 - 2, y: cy + dy * st - c / 2 - 2, width: c + 4, height: c + 4, rx: 6, class: 'f-none s-pos', 'stroke-width': 2.5 }, G);
          svg('path', { d: `M${cx + dx * 9},${cy + dy * 9} L${cx + dx * (st - 14)},${cy + dy * (st - 14)}`, class: 'edge acc', 'stroke-width': 2.5, 'marker-end': 'url(#ah-acc)' }, G);
          return G;
        });
      }
    },
    step(s, n, prev) {
      stepN = n;
      if (n >= 1 && (prev < 1)) V.enc.grow.set(0).to(1, 1800);
      if (n < 1) V.enc.grow.set(0);
      if (n >= 2 && prev < 2) V.norm.t0 = performance.now();
      if (n >= 3 && prev < 3) V.aug.last = 0;
    },
    frame(t) {
      const T = t / 1000;
      dirs.forEach((G, i) => { G.setAttribute('opacity', (.55 + .45 * Math.max(0, Math.sin(t / 500 - i * 1.57))).toFixed(2)); });
      // encoders
      { const g = V.enc.grow.v, n = U.lerp(4, 11, g), h = U.lerp(26, 70, g);
        V.enc.bars.forEach((b, i) => {
          const vis = U.clamp(n - i), hh = h * (.8 + .2 * Math.sin(i * 1.7 + 1)) ;
          b.setAttribute('height', hh.toFixed(1)); b.setAttribute('y', (88 - hh).toFixed(1));
          const pulse = Math.max(0, Math.cos(T * 3.2 - i * .55));
          b.setAttribute('opacity', (vis * (.45 + .55 * pulse * pulse)).toFixed(2));
        }); }
      // batch norm vs layer norm
      { const q = V.norm, P = 6.4, u = ((t - q.t0) / 1000 % P) / P, bn = u < .5, k = bn ? u / .5 : (u - .5) / .5;
        const S = q.step;
        if (bn) { const j = Math.min(7, Math.floor(k * 8)); Object.entries({ x: q.gx + j * S - 3, y: q.gy - 3, width: S + 3, height: 5 * S + 3 }).forEach(([a, v]) => q.hl.setAttribute(a, v)); }
        else { const i = Math.min(4, Math.floor(k * 5)); Object.entries({ x: q.gx - 3, y: q.gy + i * S - 3, width: 8 * S + 3, height: S + 3 }).forEach(([a, v]) => q.hl.setAttribute(a, v)); }
        q.hl.style.stroke = bn ? 'var(--rep)' : 'var(--pos)';
        q.cells.forEach((c, idx) => { const i = Math.floor(idx / 8), j = idx % 8, on = bn ? j === Math.min(7, Math.floor(k * 8)) : i === Math.min(4, Math.floor(k * 5)); c.style.fill = on ? (bn ? 'color-mix(in oklab, var(--rep) 45%, var(--card))' : 'color-mix(in oklab, var(--pos) 45%, var(--card))') : 'var(--bg-3)'; });
        q.lbl.textContent = bn ? 'BN' : 'LN'; q.lbl.style.fill = bn ? 'var(--rep)' : 'var(--pos)';
        q.sub.textContent = bn ? 'ACROSS PATCHES' : 'PER PATCH'; q.sub.style.fill = 'var(--ink-3)';
      }
      // augmentations
      if (stepN >= 3 && t - V.aug.last > 650) { V.aug.last = t; const im = V.aug.tiles[V.aug.k++ % 3]; const v = U.view(r, .55); im.style.transform = v.transform; im.style.filter = v.filter; }
      // four directions
      V.dir.forEach((G, i) => G.setAttribute('opacity', (.2 + .8 * Math.max(0, Math.sin(T * 2.4 - i * 1.5708))).toFixed(2)));
    },
  };
})());

/* ------------------------------------------------------------------ CMC -- */
Deck.register('cmc', (() => {
  const C = [900, 228], R = 158, n = 6, tau = .35;
  const pos = Array.from({ length: 2 * n }, (_, i) => (i < n ? i + n : i - n));
  const cand = a => (a < n ? Array.from({ length: n }, (_, j) => j + n) : Array.from({ length: n }, (_, j) => j));
  let T, pts = [], bank = [], lossEl, stepN = 0, flows = [];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      U.thumb(fig, 96, 228, 176, { square: true });
      const views = [['L', 92, 'L · lightness'], ['ab', 364, 'ab · color']];
      views.forEach(([im, y, nm], j) => {
        const G = svg('g', { 'data-step': 1 }, g);
        path(G, `M186,${228 + (j ? 28 : -28)} C226,${228 + (j ? 28 : -28)} 226,${y} 258,${y}`, 'edge', { arrow: true });
        U.thumb(fig, 330, y, 136, { square: true, img: im, step: 1 });
        label(fig, 330, y - 86, nm, { cls: 'mono', step: 1 });
        const E = svg('g', { 'data-step': 2 }, g);
        flows.push(flow(path(E, `M400,${y} L462,${y}`, 'edge', { arrow: true }), { n: 1 }));
        trap(E, 536, y, 130, 100, 58, j ? 'enc pos' : 'enc');
        label(fig, 536, y, `f_{\\theta_${j + 1}}`, { tex: true, cls: 'big', step: 2 });
        flows.push(flow(path(E, j ? `M603,${y} C660,${y} 690,296 744,276` : `M603,${y} C660,${y} 690,160 744,180`, 'edge', { arrow: true }), { n: 2 }));
      });
      label(fig, 536, 228, 'separate encoders', { cls: 'mono', step: 2 });
      const sg = svg('g', { 'data-step': 3 }, g);
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, sg);
      label(fig, C[0], C[1] - R - 24, 'shared space', { cls: 'mono', step: 3 });
      const lg = svg('g', {}, sg), pg = svg('g', {}, sg);
      for (let i = 0; i < 2 * n; i++) {
        const col = `var(${PAL[i % n]})`, isL = i < n;
        pts.push(svg('circle', { r: isL ? 10 : 9, style: isL ? `fill:${col}` : `fill:var(--card);stroke:${col};stroke-width:3.5` }, pg));
      }
      this._lines = Array.from({ length: n }, (_, i) => svg('line', { cls: 'edge thin', style: `stroke:var(${PAL[i]});opacity:.5` }, lg));
      lossEl = label(fig, C[0], C[1], '', { cls: 'mono', step: 3 });
      // memory bank
      const bg = svg('g', { 'data-step': 4 }, g);
      label(fig, 1268, 22, 'memory bank (view k)', { cls: 'mono', step: 4 });
      for (let r = 0; r < 9; r++) {
        const row = { age: Math.random() * 8, cells: [] };
        for (let c = 0; c < 7; c++) row.cells.push(svg('rect', { x: 1150 + c * 34, y: 48 + r * 40, width: 28, height: 28, rx: 5, style: `fill:var(${PAL[(r * 3 + c * 5) % 7]})` }, bg));
        bank.push(row);
      }
      path(bg, 'M1140,228 L1066,228', 'edge rep', { arrow: 'ah-rep' });
      label(fig, 1268, 430, 'large, but slightly stale', { cls: 'mono', step: 4 });
      label(fig, 0, 528, '\\Lc_{\\mathrm{CMC}}=\\frac1n\\sum_{i}\\sum_{j}\\sum_{k\\neq j}\\InfoNCE_{\\cacc{s_\\tau}}\\big(\\cvone{y^{(j)}_i},\\,\\cpos{y^{(k)}_i},\\,\\cneg{\\bar Y^{(k)}_i}\\big),\\qquad \\cacc{s_\\tau}=\\cacc{\\scos}/\\chl{\\tau}', { tex: true, display: true, step: 5, cls: 'l eqlbl', style: { fontSize: '24px' } });
      T = trainer(2 * n, pos, cand, tau, 9);
    },
    step(s, n) { stepN = n; },
    frame(t, dt) {
      flows.forEach(f => f.tick(t));
      T.tick(t, dt, stepN >= 3);
      T.th.forEach((a, i) => { const p = onCircle(C, R, a); at(pts[i], { cx: p[0], cy: p[1] }); });
      this._lines.forEach((l, i) => { const p = onCircle(C, R, T.th[i]), q = onCircle(C, R, T.th[i + n]); at(l, { x1: p[0], y1: p[1], x2: q[0], y2: q[1] }); });
      lossEl.textContent = `loss ${T.L.toFixed(2)}`;
      const d = dt / 1000;
      bank.forEach(row => {
        row.age += d * .9;
        if (Math.random() < d * .35) row.age = 0;
        const o = U.clamp(1 - row.age * .1, .22, 1).toFixed(2);
        row.cells.forEach(c => c.setAttribute('opacity', o));
      });
    },
  };
})());

/* --------------------------------------------------------------- SimCLR -- */
/* Left to right: batch → two views per image → shared encoder → points on the sphere → similarity matrix.
   From build 4 the points follow real InfoNCE gradient descent; every ~8 s they scramble and train again. */
Deck.register('simclr', (() => {
  const C = [700, 218], R = 165, n = 4, tau = .3, MX = 1010, MY = 70, MS = 37, items = ['puffin', '🐈', '🚗', '🌻'];
  const Y = i => 74 + i * 96;
  const pos = Array.from({ length: 2 * n }, (_, i) => (i < n ? i + n : i - n));
  const cand = a => Array.from({ length: 2 * n }, (_, k) => k).filter(k => k !== a);
  let T, pts = [], M, vtiles = [], lossEl, stepN = 0, r = U.rng(5), flows = [];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      label(fig, 50, 12, 'batch', { cls: 'mono' });
      label(fig, 210, 12, 'two random views', { cls: 'mono', step: 1 });
      const vg = svg('g', { 'data-step': 1 }, g), eg = svg('g', { 'data-step': 2 }, g);
      items.forEach((it, i) => {
        const y = Y(i), col = `var(${PAL[i]})`;
        const t = U.tile(fig, it, 72); t.move(50, y); t.el.dataset.ringc = col;
        svg('rect', { x: 132, y: y - 40, width: 156, height: 80, rx: 16, cls: 'panel' }, vg);
        path(vg, `M90,${y} L126,${y}`, 'edge thin', { arrow: true });
        [170, 250].forEach(x => { const v = U.tile(fig, it, 60, { step: 1 }); v.move(x, y); v.view(U.view(r, .8)); v.el.dataset.ringc = col; vtiles.push(v); });
        flows.push(flow(path(eg, `M290,${y} L324,${218 + (y - 218) * .55}`, 'edge thin', { arrow: true }), { n: 1, speed: .4 }));
      });
      svg('path', { d: 'M328,28 L418,118 L418,318 L328,408 Z', cls: 'enc' }, eg);
      label(fig, 373, 218, 'f_\\theta,\\,g_\\phi', { tex: true, step: 2 });
      label(fig, 373, 440, 'shared', { cls: 'mono', step: 2 });
      flows.push(flow(path(eg, `M420,218 L526,218`, 'edge', { arrow: true }), { n: 2 }));
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, eg);
      label(fig, C[0], C[1] - R - 22, 'projections z on the unit sphere', { cls: 'mono', step: 2 });
      const pg = svg('g', {}, eg);
      for (let i = 0; i < 2 * n; i++) {
        const col = `var(${PAL[i % n]})`, v1 = i < n;
        pts.push(svg('circle', { r: v1 ? 11 : 10, style: v1 ? `fill:${col}` : `fill:var(--card);stroke:${col};stroke-width:3.5` }, pg));
      }
      lossEl = label(fig, C[0], C[1], '', { cls: 'mono c-rep', step: 4, style: { fontSize: '15px' } });
      // similarity matrix
      const mg = svg('g', { 'data-step': 3 }, g);
      flows.push(flow(path(mg, `M872,218 L972,218`, 'edge', { arrow: true }), { n: 2 }));
      M = U.grid(mg, MX, MY, 2 * n, 2 * n, 34, 3, { rx: 5 });
      for (let i = 0; i < 2 * n; i++) {
        const col = `var(${PAL[i % n]})`, v1 = i < n, st = v1 ? `fill:${col}` : `fill:var(--card);stroke:${col};stroke-width:2.5`;
        svg('circle', { cx: MX - 16, cy: MY + i * MS + 17, r: 6, style: st }, mg);
        svg('circle', { cx: MX + i * MS + 17, cy: MY - 16, r: 6, style: st }, mg);
        svg('rect', { x: MX + pos[i] * MS - 1.5, y: MY + i * MS - 1.5, width: 37, height: 37, rx: 7, cls: 'f-none s-pos', 'stroke-width': 3 }, mg);
      }
      label(fig, MX + 146, 396, 'cosine similarity, 2n × 2n', { cls: 'mono', step: 3 });
      label(fig, MX + 146, 426, 'each row: (2n − 1)-way classification', { cls: 'mono c-rep', step: 4 });
      label(fig, 0, 536, '\\Lc_{\\mathrm{SimCLR}}=\\frac1n\\sum_{i}\\tfrac12\\Big[\\InfoNCE_{\\cacc{s_\\tau}}\\big(\\cvone{z^{(1)}_i},\\,\\cpos{z^{(2)}_i},\\,\\cneg{\\bar Z_i}\\big)+\\InfoNCE_{\\cacc{s_\\tau}}\\big(\\cpos{z^{(2)}_i},\\,\\cvone{z^{(1)}_i},\\,\\cneg{\\bar Z_i}\\big)\\Big]', { tex: true, display: true, step: 5, cls: 'l eqlbl', style: { fontSize: '23px' } });
      T = trainer(2 * n, pos, cand, tau, 13, { lr: .003, clip: 2.5, train: 8500, hold: 2800, scramble: 1800 });   // slow enough to follow
    },
    step(s, n) {
      stepN = n;
      s.querySelectorAll('.tile').forEach(t => { if (t.dataset.ringc) t.style.boxShadow = n >= 2 ? `0 0 0 3px var(--card), 0 0 0 6px ${t.dataset.ringc}, var(--shadow)` : ''; });
    },
    frame(t, dt) {
      flows.forEach(f => f.tick(t));
      T.tick(t, dt, stepN >= 4, () => vtiles.forEach(v => v.view(U.view(r, .8))));
      const th = T.th.map((a, i) => a + (stepN < 4 ? .03 * Math.sin(t / 800 + i) : 0));
      th.forEach((a, i) => { const p = onCircle(C, R, a); at(pts[i], { cx: p[0], cy: p[1] }); });
      for (let i = 0; i < 2 * n; i++) for (let j = 0; j < 2 * n; j++) {
        if (i === j) M.cells[i][j].style.fill = 'var(--bg-3)'; else M.set(i, j, Math.cos(th[i] - th[j]));
      }
      lossEl.textContent = `loss ${T.L.toFixed(2)}`;
    },
  };
})());

/* ------------------------------------------------------- negative sources -- */
Deck.register('negsrc', (() => {
  const OX = 120, OY = 520, W = 980, H = 470;
  const X = L => OX + (L - 3) / 3.6 * W, Yc = c => OY - c * H;
  let B = {}, ring;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      path(g, `M${OX},${OY} L${OX + W + 20},${OY}`, 'edge', { arrow: true }); path(g, `M${OX},${OY} L${OX},${OY - H - 30}`, 'edge', { arrow: true });
      [[3, '10³'], [4, '10⁴'], [5, '10⁵'], [6, '10⁶']].forEach(([L, tx]) => {
        svg('line', { x1: X(L), x2: X(L), y1: OY, y2: OY + 8, cls: 'edge' }, g);
        label(fig, X(L), OY + 30, tx, { style: { fontFamily: 'var(--serif)', fontWeight: 600, fontSize: '26px', color: 'var(--ink-3)' } });
      });
      label(fig, OX + W + 20, OY + 66, 'number of negatives →', { cls: 'mono r' });
      label(fig, OX - 44, OY - H / 2, 'consistency of negatives →', { cls: 'mono', style: { rotate: '-90deg' } });
      label(fig, OX + 14, OY - H - 20, 'fresh: current encoder', { cls: 'mono l' });
      label(fig, OX + 14, OY - 20, 'stale: old encoders', { cls: 'mono l' });
      const bub = (k, L, c, rad, col, step, name, sub, side) => {
        const G = svg('g', { 'data-step': step }, g), x = X(L), y = Yc(c);
        svg('circle', { cx: x, cy: y, r: rad, style: `fill:color-mix(in oklab, var(${col}) 13%, var(--card));stroke:var(${col});stroke-width:2.5` }, G);
        const lb = U.html('div', { cls: 'abs bub-l', 'data-step': step }, fig);
        lb.innerHTML = `<b>${name}</b><span>${sub}</span>`;
        Object.assign(lb.style, side > 0 ? { left: (x + rad + 22) + 'px', top: (y - 34) + 'px' } : { left: (x - rad - 22) + 'px', top: (y - 34) + 'px', translate: '-100% 0', textAlign: 'right' });
        B[k] = { G, x, y, col };
        return G;
      };
      bub('batch', Math.log10(4096), .9, 50, '--v1', 1, 'Batch · SimCLR', 'fresh, but limited by GPU memory', 1);
      bub('bank', Math.log10(1.28e6), .17, 66, '--ink-3', 2, 'Memory bank · CMC, PIRL', 'the whole dataset, but stale', -1);
      bub('queue', Math.log10(65536), .66, 58, '--v2', 3, 'Queue + momentum · MoCo', 'large and consistent', 1);
      // mini stores
      B.batch.cells = []; for (let i = 0; i < 9; i++) B.batch.cells.push(svg('rect', { x: B.batch.x - 25 + (i % 3) * 17, y: B.batch.y - 25 + Math.floor(i / 3) * 17, width: 14, height: 14, rx: 3, style: 'fill:var(--v1)' }, B.batch.G));
      B.bank.cells = []; for (let i = 0; i < 25; i++) B.bank.cells.push({ a: Math.random() * 6, el: svg('rect', { x: B.bank.x - 42 + (i % 5) * 17.5, y: B.bank.y - 42 + Math.floor(i / 5) * 17.5, width: 14, height: 14, rx: 3, style: 'fill:var(--ink-3)' }, B.bank.G) });
      B.queue.cells = []; for (let i = 0; i < 6; i++) B.queue.cells.push(svg('rect', { y: B.queue.y - 8, width: 13, height: 16, rx: 3, style: `fill:var(${PAL[i]})` }, B.queue.G));
      ring = svg('circle', { cx: B.queue.x, cy: B.queue.y, r: 74, cls: 'f-none s-v2', 'stroke-width': 2, 'stroke-dasharray': '4 7', 'data-step': 3 }, g);
    },
    frame(t, dt) {
      const T = t / 1000;
      B.batch.cells.forEach((c, i) => c.setAttribute('opacity', (.7 + .3 * Math.sin(T * 3 + i * .2)).toFixed(2)));
      B.bank.cells.forEach(c => { c.a += dt / 1000; if (Math.random() < dt / 9000) c.a = 0; c.el.setAttribute('opacity', U.clamp(1 - c.a * .14, .18, 1).toFixed(2)); });
      const sh = (T * 1.2) % 1, q = B.queue;
      q.cells.forEach((c, i) => { const x = q.x - 46 + ((i + sh) % 6) * 16; c.setAttribute('x', x.toFixed(1)); c.setAttribute('opacity', (1 - ((i + sh) % 6) / 9).toFixed(2)); });
      ring.setAttribute('r', (74 + 4 * Math.sin(T * 2.2)).toFixed(1));
      ring.style.strokeDashoffset = (-T * 12).toFixed(1);
    },
  };
})());

/* ----------------------------------------------------------------- MoCo -- */
Deck.register('moco', (() => {
  const Ys = 70, Yt = 290, QX = 530, QY = 420, SL = 52, NS = 15;
  let flows = [], q = [], keyDot, enq, stepN = 0, last = null, ema = {}, r = U.rng(19), qg, keyIdx = 0;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const row = (y, teacher) => {
        U.thumb(fig, 50, y, 86).view(teacher ? U.view(r, .9) : U.view(r, .9));
        label(fig, 50, y + 62, teacher ? 'x^+' : 'x^*', { tex: true, cls: teacher ? 'c-pos' : 'c-v1' });
        flows.push(flow(path(g, `M95,${y} L136,${y}`, 'edge', { arrow: true }), { n: 1 }));
        trap(g, 200, y, 120, 90, 56, teacher ? 'enc v2' : 'enc');
        label(fig, 200, y, teacher ? 'f_{\\cvtwo{\\bar\\theta}}' : 'f_{\\cvone{\\theta}}', { tex: true, cls: 'big' });
        flows.push(flow(path(g, `M261,${y} L272,${y}`, 'edge'), { n: 1 }));
        svg('circle', { cx: 300, cy: y, r: 26, cls: teacher ? 'node pos' : 'node v1' }, g);
        label(fig, 300, y, teacher ? 'y^+' : 'y^*', { tex: true, cls: teacher ? 'c-pos' : 'c-v1' });
        flows.push(flow(path(g, `M327,${y} L343,${y}`, 'edge', { arrow: true }), { n: 1 }));
        trap(g, 390, y, 90, 56, 40, teacher ? 'enc v2' : 'enc acc');
        label(fig, 390, y, teacher ? 'g_{\\bar\\phi}' : 'g_\\phi', { tex: true });
        flows.push(flow(path(g, `M436,${y} L452,${y}`, 'edge', { arrow: true }), { n: 1 }));
        svg('circle', { cx: 480, cy: y, r: 26, cls: teacher ? 'node pos' : 'node v1' }, g);
        label(fig, 480, y, teacher ? 'z^+' : 'z^*', { tex: true, cls: teacher ? 'c-pos' : 'c-v1' });
      };
      row(Ys, false); row(Yt, true);
      label(fig, 300, Ys - 54, 'student · query', { cls: 'mono' }); label(fig, 300, Yt + 58, 'teacher · key', { cls: 'mono' });
      path(g, `M200,${Ys + 44} L200,${Yt - 46}`, 'edge dash', { arrow: true });
      label(fig, 214, (Ys + Yt) / 2, 'momentum (EMA)', { cls: 'mono l' });
      label(fig, 390, Yt - 48, 'stop-grad', { cls: 'mono c-rep', step: 2 });
      svg('rect', { x: 575, y: 150, width: 170, height: 60, rx: 14, cls: 'lossbox' }, g);
      label(fig, 660, 180, 'InfoNCE', { cls: 'mono', style: { color: 'var(--rep)', fontSize: '16px' } });
      flows.push(flow(path(g, `M506,${Ys} C560,${Ys} 552,168 573,170`, 'edge', { arrow: true }), { n: 2 }), flow(path(g, `M506,${Yt} C560,${Yt} 552,192 573,190`, 'edge', { arrow: true }), { n: 2 }));
      // queue
      qg = svg('g', { 'data-step': 1 }, g);
      svg('rect', { x: QX - 10, y: QY - 32, width: SL * NS + 12, height: 64, rx: 14, cls: 'panel' }, qg);
      enq = path(qg, `M480,${Yt + 26} L480,${QY - 14} Q480,${QY} 494,${QY} L${QX - 14},${QY}`, 'edge pos', { arrow: 'ah-pos' });
      path(qg, `M660,${QY - 34} L660,214`, 'edge rep', { arrow: 'ah-rep' });
      keyDot = svg('circle', { r: 8, cls: 'f-pos', opacity: 0 }, qg);
      for (let i = 0; i < NS - 2; i++) q.push(mkCell(i));
      label(fig, 676, 300, 'negatives', { cls: 'mono l c-neg', step: 1 });
      label(fig, 470, QY + 50, 'enqueue', { cls: 'mono', step: 1 }); label(fig, QX + SL * NS - 20, QY + 50, 'dequeue', { cls: 'mono', step: 1 });
      label(fig, QX + SL * NS / 2, QY + 50, 'queue of keys  (K = 65 536)', { cls: 'mono', step: 1 });
      // EMA track
      const eg = svg('g', { 'data-step': 2 }, g);
      svg('line', { x1: 30, y1: 540, x2: 470, y2: 540, cls: 'edge line', 'stroke-width': 3 }, eg);
      ema.s = svg('circle', { cy: 540, r: 9, cls: 'f-v1' }, eg); ema.t = svg('circle', { cy: 540, r: 11, cls: 'f-v2' }, eg);
      ema.ls = svg('text', { y: 520, text: 'θ', 'text-anchor': 'middle', style: 'font:italic 600 20px var(--serif);fill:var(--v1)' }, eg);
      ema.lt = svg('text', { y: 572, text: 'θ̄', 'text-anchor': 'middle', style: 'font:italic 600 20px var(--serif);fill:var(--v2)' }, eg);
      ema.xs = 250; ema.xt = 250; ema.goal = 250; ema.last = 0;
      label(fig, 790, 540, '\\cvtwo{\\bar\\theta}\\;\\leftarrow\\;\\alpha\\,\\cvtwo{\\bar\\theta}+(1-\\alpha)\\,\\cvone{\\theta},\\qquad \\alpha\\approx 0.999', { tex: true, step: 2, style: { fontSize: '25px' } });
      label(fig, 1100, 176, '\\Lc_{\\mathrm{MoCo}}=\\frac1n\\sum_i\\InfoNCE_{\\cacc{s_\\tau}}\\big(\\cvone{z^*_i},\\,\\cpos{z^+_i},\\,\\cneg{\\bar Z_i}\\big)', { tex: true, display: true, step: 3, cls: 'eqlbl', style: { fontSize: '26px' } });
      label(fig, 1100, 258, '\\cacc{s_\\tau}(\\cvone{z^*},z)=z^{\\top}\\cvone{z^*}/\\chl{\\tau}', { tex: true, step: 3, style: { fontSize: '25px' } });
      function mkCell(slot) {
        const el = svg('rect', { x: 0, y: QY - 22, width: SL - 8, height: 44, rx: 8, style: `fill:var(${PAL[(keyIdx++) % PAL.length]})`, cls: 'qcell' }, qg);
        el.style.transform = `translate(${QX + slot * SL}px, 0px)`;
        return { el, slot };
      }
      this._mk = mkCell;
    },
    step(s, n) { stepN = n; },
    frame(t, dt) {
      flows.forEach(f => f.tick(t));
      if (stepN >= 1) {
        if (last == null) last = t;
        const ph = t - last, len = this._len || (this._len = enq.getTotalLength());
        if (ph < 650) { const pt = enq.getPointAtLength(ph / 650 * len); at(keyDot, { cx: pt.x, cy: pt.y }); keyDot.setAttribute('opacity', 1); }
        else keyDot.setAttribute('opacity', 0);
        if (ph > 650 && !this._shifted) {
          this._shifted = true;
          q.forEach(c => { c.slot++; c.el.style.transform = `translate(${QX + c.slot * SL}px, 0px)`; if (c.slot >= NS) { c.el.style.opacity = 0; setTimeout(() => c.el.remove(), 700); } });
          q = q.filter(c => c.slot < NS);
          const nc = this._mk(0); nc.el.style.opacity = 0; requestAnimationFrame(() => { nc.el.style.opacity = 1; }); q.push(nc);
        }
        if (ph > 1500) { last = t; this._shifted = false; }
      }
      // EMA demo
      if (t - ema.last > 260) { ema.last = t; ema.goal = U.clamp(ema.goal + (Math.random() - .5) * 150, 50, 450); }
      ema.xs += (ema.goal - ema.xs) * .25; ema.xt += (ema.xs - ema.xt) * .02;
      at(ema.s, { cx: ema.xs }); at(ema.t, { cx: ema.xt }); at(ema.ls, { x: ema.xs }); at(ema.lt, { x: ema.xt });
    },
  };
})());

/* ------------------------------------------------- comparison (visual) -- */
Deck.register('ctable', (() => {
  const r = U.rng(31), A = { batch: [], bank: [], queue: [], patch: [], aug: [], dot: [], cos: [], cpc: [], cmc: [], two: [], one: [], ema: [], augLast: 0, augK: 0 };
  const V = (ic) => svg('svg', { viewBox: '0 0 96 64' }, ic);
  const ICON = {
    batch(ic) { const g = V(ic); A.batch.push(Array.from({ length: 9 }, (_, i) => svg('rect', { x: 23 + (i % 3) * 18, y: 5 + Math.floor(i / 3) * 18, width: 14, height: 14, rx: 3, class: 'f-v1' }, g))); },
    bank(ic) { const g = V(ic); A.bank.push(Array.from({ length: 20 }, (_, i) => ({ a: r() * 8, el: svg('rect', { x: 16 + (i % 5) * 13, y: 6 + Math.floor(i / 5) * 13, width: 10, height: 10, rx: 2, class: 'f-v1' }, g) }))); },
    queue(ic) { const g = V(ic); svg('rect', { x: 4, y: 18, width: 88, height: 28, rx: 8, class: 'panel' }, g);
      A.queue.push(Array.from({ length: 6 }, (_, i) => svg('rect', { y: 23, width: 11, height: 18, rx: 3, style: `fill:var(${PAL[i]})` }, g))); },
    patches(ic) { const g = V(ic); svg('image', { href: IMG.puffin, x: 16, y: 0, width: 64, height: 64, preserveAspectRatio: 'xMidYMid slice' }, g);
      A.patch.push([1, 2].flatMap(k => [svg('line', { x1: 16 + k * 21.3, y1: 0, x2: 16 + k * 21.3, y2: 64, class: 's-card' }, g), svg('line', { x1: 16, y1: k * 21.3, x2: 80, y2: k * 21.3, class: 's-card' }, g)])); },
    lab(ic) { const g = V(ic); [['L', 2], ['ab', 52]].forEach(([k, x]) => { svg('image', { href: IMG[k], x, y: 10, width: 42, height: 42, preserveAspectRatio: 'xMidYMid slice' }, g); svg('rect', { x, y: 10, width: 42, height: 42, class: 'frame' }, g); }); },
    aug(ic) { const d = U.html('div', { cls: 'cg-aug' }, ic); A.aug.push(U.html('img', { src: IMG.puffin, alt: '' }, d)); },
    dot(ic) { const g = V(ic);
      const e = { a: svg('line', { x1: 12, y1: 56, x2: 86, y2: 42, class: 'edge v1', 'stroke-width': 2.5, 'marker-end': 'url(#ah-v1)' }, g),
        proj: svg('line', { x1: 12, y1: 56, class: 'edge acc', 'stroke-width': 5, opacity: .55 }, g),
        drop: svg('line', { class: 'edge dash thin' }, g),
        b: svg('line', { x1: 12, y1: 56, class: 'edge v2', 'stroke-width': 2.5, 'marker-end': 'url(#ah-v2)' }, g) };
      A.dot.push(e); },
    cos(ic) { const g = V(ic); svg('path', { d: 'M56,56 A44,44 0 0 0 12,12', class: 'edge line thin', transform: 'translate(0,0)' }, g);
      A.cos.push({ arc: svg('path', { class: 'edge acc', 'stroke-width': 2.5 }, g), a: svg('line', { x1: 12, y1: 56, class: 'edge v1', 'stroke-width': 2.5, 'marker-end': 'url(#ah-v1)' }, g),
        b: svg('line', { x1: 12, y1: 56, class: 'edge v2', 'stroke-width': 2.5, 'marker-end': 'url(#ah-v2)' }, g) }); },
    cpcpairs(ic) { const g = V(ic); svg('rect', { x: 26, y: 1, width: 13, height: 13, rx: 3, class: 'zbox' }, g);
      A.cpc.push([17, 33, 49].map((y, k) => ({ c: svg('rect', { x: 26, y, width: 13, height: 13, rx: 3, class: 'cc' }, g),
        p: svg('path', { d: `M40,8 C${54 + k * 8},8 ${54 + k * 8},${y + 6} 41,${y + 6}`, class: 'edge acc thin', 'marker-end': 'url(#ah-acc)' }, g) }))); },
    cmcpairs(ic) { const g = V(ic), N = [[16, 52, '--v1'], [80, 52, '--v2'], [48, 8, '--pos']];
      const ls = []; for (let i = 0; i < 3; i++) for (let k = 0; k < 3; k++) if (i !== k) {
        const [x1, y1] = N[i], [x2, y2] = N[k], dx = x2 - x1, dy = y2 - y1, L = Math.hypot(dx, dy), ox = -dy / L * 3, oy = dx / L * 3;
        ls.push(svg('line', { x1: x1 + dx * .2 + ox, y1: y1 + dy * .2 + oy, x2: x1 + dx * .78 + ox, y2: y1 + dy * .78 + oy, class: 'edge acc thin', 'marker-end': 'url(#ah-acc)' }, g)); }
      N.forEach(([x, y, c]) => svg('circle', { cx: x, cy: y, r: 7, style: `fill:var(${c})` }, g)); A.cmc.push(ls); },
    twopairs(ic) { const g = V(ic);
      const p = [svg('path', { d: 'M28,24 C40,8 56,8 66,22', class: 'edge pos', 'stroke-width': 2, 'marker-end': 'url(#ah-pos)' }, g),
                 svg('path', { d: 'M68,40 C56,56 40,56 30,42', class: 'edge pos', 'stroke-width': 2, 'marker-end': 'url(#ah-pos)' }, g)];
      svg('circle', { cx: 22, cy: 32, r: 9, class: 'f-v1' }, g); svg('circle', { cx: 74, cy: 32, r: 8, style: 'fill:var(--card);stroke:var(--v1);stroke-width:3' }, g); A.two.push(p); },
    onepair(ic) { const g = V(ic);
      A.one.push(svg('path', { d: 'M32,32 L62,32', class: 'edge pos', 'stroke-width': 2.5, 'marker-end': 'url(#ah-pos)' }, g));
      svg('circle', { cx: 22, cy: 32, r: 9, class: 'f-acc' }, g); svg('circle', { cx: 74, cy: 32, r: 9, class: 'f-v2' }, g); },
    enc1(ic) { const g = V(ic); trap(g, 48, 32, 44, 48, 28); },
    encm(ic) { const g = V(ic); [['enc', 12], ['enc v2', 32], ['enc acc', 52]].forEach(([c, y]) => trap(g, 48, y, 34, 17, 10, c)); },
    enc2(ic) { const g = V(ic); trap(g, 34, 15, 36, 24, 15); trap(g, 34, 49, 36, 24, 15, 'enc v2');
      A.ema.push(svg('path', { d: 'M56,15 C74,15 74,49 57,49', class: 'edge dash', 'stroke-width': 2, 'marker-end': 'url(#ah-v2)', style: 'stroke:var(--v2)' }, g)); },
  };
  return {
    init(s) {
      const grid = s.querySelector('.cgrid');
      U.html('div', {}, grid);
      ['CPC', 'CMC', 'SimCLR', 'MoCo'].forEach(m => U.html('div', { cls: 'cg-h', text: m }, grid));
      const rows = [
        ['Negatives', [['batch', 'batch'], ['bank', 'memory bank'], ['batch', 'batch'], ['queue', 'queue']]],
        ['Transformations', [['patches', 'random + patches'], ['lab', 'fixed (L, ab)'], ['aug', 'random'], ['aug', 'random']]],
        ['Similarity', [['dot', 'dot product'], ['cos', 'cosine / τ'], ['cos', 'cosine / τ'], ['dot', 'dot product / τ']]],
        ['Positive pairs per image', [['cpcpairs', '$mK'], ['cmcpairs', '$m(m-1)'], ['twopairs', '2'], ['onepair', '1']]],
        ['Encoders', [['enc1', '1'], ['encm', '$m'], ['enc1', '1'], ['enc2', '2']]],
      ];
      rows.forEach(([name, cells], ri) => {
        const rl = U.html('div', { cls: 'cg-rl rise', text: name }, grid); rl.style.setProperty('--i', ri);
        cells.forEach(([kind, cap]) => {
          const c = U.html('div', { cls: 'cg-c rise' }, grid); c.style.setProperty('--i', ri);
          ICON[kind](U.html('div', { cls: 'cg-ic' }, c));
          const sp = U.html('span', {}, c);
          if (cap[0] === '$') U.tex(sp, cap.slice(1)); else sp.textContent = cap;
        });
      });
    },
    frame(t, dt) {
      const T = t / 1000, d = dt / 1000;
      A.batch.forEach(rs => rs.forEach(e => e.setAttribute('opacity', (.6 + .4 * Math.sin(T * 3)).toFixed(2))));
      A.bank.forEach(cs => cs.forEach(c => { c.a += d; if (Math.random() < d / 7) c.a = 0; c.el.setAttribute('opacity', U.clamp(1 - c.a * .14, .15, 1).toFixed(2)); }));
      A.queue.forEach(cs => { const sh = (T * 1.2) % 1; cs.forEach((c, i) => { const k = (i + sh) % 6; c.setAttribute('x', (10 + k * 13.5).toFixed(1)); c.setAttribute('opacity', (Math.min(1, k * 1.5) * (1 - Math.max(0, k - 4.6))).toFixed(2)); }); });
      A.patch.forEach(ls => ls.forEach(l => l.setAttribute('stroke-width', (2 + 2 * (.5 + .5 * Math.sin(T * 1.6))).toFixed(2))));
      if (t - A.augLast > 1100 && A.aug.length) { A.augLast = t; const im = A.aug[A.augK++ % A.aug.length], v = U.view(r, .7); im.style.transform = v.transform; im.style.filter = v.filter; }
      const th = 1.05 + .45 * Math.sin(T * .8);
      A.dot.forEach(e => { const ax = 74, ay = -14, L = Math.hypot(ax, ay), bx = 52 * Math.cos(th), by = -52 * Math.sin(th);
        const k = (bx * ax + by * ay) / (L * L), fx = 12 + ax * k, fy = 56 + ay * k;
        at(e.b, { x2: 12 + bx, y2: 56 + by }); at(e.proj, { x2: fx, y2: fy }); at(e.drop, { x1: 12 + bx, y1: 56 + by, x2: fx, y2: fy }); });
      A.cos.forEach(e => { const a = .25, b = a + th * .9, p = q => [12 + 44 * Math.cos(q), 56 - 44 * Math.sin(q)], s16 = q => [12 + 16 * Math.cos(q), 56 - 16 * Math.sin(q)];
        const pa = p(a), pb = p(b), sa = s16(a), sb = s16(b);
        at(e.a, { x2: pa[0], y2: pa[1] }); at(e.b, { x2: pb[0], y2: pb[1] });
        e.arc.setAttribute('d', `M${sa[0].toFixed(1)},${sa[1].toFixed(1)} A16,16 0 0 0 ${sb[0].toFixed(1)},${sb[1].toFixed(1)}`); });
      const kk = Math.floor(T * 1.4) % 3;
      A.cpc.forEach(ts => ts.forEach((x, k) => { x.c.classList.toggle('fut', k === kk); x.p.setAttribute('opacity', k === kk ? 1 : .25); }));
      const m6 = Math.floor(T * 2) % 6;
      A.cmc.forEach(ls => ls.forEach((l, k) => l.setAttribute('opacity', k === m6 ? 1 : .22)));
      const h2 = Math.floor(T * 1.2) % 2;
      A.two.forEach(ps => ps.forEach((p, k) => p.setAttribute('opacity', k === h2 ? 1 : .3)));
      A.one.forEach(p => p.setAttribute('opacity', (.45 + .55 * Math.max(0, Math.sin(T * 3))).toFixed(2)));
      A.ema.forEach(p => { p.style.strokeDashoffset = (-T * 14).toFixed(1); });
    },
  };
})());

/* -------------------------------------------------- price of negatives -- */
Deck.register('ccons', (() => {
  const G = {}, F = {}, Q = {}, r = U.rng(41);
  const fmt = v => String(v).replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  return {
    init(s) {
      const viz = [...s.querySelectorAll('.dviz')];
      // 1. large batches: images pile onto a GPU until it runs out of memory
      { const sv = svg('svg', { viewBox: '0 0 400 320' }, viz[0]);
        G.count = svg('text', { x: 196, y: 30, 'text-anchor': 'middle', style: 'font:600 22px var(--mono);fill:var(--ink)' }, sv);
        G.drops = Array.from({ length: 16 }, (_, i) => ({ ph: r(), x: 112 + r() * 116, el: svg('rect', { width: 15, height: 15, rx: 4, style: `fill:var(${PAL[i % PAL.length]})` }, sv) }));
        G.smoke = Array.from({ length: 12 }, (_, i) => ({ ph: i / 12, x: 112 + r() * 124, el: svg('circle', { class: 'f-ink2' }, sv) }));
        G.sparks = Array.from({ length: 10 }, (_, i) => ({ a: r() * 6.28, ph: r(), el: svg('circle', { r: 3.5, class: 'f-rep' }, sv) }));
        G.chip = svg('g', {}, sv);
        for (let k = 0; k < 7; k++) { const x = 104 + k * 22; svg('line', { x1: x, y1: 120, x2: x, y2: 130, class: 'edge', 'stroke-width': 3 }, G.chip); svg('line', { x1: x, y1: 250, x2: x, y2: 260, class: 'edge', 'stroke-width': 3 }, G.chip); }
        G.body = svg('rect', { x: 92, y: 130, width: 164, height: 120, rx: 14, class: 'node' }, G.chip);
        G.die = svg('rect', { x: 128, y: 160, width: 92, height: 60, rx: 8, class: 'f-bg3' }, G.chip);
        G.gpu = svg('text', { x: 174, y: 196, 'text-anchor': 'middle', text: 'GPU', style: 'font:600 18px var(--mono);fill:var(--ink-2)' }, G.chip);
        svg('rect', { x: 296, y: 110, width: 28, height: 160, rx: 6, class: 'frame', 'stroke-width': 2 }, sv);
        G.bar = svg('rect', { x: 299, width: 22, rx: 4 }, sv);
        svg('text', { x: 310, y: 292, 'text-anchor': 'middle', text: 'MEMORY', style: 'font:500 11px var(--mono);letter-spacing:1.5px;fill:var(--ink-3)' }, sv);
        G.card = viz[0].closest('.dcard');
        G.toast = U.html('div', { cls: 'toast', html: '<svg viewBox="0 0 24 24"><path d="M12 2 L23 21 H1 Z" fill="#fff"/><path d="M12 9 V14" stroke="var(--rep)" stroke-width="2.6" stroke-linecap="round"/><circle cx="12" cy="17.6" r="1.5" fill="var(--rep)"/></svg><span>CUDA out of memory</span>' }, viz[0]); }
      // 2. a false negative: another bird is pushed away from the puffin
      { const sv = svg('svg', { viewBox: '0 0 400 320' }, viz[1]);
        F.lp = svg('line', { x1: 86, y1: 170, x2: 214, y2: 82, class: 'edge pos dash', 'stroke-width': 2 }, sv);
        F.lc = svg('line', { x1: 86, y1: 170, x2: 330, y2: 96, class: 'edge rep dash thin', opacity: .5 }, sv);
        F.lb = svg('line', { x1: 86, y1: 170, class: 'edge rep dash', 'stroke-width': 2 }, sv);
        F.arr = svg('path', { class: 'edge rep', 'stroke-width': 4, 'marker-end': 'url(#ah-rep)' }, sv);
        const anc = U.tile(viz[1], 'puffin', 92); anc.move(86, 170); anc.ring('var(--v1)');
        const ps = U.tile(viz[1], 'puffin', 66); ps.move(214, 82); ps.view(U.view(r, .6)); ps.ring('var(--pos)');
        const car = U.tile(viz[1], '🚗', 58); car.move(330, 96);
        F.bird = U.tile(viz[1], '🐦', 68, { hue: 200 }); F.bird.ring('var(--rep)');
        label(viz[1], 86, 236, 'anchor', { cls: 'mono c-v1' });
        label(viz[1], 214, 130, 'positive', { cls: 'mono c-pos' });
        F.lbl = label(viz[1], 0, 0, 'false negative', { cls: 'mono c-rep' }); }
      // 3. n images → n² similarities
      { const sv = svg('svg', { viewBox: '0 0 400 320' }, viz[2]);
        Q.cells = []; for (let i = 0; i < 32; i++) for (let j = 0; j < 32; j++) {
          const v = i === j ? null : Math.sin(i * 12.9898 + j * 78.233) * Math.sin((i + j) * 3.7);
          Q.cells.push({ i, j, el: svg('rect', { rx: 1, style: v === null ? 'fill:var(--bg-3)' : `fill:${U.heat(v)}` }, sv) }); }
        Q.n = svg('text', { x: 268, y: 130, style: 'font:600 26px var(--mono);fill:var(--ink)' }, sv);
        Q.n2 = svg('text', { x: 268, y: 170, style: 'font:600 20px var(--mono);fill:var(--rep)' }, sv);
        svg('text', { x: 268, y: 194, text: 'SIMILARITIES', style: 'font:500 11px var(--mono);letter-spacing:1.5px;fill:var(--ink-3)' }, sv);
        Q.stage = -1; }
    },
    frame(t, dt) {
      const T = t / 1000;
      // GPU: 7.2 s loop — batch doubles every 0.5 s, memory fills, then overflow
      { const u = T % 7.2, grow = U.clamp((u - .3) / 3.5), over = u > 3.8 && u < 6.4;
        const L = Math.min(6, Math.floor(grow * 7)), batch = over ? 32768 : 256 * 2 ** L;
        G.count.textContent = `batch = ${fmt(batch)}`;
        const fill = u > 6.4 ? U.lerp(1.45, 0, U.ease((u - 6.4) / .8)) : over ? 1.3 + .15 * Math.sin(T * 9) : grow;
        const h = 160 * fill; at(G.bar, { y: 270 - h, height: Math.max(0, h) });
        G.bar.style.fill = fill > .9 ? 'var(--rep)' : fill > .6 ? 'var(--hl)' : 'var(--pos)';
        const active = over ? 16 : 2 + Math.floor(grow * 12);
        G.fall = (G.fall || 0) + Math.min(dt || 16.7, 50) / 1000 * (.7 + grow * .9);   // integrate, so speeding up never jumps the phase backwards
        G.drops.forEach((d, i) => { const p = (G.fall + d.ph) % 1, on = i < active && u < 6.4;
          at(d.el, { x: d.x, y: 48 + p * 80 }); d.el.setAttribute('opacity', on ? (1 - U.smooth(.85, 1, p)).toFixed(2) : 0); });
        G.chip.setAttribute('transform', over ? `translate(${((Math.random() - .5) * 12).toFixed(1)} ${((Math.random() - .5) * 8).toFixed(1)}) rotate(${((Math.random() - .5) * 3).toFixed(2)} 174 190)` : '');
        G.body.style.stroke = over ? 'var(--rep)' : ''; G.body.style.strokeWidth = over ? '4' : '';
        G.die.style.fill = over ? 'color-mix(in oklab, var(--rep) 35%, var(--card))' : ''; G.gpu.style.fill = over ? 'var(--rep)' : 'var(--ink-2)';
        G.smoke.forEach(sm => { const p = (T * .7 + sm.ph) % 1; at(sm.el, { cx: sm.x + 14 * Math.sin(p * 6 + sm.ph * 9), cy: 126 - p * 120, r: 8 + p * 20 }); sm.el.setAttribute('opacity', over ? (.4 * (1 - p)).toFixed(2) : 0); });
        G.sparks.forEach(sp => { const p = (T * 1.6 + sp.ph) % 1, d = 70 + p * 110; at(sp.el, { cx: 174 + Math.cos(sp.a) * d, cy: 190 - Math.sin(sp.a) * d * .8 }); sp.el.setAttribute('opacity', over ? (1 - p).toFixed(2) : 0); });
        G.toast.classList.toggle('on', u > 3.9 && u < 6.4); G.card.classList.toggle('oom', over); }
      // false negative: 4.8 s loop — rest close, pushed away, hold, return
      { const u = T % 4.8, e = u < .8 ? 0 : u < 2.4 ? U.ease((u - .8) / 1.6) : u < 4 ? 1 : 1 - U.ease((u - 4) / .8);
        const x = U.lerp(176, 330, e), y = U.lerp(236, 250, e);
        F.bird.move(x, y); at(F.lb, { x2: x, y2: y });
        Object.assign(F.lbl.style, { left: x + 'px', top: (y + 52) + 'px' });
        const mo = u > .8 && u < 2.4 ? Math.sin(Math.PI * (u - .8) / 1.6) : 0;
        F.arr.setAttribute('d', `M${(x + 40).toFixed(1)},${(y + 2).toFixed(1)} L${(x + 76).toFixed(1)},${(y + 6).toFixed(1)}`); F.arr.style.opacity = mo.toFixed(2); }
      // n² grid: n = 4, 8, 16, 32, hold, repeat
      { const st = Math.min(3, Math.floor((T % 6.5) / 1.3)), n = [4, 8, 16, 32][st];
        if (st !== Q.stage) {
          Q.stage = st; const cell = 224 / n, gap = Math.max(.6, cell * .1);
          Q.cells.forEach(c => { const on = c.i < n && c.j < n;
            if (on) at(c.el, { x: 16 + c.j * cell, y: 46 + c.i * cell, width: cell - gap, height: cell - gap });
            c.el.setAttribute('opacity', on ? 1 : 0); });
          Q.n.textContent = `n = ${n}`; Q.n2.textContent = `n² = ${fmt(n * n)}`;
        } }
    },
  };
})());

/* --------------------------------------------- sample vs dimension view -- */
Deck.register('bridge', (() => {
  const d = 6, n = 10, r = U.rng(66), eS = U.tw(0), eD = U.tw(0);
  let Z, Zg, Gg, Cg, colH, rowH, stepN = 0;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      Z = Array.from({ length: d }, () => Array.from({ length: n }, () => U.gauss(r)));
      Zg = U.grid(g, 60, 90, d, n, 34, 3, { rx: 5 });
      label(fig, 243, 52, 'Z\\in\\R^{d\\times n}', { tex: true, cls: 'big' });
      label(fig, 243, 330, 'columns: samples · rows: features', { cls: 'mono' });
      colH = svg('rect', { y: 82, width: 40, height: 6 * 37 + 10, rx: 8, cls: 'f-none', style: 'stroke:var(--c-con);stroke-width:3', 'data-step': 1, 'data-until': 1 }, g);
      rowH = svg('rect', { x: 52, width: 10 * 37 + 10, height: 40, rx: 8, cls: 'f-none', style: 'stroke:var(--c-im);stroke-width:3', 'data-step': 2, 'data-until': 2 }, g);
      const s1 = svg('g', { 'data-step': 1 }, g), s2 = svg('g', { 'data-step': 2 }, g);
      Gg = U.grid(s1, 560, 70, n, n, 22, 2, { rx: 3 });
      Cg = U.grid(s2, 960, 74, d, d, 37, 3, { rx: 5 });
      label(fig, 679, 34, '\\ccon{Z^{\\top}Z}\\;:\\;\\text{samples}\\times\\text{samples}', { tex: true, step: 1 });
      label(fig, 1075, 34, '\\cim{ZZ^{\\top}}\\;:\\;\\text{features}\\times\\text{features}', { tex: true, step: 2 });
      label(fig, 679, 340, 'batch contrastive', { cls: 'serif-l', step: 1, style: { color: 'var(--c-con)' } });
      label(fig, 679, 376, 'SimCLR · MoCo · CPC · CMC', { cls: 'mono', step: 1 });
      label(fig, 1075, 340, 'dimension contrastive', { cls: 'serif-l', step: 2, style: { color: 'var(--c-im)' } });
      label(fig, 1075, 376, 'Barlow Twins · VICReg · WMSE', { cls: 'mono', step: 2 });
      label(fig, 679, 428, '\\ccon{\\Lc_{c}}=\\big\\|\\ccon{Z^{\\top}Z}-\\operatorname{diag}(\\ccon{Z^{\\top}Z})\\big\\|_F^2', { tex: true, step: 1, style: { fontSize: '25px' } });
      label(fig, 1075, 428, '\\cim{\\Lc_{nc}}=\\big\\|\\cim{ZZ^{\\top}}-\\operatorname{diag}(\\cim{ZZ^{\\top}})\\big\\|_F^2', { tex: true, step: 2, style: { fontSize: '25px' } });
      label(fig, 704, 515, '\\cim{\\Lc_{nc}}+\\sum_{j}\\|Z_{j,\\cdot}\\|_2^4\\;=\\;\\ccon{\\Lc_{c}}+\\sum_{i}\\|Z_{\\cdot,i}\\|_2^4', { tex: true, display: true, step: 3, cls: 'eqlbl' });
      label(fig, 704, 572, 'for a doubly-normalized Z: the same objective up to norm terms', { cls: 'mono', step: 3 });
    },
    step(s, n2) { stepN = n2; eS.to(n2 >= 1 ? 1 : 0, 2600); eD.to(n2 >= 2 ? 1 : 0, 2600); },
    frame(t) {
      const T = t / 1000, rho = .992, q = Math.sqrt(1 - rho * rho);
      for (let i = 0; i < d; i++) for (let j = 0; j < n; j++) { Z[i][j] = rho * Z[i][j] + q * U.gt(); Zg.set(i, j, Z[i][j] / 2); }
      const cn = Array.from({ length: n }, (_, j) => Math.hypot(...Z.map(row => row[j])) || 1);
      const rn = Z.map(row => Math.hypot(...row) || 1);
      const es = eS.v, ed = eD.v;
      for (let a = 0; a < n; a++) for (let b = 0; b < n; b++) {
        let v = 0; for (let i = 0; i < d; i++) v += Z[i][a] * Z[i][b]; v /= cn[a] * cn[b];
        Gg.set(a, b, a === b ? 1 : v * (1 - es));
      }
      for (let a = 0; a < d; a++) for (let b = 0; b < d; b++) {
        let v = 0; for (let j = 0; j < n; j++) v += Z[a][j] * Z[b][j]; v /= rn[a] * rn[b];
        Cg.set(a, b, a === b ? 1 : v * (1 - ed));
      }
      colH.setAttribute('x', (55 + Math.floor((T * 2.2) % n) * 37).toString());
      rowH.setAttribute('y', (85 + Math.floor((T * 1.6) % d) * 37).toString());
    },
  };
})());
})();
