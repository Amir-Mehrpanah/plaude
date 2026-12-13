/* ==========================================================================
   pitches.js — shared helpers, the title backdrop and the overview cards
   ========================================================================== */
(() => {
'use strict';
const { svg } = U;
const P = window.P = {};

P.at = (el, o) => { for (const k in o) el.setAttribute(k, typeof o[k] === 'number' ? o[k].toFixed(1) : o[k]); };
P.onCircle = (c, R, a) => [c[0] + R * Math.cos(a), c[1] - R * Math.sin(a)];
P.dark = () => { const t = document.documentElement.dataset.theme; return t ? t === 'dark' : matchMedia('(prefers-color-scheme: dark)').matches; };

/* theme colours for canvas drawing, refreshed when the theme changes */
P.cols = (() => {
  let v = null; const c = {};
  const names = ['--ink', '--ink-2', '--ink-3', '--line', '--bg', '--bg-2', '--bg-3', '--card', '--v1', '--v2', '--pos', '--neg', '--rep', '--acc', '--hl',
    '--c-pre', '--c-im', '--c-ts', '--c-con', '--c-clu'];
  return () => { if (v !== Deck.themeV) { v = Deck.themeV; names.forEach(n => { c[n] = U.css(n); }); c.dark = P.dark(); } return c; };
})();

/* a canvas positioned inside a figure or slide, kept sharp at the current stage scale */
P.canvas = (parent, x, y, w, h) => {
  const cv = U.html('canvas', { cls: 'pcv' }, parent);
  Object.assign(cv.style, { position: 'absolute', left: x + 'px', top: y + 'px', width: w + 'px', height: h + 'px', pointerEvents: 'none' });
  const o = { cv, w, h, k: 0, g: cv.getContext('2d'),
    begin() {
      const k = Math.max(1, Deck.scale * Math.min(2, window.devicePixelRatio || 1));
      if (Math.abs(k - o.k) > 1e-3) { o.k = k; cv.width = Math.round(w * k); cv.height = Math.round(h * k); }
      o.g.setTransform(o.k, 0, 0, o.k, 0, 0); o.g.clearRect(0, 0, w, h); return o.g;
    } };
  return o;
};

/* the puffin, as pixels (ImageData) or as a blurred data URL */
const puffin = () => new Promise(res => { const im = new Image(); im.onload = () => res(im); im.src = IMG.puffin; });
P.pixels = size => puffin().then(im => {
  const c = document.createElement('canvas'); c.width = c.height = size;
  const g = c.getContext('2d'); g.drawImage(im, 0, 0, size, size); return g.getImageData(0, 0, size, size);
});
P.blurred = (small, size) => puffin().then(im => {
  let src = im, s = 323;
  for (const n of [small, small * 3, size]) {           // down, then up in two smooth steps
    const c = document.createElement('canvas'); c.width = c.height = n;
    const g = c.getContext('2d'); g.imageSmoothingQuality = 'high'; g.drawImage(src, 0, 0, s, s, 0, 0, n, n); src = c; s = n;
  }
  return src.toDataURL('image/jpeg', .92);
});

/* a row of K bars; zero line at y + h·zero; set(values, pixels per unit) */
P.bars = (g, x, y, w, h, K, o = {}) => {
  const gap = o.gap ?? 3, bw = (w - gap * (K - 1)) / K, z = y + h * (o.zero ?? 1), rects = [];
  svg('line', { x1: x - 3, x2: x + w + 3, y1: z, y2: z, cls: 'edge line thin' }, g);
  for (let i = 0; i < K; i++) rects.push(svg('rect', { x: x + i * (bw + gap), y: z, width: bw, height: 0, rx: Math.min(2, bw / 3), cls: o.cls || 'f-ink3' }, g));
  return { rects, set(vals, sc) {
    vals.forEach((v, i) => {
      const hh = U.clamp(v * sc, -h * (1 - (o.zero ?? 1)), h * (o.zero ?? 1));
      P.at(rects[i], { y: hh >= 0 ? z - hh : z, height: Math.max(.6, Math.abs(hh)) });
    });
  } };
};

/* a random SimCLR-style augmentation: CSS transform + filter and the names of the operations used */
P.aug = (r = Math.random, k = 1) => {
  const ops = ['crop'], s = 1.1 + r() * .8 * k, tx = (r() - .5) * 24 * k, ty = (r() - .5) * 24 * k;
  const fx = r() < .5 ? -1 : 1; if (fx < 0) ops.push('flip');
  let filt = '';
  if (r() < .8) { ops.push('colour'); filt += `hue-rotate(${Math.round((r() - .5) * 120 * k)}deg) saturate(${(.5 + r() * 1.1).toFixed(2)}) brightness(${(.8 + r() * .4).toFixed(2)}) `; }
  if (r() < .2) { ops.push('grey'); filt += 'grayscale(1) '; }
  if (r() < .5) { ops.push('blur'); filt += `blur(${(.7 + r() * 1.4).toFixed(1)}px) `; }
  return { transform: `scale(${(s * fx).toFixed(3)}, ${s.toFixed(3)}) translate(${tx.toFixed(1)}%, ${ty.toFixed(1)}%)`, filter: filt.trim() || 'none', ops };
};

/* InfoNCE on angles (2-D unit vectors): gradient wrt the angles and the mean loss */
P.nceGrad = (th, pos, cand, tau) => {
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
};

/* train → hold → scramble loop over angles */
P.trainer = (n, pos, cand, tau, seed, o = {}) => {
  const r = U.rng(seed), LR = o.lr ?? .035, CLIP = o.clip ?? 6, TRAIN = o.train ?? 4500, HOLD = o.hold ?? 2200, SCR = o.scramble ?? 1100;
  const T = { th: Array.from({ length: n }, () => r() * 6.28), from: null, to: null, ph: 'train', t0: 0, L: 0,
    reset(t) { T.from = T.th.slice(); T.to = T.th.map(() => r() * 6.28); T.ph = 'scramble'; T.t0 = t; },
    tick(t, dt, onScramble) {
      if (T.ph === 'scramble') {
        const e = U.ease(U.clamp((t - T.t0) / SCR));
        T.th = T.from.map((a, i) => a + U.wrap(T.to[i] - a) * e);
        if (e >= 1) { T.ph = 'train'; T.t0 = t; }
      } else {
        const { g, L } = P.nceGrad(T.th, pos, cand, tau); T.L = L;
        if (T.ph === 'train') { const lr = LR * Math.min(dt, 34) / 16.7; T.th = T.th.map((a, i) => a - lr * U.clamp(g[i], -CLIP, CLIP)); }
        if (T.ph === 'train' && t - T.t0 > TRAIN) { T.ph = 'hold'; T.t0 = t; }
        if (T.ph === 'hold' && t - T.t0 > HOLD) { T.reset(t); onScramble?.(); }
      }
    } };
  return T;
};

/* the family colour of each paper, in slide order */
P.FAM = ['--c-ts', '--c-con', '--c-pre', '--c-im', '--c-im', '--c-im', '--c-pre', '--c-pre', '--c-im', '--c-con'];

const mixHex = (a, b, t) => {             // blend two #rrggbb colours
  const p = h => [1, 3, 5].map(i => parseInt(h.trim().slice(i, i + 2), 16)), A = p(a), B = p(b);
  return `rgb(${A.map((v, i) => Math.round(v + (B[i] - v) * t)).join(',')})`;
};
/* ---------------------------------------------------------------- title -- */
/* A round Gaussian cloud of points sorts itself into ten small clusters (2 × 5, one per paper, in its family
   colour), holds, and dissolves again: 24 s loop. */
Deck.register('title', (() => {
  const N = 760, PER = 24, r = U.rng(9), CX = 1190, CY = 450;
  const cen = Array.from({ length: 10 }, (_, k) => [918 + (k % 5) * 136, 352 + Math.floor(k / 5) * 196]);
  let C, pts, t0 = 0;
  return {
    init(s) {
      C = P.canvas(s, 0, 0, 1600, 900); s.insertBefore(C.cv, s.firstChild);
      pts = Array.from({ length: N }, (_, i) => {
        const k = i % 10, a = r() * 6.2832;
        return { k, gx: U.gauss(r) * 118, gy: U.gauss(r) * 118, ox: U.gauss(r) * 15, oy: U.gauss(r) * 15, ph: r() * 6.28, sp: .3 + r() * .4, a,
          d: U.clamp(.5 + (cen[k][0] - CX) / 1400 + (r() - .5) * .35) };
      });
    },
    enter() { t0 = performance.now(); },
    frame(t) {
      const g = C.begin(), c = P.cols(), T = t / 1000, u = ((t - t0) / 1000) % PER, grey = c['--ink-3'];
      for (const p of pts) {
        const a0 = U.smooth(0, 1, (u - 2.5 - p.d * 2.5) / 2.6), a1 = U.smooth(0, 1, (u - 17 - p.d * 2.2) / 2.6), e = a0 * (1 - a1);
        const w = 7 * (1 - e) + 2.5, cx = cen[p.k][0], cy = cen[p.k][1];
        const rot = T * .05;                                   // the cloud turns slowly
        const gx = CX + p.gx * Math.cos(rot) - p.gy * Math.sin(rot), gy = CY + p.gx * Math.sin(rot) + p.gy * Math.cos(rot);
        const x = U.lerp(gx, cx + p.ox, e) + w * Math.sin(T * p.sp + p.ph), y = U.lerp(gy, cy + p.oy, e) + w * Math.cos(T * p.sp * .9 + p.ph * 1.3);
        g.globalAlpha = c.dark ? .62 + .3 * e : .5 + .4 * e;
        g.fillStyle = mixHex(grey, c[P.FAM[p.k]], U.smooth(.15, .85, e));
        g.beginPath(); g.arc(x, y, 2.6 + .6 * e, 0, 6.2832); g.fill();
      }
      g.globalAlpha = 1;
    },
  };
})());

/* ------------------------------------------------------------- overview -- */
/* Ten cards, each with a tiny looping version of its slide's figure. Clicking a card opens that slide. */
Deck.register('overview', (() => {
  const A = [];
  const glyph = {
    dino(g) {   // teacher (sharp) and student (soft) distributions; the student follows
      const T = P.bars(svg('g', {}, g), 18, 14, 86, 70, 8, { cls: 'f-v2', gap: 3 }), S = P.bars(svg('g', {}, g), 122, 14, 86, 70, 8, { cls: 'f-v1', gap: 3 });
      svg('text', { x: 61, y: 98, text: 'teacher', 'text-anchor': 'middle' }, g); svg('text', { x: 165, y: 98, text: 'student', 'text-anchor': 'middle' }, g);
      let pk = 2, last = -1e9, sv = new Array(8).fill(1 / 8);
      return t => {
        if (t - last > 2600) { last = t; pk = (pk + 3 + Math.floor(Math.random() * 4)) % 8; }
        const tv = U.softmax(Array.from({ length: 8 }, (_, i) => (i === pk ? 2.2 : 0) / .45));
        sv = sv.map((v, i) => v + (U.softmax(Array.from({ length: 8 }, (_, j) => (j === pk ? 2.2 : 0) / 1.1))[i] - v) * .03);
        T.set(tv, 66); S.set(sv, 66);
      };
    },
    simclr(g) {  // three pairs on a circle pulled together after each re-augmentation
      const C = [113, 50], R = 40, cols = ['--v1', '--pos', '--v2'];
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, g);
      const P2 = cols.map(c => ({ c, a: Math.random() * 6.28, b: Math.random() * 6.28,
        ln: svg('line', { cls: 'edge pos thin' }, g), d1: svg('circle', { r: 5, style: `fill:var(${c})` }, g), d2: svg('circle', { r: 4.5, style: `fill:var(--card);stroke:var(${c});stroke-width:2.5` }, g) }));
      let last = -1e9;
      return t => {
        if (t - last > 3200) { last = t; P2.forEach((p, i) => { const base = i * 2.09 + Math.random() * .8; p.a = base + (Math.random() - .5) * 2.4; p.b = base + (Math.random() - .5) * 2.4; p.goal = base; }); }
        P2.forEach(p => { p.a += U.wrap(p.goal - p.a) * .035; p.b += U.wrap(p.goal + .18 - p.b) * .035;
          const x = P.onCircle(C, R, p.a), y = P.onCircle(C, R, p.b);
          P.at(p.d1, { cx: x[0], cy: x[1] }); P.at(p.d2, { cx: y[0], cy: y[1] }); P.at(p.ln, { x1: x[0], y1: x[1], x2: y[0], y2: y[1] }); });
      };
    },
    mae(g) {     // 6 × 4 patches, 75% masked, re-masked every few seconds
      const cells = [];
      for (let i = 0; i < 4; i++) for (let j = 0; j < 6; j++) cells.push(svg('rect', { x: 50 + j * 21, y: 8 + i * 21, width: 19, height: 19, rx: 3 }, g));
      let last = -1e9;
      return t => {
        if (t - last < 2400) return; last = t;
        const idx = [...cells.keys()].sort(() => Math.random() - .5), vis = new Set(idx.slice(0, 6));
        cells.forEach((c, i) => { c.style.fill = vis.has(i) ? `color-mix(in oklab, var(--c-pre) ${45 + (i * 37) % 40}%, var(--card))` : 'var(--bg-3)'; c.style.transition = 'fill .5s'; });
      };
    },
    lejepa(g) {  // a cloud, one rotating direction, the histogram of its projections against N(0,1)
      const r = U.rng(4), pts = Array.from({ length: 70 }, () => [U.gauss(r), U.gauss(r)]);
      const ax = svg('line', { cls: 'edge thin dash' }, g), dots = pts.map(() => svg('circle', { r: 1.9, style: 'fill:var(--c-im);opacity:.75' }, g));
      const curve = svg('path', { cls: 'f-none', style: 'stroke:var(--hl);stroke-width:2' }, g), hist = svg('path', { style: 'fill:color-mix(in oklab, var(--acc) 45%, transparent)' }, g);
      return t => {
        const e = .5 - .5 * Math.cos(t / 1000 * 2 * Math.PI / 6), sx = 1 + 1.6 * (1 - e), sy = .25 + .75 * e, ang = t / 2600;
        const a = [Math.cos(ang), Math.sin(ang)], C = [62, 50], S = 14, HB = [], NB = 13;
        for (let i = 0; i < NB; i++) HB.push(0);
        pts.forEach((p, i) => { const x = p[0] * sx, y = p[1] * sy; P.at(dots[i], { cx: C[0] + x * S, cy: C[1] - y * S });
          const s = x * a[0] + y * a[1], b = Math.floor((s + 3.25) / .5); if (b >= 0 && b < NB) HB[b]++; });
        P.at(ax, { x1: C[0] - a[0] * 46, y1: C[1] + a[1] * 46, x2: C[0] + a[0] * 46, y2: C[1] - a[1] * 46 });
        let d = '', cd = '';
        HB.forEach((h, i) => { const x0 = 132 + i * 6.6, hh = h / pts.length / .5 * 120; d += `M${x0.toFixed(1)},86 h5.6 v${(-hh).toFixed(1)} h-5.6 Z `; });
        for (let i = 0; i <= 40; i++) { const s = -3.25 + i * 6.5 / 40, x = 132 + (s + 3.25) / .5 * 6.6, y = 86 - Math.exp(-s * s / 2) / 2.5066 * 120; cd += (i ? 'L' : 'M') + x.toFixed(1) + ',' + y.toFixed(1); }
        hist.setAttribute('d', d); curve.setAttribute('d', cd);
      };
    },
    ident(g) {   // a coloured Gaussian twisted into a spiral and untwisted
      const r = U.rng(6), pts = Array.from({ length: 140 }, () => { const x = U.gauss(r), y = U.gauss(r); return { x, y, el: svg('circle', { r: 2, style: `fill:hsl(${(Math.atan2(y, x) * 57.3 + 360) % 360} 65% ${45 + 12 * Math.min(1.6, Math.hypot(x, y))}%)` }, g) }; });
      return t => {
        const e = .5 - .5 * Math.cos(t / 1000 * 2 * Math.PI / 7), k = 1.5 * e;
        pts.forEach(p => { const R = Math.hypot(p.x, p.y), a = Math.atan2(p.y, p.x) + k * R; P.at(p.el, { cx: 113 + R * Math.cos(a) * 17, cy: 50 - R * Math.sin(a) * 17 }); });
      };
    },
    latent(g) {  // a small tree whose levels light up from the root
      const lv = [[113], [63, 163], [38, 88, 138, 188], [26, 51, 76, 101, 126, 151, 176, 201]], Y = [10, 38, 64, 88], els = [];
      lv.forEach((xs, l) => xs.forEach((x, i) => {
        if (l) edge(x, Y[l], lv[l - 1][i >> 1], Y[l - 1]);
        els.push({ l, el: svg(l === 3 ? 'rect' : 'circle', l === 3 ? { x: x - 7, y: Y[l] - 7, width: 14, height: 14, rx: 3 } : { cx: x, cy: Y[l], r: 6.5 }, g) });
      }));
      function edge(x1, y1, x2, y2) { svg('line', { x1, y1, x2, y2, cls: 'edge line thin' }, g); }
      return t => {
        const u = (t / 1000) % 5;
        els.forEach(e => { const on = u > .3 + e.l * .5 && u < 4.4; e.el.style.fill = on ? (e.l === 3 ? 'var(--c-pre)' : 'var(--c-im)') : 'var(--bg-3)'; e.el.style.transition = 'fill .35s'; });
      };
    },
    cleandift(g) {  // a noisy square and a clean square
      const N = 7, a = [], b = [];
      for (let i = 0; i < N; i++) for (let j = 0; j < N; j++) {
        a.push(svg('rect', { x: 36 + j * 10, y: 15 + i * 10, width: 10, height: 10 }, g));
        b.push(svg('rect', { x: 120 + j * 10, y: 15 + i * 10, width: 10, height: 10 }, g));
      }
      svg('path', { d: 'M110,50 L116,50', cls: 'edge', 'marker-end': 'url(#ah)' }, g);
      const base = Array.from({ length: N * N }, (_, k) => { const i = k / N | 0, j = k % N; return .5 + .45 * Math.sin(i * .9 + j * .5) * Math.cos(j * .7 - i * .3); });
      return t => {
        const nz = .35 + .3 * Math.sin(t / 900);
        base.forEach((v, k) => { a[k].style.fill = U.heat(U.clamp(v + (Math.random() - .5) * 2 * nz, -1, 1)); b[k].style.fill = U.heat(v); });
      };
    },
    recon(g) {   // a decaying spectrum split into top (amber) and bottom (violet), with a sweeping cursor
      const bars = [];
      for (let i = 0; i < 24; i++) { const h = 80 * Math.exp(-i * .16) + 3; bars.push(svg('rect', { x: 20 + i * 8, y: 90 - h, width: 6, height: h, rx: 1.5, style: `fill:var(${i < 4 ? '--hl' : i >= 14 ? '--acc' : '--line'})` }, g)); }
      const cur = svg('line', { y1: 4, y2: 94, cls: 'edge rep' }, g);
      return t => { const u = ((t / 1000) % 7) / 6, x = 20 + 192 * (1 - Math.pow(1 - U.clamp(u), .45)); P.at(cur, { x1: x, x2: x }); };
    },
    lewm(g) {    // the T-block pushed onto its target
      svg('rect', { x: 36, y: 4, width: 154, height: 92, rx: 10, cls: 'panel' }, g);
      const TP = 'M-18,-14 h36 v9 h-13 v24 h-10 v-24 h-13 Z';
      svg('path', { d: TP, cls: 'f-none', style: 'stroke:var(--pos);stroke-width:1.6;stroke-dasharray:4 3', transform: 'translate(150 48) rotate(20)' }, g);
      const T = svg('path', { d: TP, style: 'fill:var(--c-pre)' }, g), ag = svg('circle', { r: 5, cls: 'f-v1' }, g);
      return t => {
        const u = U.ease(U.clamp((((t / 1000) % 6) - .5) / 4)), x = U.lerp(74, 150, u), y = U.lerp(60, 48, u), a = U.lerp(-35, 20, u);
        T.setAttribute('transform', `translate(${x.toFixed(1)} ${y.toFixed(1)}) rotate(${a.toFixed(1)})`);
        P.at(ag, { cx: x - 26 + 4 * Math.sin(t / 300), cy: y + 12 });
      };
    },
    duality(g) {  // two small matrices from one shimmering K, and two equal bars
      const r = U.rng(2), M = 4, N = 6, K = Array.from({ length: M }, () => Array.from({ length: N }, () => U.gauss(r)));
      const G = U.grid(g, 26, 8, N, N, 9, 1.5), Cv = U.grid(g, 112, 20, M, M, 12, 2);
      const b1 = svg('rect', { x: 180, width: 10, rx: 2, style: 'fill:var(--c-con)' }, g), b2 = svg('rect', { x: 196, width: 10, rx: 2, style: 'fill:var(--c-im)' }, g);
      return () => {
        for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) K[i][j] = .985 * K[i][j] + .17 * U.gt();
        let fro = 0;
        for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) { let v = 0; for (let i = 0; i < M; i++) v += K[i][a] * K[i][b]; G.set(a, b, v / 4); fro += v * v; }
        for (let a = 0; a < M; a++) for (let b = 0; b < M; b++) { let v = 0; for (let j = 0; j < N; j++) v += K[a][j] * K[b][j]; Cv.set(a, b, v / 6); }
        const h = U.clamp(Math.sqrt(fro) * 5, 10, 86);
        P.at(b1, { y: 92 - h, height: h }); P.at(b2, { y: 92 - h, height: h });
      };
    },
  };
  /* Lucky puffins: one puffin per presenter (window.PRESENTERS in index.html), each in its own colour, perched on a
     wire above the cards. Saying "I'm feeling lucky" or "lucky puffins" (and only that) sends them all hopping across
     the cards. Each lands on a different paper, drawn uniformly at random; the
     card lights up in that puffin's colour and shows its presenter. Papers nobody drew dim. Saying it again redraws. */
  const PUF = { body: [[167,32],[181,31],[194,37],[202,46],[213,53],[225,66],[231,80],[233,92],[221,93],[209,92],[201,93],[206,104],[209,120],[208,140],[203,158],[194,175],[180,191],[166,203],[150,218],[136,224],[118,220],[102,210],[88,204],[68,205],[48,209],[33,212],[41,201],[46,191],[42,181],[53,175],[66,167],[74,150],[86,133],[100,114],[116,98],[133,91],[137,75],[142,57],[150,43],[158,35]],
    belly: [[176,40],[190,38],[199,46],[200,64],[198,88],[203,104],[205,122],[204,142],[199,160],[190,176],[176,190],[162,198],[166,180],[172,160],[175,138],[174,116],[170,98],[168,80],[170,58]],
    beak: [[198,44],[213,53],[225,66],[231,80],[233,92],[221,93],[209,92],[200,93],[204,70]],
    legs: [[[159,204],[157,234]], [[127,222],[139,257]]], feet: [[[152,232],[168,230],[203,240],[196,255],[170,258]], [[132,254],[146,256],[182,273],[176,281],[150,274]]] };
  const smooth = pts => { const n = pts.length; let d = `M${pts[0][0]},${pts[0][1]}`;
    for (let i = 0; i < n; i++) { const p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
      d += ` C${(p1[0] + (p2[0] - p0[0]) / 6).toFixed(1)},${(p1[1] + (p2[1] - p0[1]) / 6).toFixed(1)} ${(p2[0] - (p3[0] - p1[0]) / 6).toFixed(1)},${(p2[1] - (p3[1] - p1[1]) / 6).toFixed(1)} ${p2[0]},${p2[1]}`; }
    return d + 'Z'; };
  const WHO = window.PRESENTERS || [];
  const COLS = ['#2b6ae0', '#e04e37', '#119c78', '#8150d8', '#c8961e', '#d64d8f', '#1795b8', '#17181c'];
  const PH = 60, PW = PH * 210 / 260, WY = 199, WX0 = 600, WX1 = 1504;        // puffin size; the wire they perch on
  let slideEl, cards = [], ov, cv, parts = [], birds = [], busy = 0;
  const cardAt = j => { const c = cards[j]; return [ov.offsetLeft + c.offsetLeft + c.offsetWidth / 2, ov.offsetTop + c.offsetTop + 3]; };
  const perchAt = i => [WX0 + (WX1 - WX0) * (i + .5) / Math.max(1, birds.length), WY];
  const nodeAt = (b, node) => (node < 0 ? perchAt(b.i) : cardAt(node));      // node −1: on the wire
  const ink = c => (c === '#17181c' ? 'var(--ink)' : c);                     // the black puffin's text in dark mode
  const grid = i => [i % 5, Math.floor(i / 5)];
  function initPick(s) {
    slideEl = s; ov = s.querySelector('.ov'); cards = [...s.querySelectorAll('.pc')];
    cards.forEach(c => U.html('div', { cls: 'pc-who' }, c));
    const wire = U.html('div', { cls: 'wire' }, s); Object.assign(wire.style, { left: (WX0 - 14) + 'px', top: WY + 'px', width: (WX1 - WX0 + 14) + 'px' });
    birds = WHO.map((who, i) => {
      const col = COLS[i % COLS.length], el = U.html('div', { cls: 'puf' }, s);
      el.innerHTML = `<svg viewBox="28 26 210 260" width="${PW.toFixed(0)}" height="${PH}"><g class="puf-in">
        <path class="puf-body" style="fill:${col}" d="${smooth(PUF.body)}"/><path class="puf-belly" d="${smooth(PUF.belly)}"/>
        ${PUF.legs.map(([a, b]) => `<line class="puf-leg" x1="${a[0]}" y1="${a[1]}" x2="${b[0]}" y2="${b[1]}"/>`).join('')}
        ${PUF.feet.map(f => `<path class="puf-foot" d="${smooth(f)}"/>`).join('')}
        <path class="puf-beak" d="${smooth(PUF.beak)}"/><circle class="puf-eye" cx="183" cy="56" r="6"/></g></svg>`;
      const tag = U.html('div', { cls: 'puf-name', text: who.name }, s); tag.style.color = ink(col);
      return { i, who, col, el, inner: el.querySelector('.puf-in'), tag, node: -1, hops: null, face: i % 2 ? -1 : 1, sq: 0, look: Math.random() * 4000 };
    });
    cv = P.canvas(s, 0, 0, 1600, 900); cv.cv.style.zIndex = 4;
    addEventListener('deck:lucky', () => {                                    // the spoken phrase works from any slide
      const i = Deck.slides.indexOf(slideEl);
      if (Deck.idx === i) lucky(performance.now());
      else { Deck.via('voice “I’m feeling lucky”', () => Deck.go(i, 0)); setTimeout(() => lucky(performance.now()), 1100); }
    });
  }
  function walk(from, target) {                    // wander between neighbouring cards, then make for the target
    const seq = []; let cur = from;
    if (cur < 0) { cur = Math.floor(Math.random() * 5); seq.push(cur); }     // off the wire onto a top-row card
    for (let k = 0, W = 4 + Math.floor(Math.random() * 5); k < W; k++) {
      const [c0, r0] = grid(cur), nb = cards.map((_, j) => j).filter(j => { const [c1, r1] = grid(j); return j !== cur && Math.abs(c1 - c0) <= 1 && Math.abs(r1 - r0) <= 1; });
      cur = nb[Math.floor(Math.random() * nb.length)]; seq.push(cur);
    }
    while (cur !== target) { const [c0, r0] = grid(cur), [c1, r1] = grid(target); cur = (r0 + Math.sign(r1 - r0)) * 5 + c0 + Math.sign(c1 - c0); seq.push(cur); }
    if (seq[seq.length - 1] !== target) seq.push(target);
    return seq;
  }
  function lucky(t) {
    if (busy || !birds.length) return;
    cards.forEach(c => { c.classList.remove('picked', 'dim'); c.querySelector('.pc-who').classList.remove('on'); });
    const order = cards.map((_, j) => j);
    for (let j = order.length - 1; j > 0; j--) { const k = Math.floor(Math.random() * (j + 1)); [order[j], order[k]] = [order[k], order[j]]; }   // Fisher–Yates
    birds.forEach((b, k) => {
      const seq = walk(b.node, order[k % order.length]), n = seq.length;
      b.hops = { seq, k: 0, from: b.node, t0: t + k * 150, dur: seq.map((_, q) => 170 + 600 * Math.pow(q / Math.max(1, n - 1), 2.4)) };
    });
    busy = birds.length;
  }
  function puff(x, y, col, n, power) {
    for (let i = 0; i < n; i++) { const a = -Math.PI * (.08 + .84 * Math.random()), v = power * (.35 + Math.random() * .65);
      parts.push({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, life: 1, r: 2 + Math.random() * 3, col }); }
  }
  function setBird(b, x, y) {
    b.el.style.transform = `translate(${(x - PW / 2).toFixed(1)}px, ${(y - PH).toFixed(1)}px)`;
    b.tag.style.transform = `translate(${x.toFixed(1)}px, ${(y - PH - 8).toFixed(1)}px)`;
  }
  function pickFrame(t, dt) {
    if (!birds.length) return;
    const ms = Math.min(dt || 16.7, 50);
    for (const b of birds) {
      const H = b.hops;
      if (H && t >= H.t0) {
        const p = U.clamp((t - H.t0) / H.dur[H.k]), e = U.ease(p);
        const [x0, y0] = nodeAt(b, H.from), [x1, y1] = nodeAt(b, H.seq[H.k]), dist = Math.hypot(x1 - x0, y1 - y0);
        if (Math.abs(x1 - x0) > 1) b.face = Math.sign(x1 - x0);
        setBird(b, U.lerp(x0, x1, e), U.lerp(y0, y1, e) - (30 + dist * .16) * 4 * e * (1 - e));
        if (p >= 1) {
          H.from = H.seq[H.k]; b.node = H.from; H.k++; H.t0 = t; b.sq = 1;
          const last = H.k >= H.seq.length;
          puff(x1, y1, b.col === '#17181c' ? P.cols()['--ink'].trim() : b.col, last ? 34 : 2, last ? .5 : .12);
          if (last) {
            b.hops = null; busy--;
            const c = cards[b.node], who = c.querySelector('.pc-who');
            c.style.setProperty('--pc', ink(b.col)); c.classList.add('picked');
            who.textContent = b.who.date ? `${b.who.name} · ${b.who.date}` : b.who.name;
            who.style.background = ink(b.col); who.style.color = b.col === '#17181c' ? 'var(--bg)' : '#fff'; who.classList.add('on');
            if (!busy) cards.forEach(cc => cc.classList.toggle('dim', !cc.classList.contains('picked')));
          }
        }
      } else {
        if (t - b.look > 3600 + b.i * 530) { b.look = t; b.face = -b.face; }            // now and then each looks around
        const [x, y] = nodeAt(b, b.node);
        setBird(b, x, y - (b.node >= 0 ? 6 : 0) - 1.2 * Math.abs(Math.sin(t / 480 + b.i)));
      }
      b.tag.style.opacity = b.node < 0 && !b.hops ? 1 : 0;
      b.sq = Math.max(0, b.sq - ms / 260);
      const sq = 1 - .16 * Math.sin(b.sq * Math.PI);
      b.inner.setAttribute('transform', `translate(133 281) scale(${b.face * (2 - sq)} ${sq}) translate(-133 -281)`);
    }
    // landing sparks
    const g = cv.begin();
    parts = parts.filter(q => q.life > 0);
    for (const q of parts) {
      q.vy += .0011 * ms; q.x += q.vx * ms; q.y += q.vy * ms; q.life -= ms / 1100;
      g.globalAlpha = Math.max(0, q.life); g.fillStyle = q.col; g.beginPath(); g.arc(q.x, q.y, q.r * (.4 + .6 * q.life), 0, 6.2832); g.fill();
    }
    g.globalAlpha = 1;
  }
  return {
    init(s) {
      initPick(s);
      s.querySelectorAll('.pc').forEach(card => {
        const id = card.dataset.go, g = card.querySelector('svg');
        if (glyph[id]) A.push(glyph[id](g));
        card.addEventListener('click', e => {
          e.stopPropagation();
          const i = Deck.slides.findIndex(x => x.id === id);
          if (i >= 0) Deck.via('overview card', () => Deck.go(i, 0));
        });
      });
    },
    enter() {},
    frame(t, dt) { A.forEach(f => f(t)); pickFrame(t, dt); },
  };
})());
})();
