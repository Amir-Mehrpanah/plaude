/* ==========================================================================
   pitches-theory.js — identifiability of LeJEPA, latent-prediction sample complexity,
   learning by reconstruction, contrastive / non-contrastive duality
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, flow } = U;
const { at } = P;

/* --------------------------------------------------------- identifiability -- */
/* Live, after the paper's Figure 1. 460 latent points z ~ N(0, I), coloured by the angle and radius of z, move
   under a smooth stationary Gaussian motion (each point z(t) = a cos ωt + b sin ωt, so z(t) ~ N(0, I) at all t);
   three of them leave trails. Middle: the observation x = g(z), a norm-dependent rotation (spiral). Right: the
   LeJEPA optimum f(x) = Qz, the same picture rotated. Build 1: Hermite spectrum, correlation ρ^d per degree d. */
Deck.register('ident', (() => {
  const n = 460, S = 42, RP = 150, PC = [[150, 186], [500, 186], [850, 186]], KAP = 1.9, PSI = 2.25;
  const r = U.rng(5);
  let cv, pts = [], tr = [], cols = null, colV = -1, bars = [], stepN = 0, rho = .8, linL;
  const mapA = (x, y) => [PC[0][0] + x * S, PC[0][1] - y * S];
  const mapB = (x, y) => { const R = Math.hypot(x, y), a = Math.atan2(y, x) + KAP * R; return [PC[1][0] + R * Math.cos(a) * S, PC[1][1] - R * Math.sin(a) * S]; };
  const mapC = (x, y) => [PC[2][0] + (Math.cos(PSI) * x - Math.sin(PSI) * y) * S, PC[2][1] - (Math.sin(PSI) * x + Math.cos(PSI) * y) * S];
  const MAPS = [mapA, mapB, mapC];
  function palette() {
    if (colV === Deck.themeV) return; colV = Deck.themeV;
    const dark = P.dark(); cols = [];
    for (let h = 0; h < 72; h++) { cols.push([]); for (let l = 0; l < 6; l++) cols[h].push(`hsl(${h * 5} ${dark ? 70 : 62}% ${dark ? 42 + l * 7 : 34 + l * 7.5}%)`); }
  }
  const He = [x => x, x => x * x - 1, x => x ** 3 - 3 * x, x => x ** 4 - 6 * x * x + 3, x => x ** 5 - 10 * x ** 3 + 15 * x, x => x ** 6 - 15 * x ** 4 + 45 * x * x - 15];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      PC.forEach(c => svg('circle', { cx: c[0], cy: c[1], r: RP, cls: 'panel' }, g));
      path(g, 'M306,186 L342,186', 'edge', { arrow: true }); path(g, 'M656,186 L692,186', 'edge', { arrow: true });
      label(fig, 324, 162, 'g', { tex: true }); label(fig, 674, 162, 'f', { tex: true, cls: 'c-v1' });
      label(fig, 150, 20, 'world latents', { cls: 'mono' }); label(fig, 500, 20, 'observations', { cls: 'mono' }); label(fig, 850, 20, 'LeJEPA representation', { cls: 'mono c-v1' });
      label(fig, 150, 362, 'z\\sim\\mathcal N(0,I)', { tex: true }); label(fig, 500, 362, 'x=g(z)', { tex: true }); label(fig, 850, 362, 'f(x)=Qz', { tex: true, cls: 'c-v1' });
      cv = P.canvas(fig, 0, 0, 1000, 380);
      for (let i = 0; i < n; i++) pts.push({ a: [U.gauss(r), U.gauss(r)], b: [U.gauss(r), U.gauss(r)], w: .16 + r() * .22, ph: r() * 6.28, x: 0, y: 0 });
      [7, 40, 93].forEach(i => { pts[i].w = .24; tr.push({ i, h: [] }); });
      // build 1: Hermite spectrum
      const bg = svg('g', { 'data-step': 1 }, g);
      for (let d = 1; d <= 6; d++) {
        const x = 520 + (d - 1) * 76;
        bars.push(svg('rect', { x, width: 46, rx: 4, style: d === 1 ? 'fill:var(--acc)' : 'fill:color-mix(in oklab, var(--acc) 32%, var(--card));stroke:color-mix(in oklab, var(--acc) 45%, var(--line));stroke-width:1' }, bg));
        let hp = ''; const f = He[d - 1], M = Math.max(...Array.from({ length: 41 }, (_, j) => Math.abs(f(-2.4 + j * .12))));
        for (let j = 0; j <= 40; j++) { const u = -2.4 + j * .12; hp += (j ? 'L' : 'M') + (x + 23 + u * 9.5).toFixed(1) + ',' + (548 - f(u) / M * 13).toFixed(1); }
        svg('path', { d: hp, cls: 'f-none', style: 'stroke:var(--ink-3);stroke-width:1.6' }, bg);
      }
      svg('line', { x1: 510, x2: 966, y1: 522, y2: 522, cls: 'edge line thin' }, bg);
      linL = label(fig, 543, 400, 'linear', { cls: 'mono c-acc', step: 1 });
      label(fig, 220, 452, '\\mathbb{E}\\big[\\tilde H_d(\\cvone{z})\\,\\tilde H_d(\\cpos{z\'})\\big]=\\cacc{\\rho}^{\\,d}', { tex: true, step: 1, style: { fontSize: '27px' } });
      label(fig, 220, 504, 'cross-view correlation of the degree-d part', { cls: 'mono', step: 1 });
    },
    step(s, k) { stepN = k; },
    frame(t) {
      palette();
      const g = cv.begin(), T = t / 1000;
      for (const p of pts) { const c = Math.cos(p.w * T + p.ph), sn = Math.sin(p.w * T + p.ph); p.x = p.a[0] * c + p.b[0] * sn; p.y = p.a[1] * c + p.b[1] * sn; }
      for (const q of tr) { const p = pts[q.i]; q.h.push([p.x, p.y]); if (q.h.length > 70) q.h.shift(); }
      const dark = P.dark();
      MAPS.forEach(F => {
        g.lineWidth = 1.2; g.strokeStyle = dark ? 'rgba(236,235,230,.22)' : 'rgba(25,27,32,.16)';     // six straight rays through the latent space, mapped
        for (let k = 0; k < 6; k++) {
          const a = k * Math.PI / 3; g.beginPath();
          for (let j = 0; j <= 40; j++) { const R = j / 40 * 3.3, m = F(R * Math.cos(a), R * Math.sin(a)); if (j) g.lineTo(m[0], m[1]); else g.moveTo(m[0], m[1]); }
          g.stroke();
        }
        for (const p of pts) {
          const R = Math.hypot(p.x, p.y), h = Math.floor(((Math.atan2(p.y, p.x) * 57.2958 + 360) % 360) / 5), l = Math.min(5, Math.floor(R / .5));
          const q = F(p.x, p.y);
          g.fillStyle = cols[h][l]; g.beginPath(); g.arc(q[0], q[1], 2.7, 0, 6.2832); g.fill();
        }
        g.lineWidth = 1.8; g.strokeStyle = dark ? 'rgba(236,235,230,.7)' : 'rgba(25,27,32,.6)'; g.lineCap = 'round'; g.lineJoin = 'round';
        for (const q of tr) {
          g.beginPath(); q.h.forEach((z, j) => { const m = F(z[0], z[1]); if (j) g.lineTo(m[0], m[1]); else g.moveTo(m[0], m[1]); }); g.stroke();
          const e = q.h[q.h.length - 1], m = F(e[0], e[1]); g.fillStyle = g.strokeStyle; g.beginPath(); g.arc(m[0], m[1], 4.5, 0, 6.2832); g.fill();
        }
      });
      if (stepN >= 1) {
        rho = .74 + .14 * Math.sin(T * .7);
        bars.forEach((b, d) => { const h = 112 * Math.pow(rho, d + 1); at(b, { y: 522 - h, height: h }); });
        linL.style.top = (522 - 112 * rho - 18).toFixed(1) + 'px';
      }
    },
  };
})());

/* ------------------------------------------------- latent-prediction theory -- */
/* A random hierarchy (s = 2, m = 2 rules per symbol, v = 4 symbols per level) is generated top-down, at depths
   2 to 5 in turn. When the tree is complete, the blue arc marks latent prediction (neighbouring hidden symbols),
   the gold arc token prediction (a masked token). Right: the sample-complexity scalings from the paper
   (v = 8, m = 3 for the plot), with a marker at the current depth. */
Deck.register('latent', (() => {
  const v = 4, m = 2, PER = 5200, LS = [2, 3, 4, 5], X0 = 26, X1 = 496, YT = 64, YB = 452;
  const PAL = ['--v1', '--v2', '--pos', '--acc'];
  const r = U.rng(31);
  const rules = Array.from({ length: 6 }, () => { const used = new Set(); return Array.from({ length: v }, () => Array.from({ length: m }, () => { let q; do { q = [Math.floor(r() * v), Math.floor(r() * v)]; } while (used.has(q.join())); used.add(q.join()); return q; })); });
  const PX = L => 612 + (L - 2) * 70, lo = Math.log(8 * 9), hi = Math.log(8 * 3 ** 8), PY = lp => 462 - (lp - lo) / (hi - lo) * 392;
  const curves = { tok: L => Math.log(8 * 3 ** (L + 1)), sup: L => Math.log(8 * 3 ** L), lat: () => Math.log(8 * 27) };
  let fig, tg, cyc = -1, t0 = 0, nodes = [], arcs = [], Lnow = U.tw(2), mk, mkd = {};
  function build(L) {
    tg.innerHTML = ''; nodes = [];
    const lv = []; lv[L] = [Math.floor(r() * v)];
    for (let l = L; l >= 1; l--) { lv[l - 1] = []; lv[l].forEach(sym => lv[l - 1].push(...rules[l][sym][Math.floor(r() * m)])); }
    const xs = []; xs[0] = lv[0].map((_, i) => X0 + (i + .5) * (X1 - X0) / lv[0].length);
    for (let l = 1; l <= L; l++) xs[l] = lv[l].map((_, i) => (xs[l - 1][2 * i] + xs[l - 1][2 * i + 1]) / 2);
    const Y = l => YB - l * (YB - YT) / L, rad = Math.max(6.5, 13 - L * 1.3), tk = Math.min(24, (X1 - X0) / lv[0].length - 5);
    const eg = svg('g', {}, tg), ng = svg('g', {}, tg);
    for (let l = L; l >= 0; l--) lv[l].forEach((sym, i) => {
      const grp = svg('g', { opacity: 0 }, l ? ng : ng), x = xs[l][i], y = Y(l), col = `var(${PAL[sym]})`;
      if (l < L) { const pl = svg('line', { x1: x, y1: y, x2: xs[l + 1][i >> 1], y2: Y(l + 1), cls: 'edge line', opacity: 0 }, eg); nodes.push({ el: pl, l, edge: true }); }
      if (l) svg('circle', { cx: x, cy: y, r: rad, style: `fill:color-mix(in oklab, ${col} 22%, var(--card));stroke:${col};stroke-width:2.2` }, grp);
      else svg('rect', { x: x - tk / 2, y: y - tk / 2, width: tk, height: tk, rx: 3.5, style: `fill:${col}` }, grp);
      nodes.push({ el: grp, l, x, y });
    });
    // prediction arcs, shown once the tree is complete
    const a1 = [xs[1][1], Y(1)], a2 = [xs[1][Math.min(2, xs[1].length - 1)], Y(1)];
    if (xs[1].length < 3) a2[0] = xs[1][0];
    const lp = path(tg, `M${a2[0]},${a2[1] - rad - 4} C${a2[0]},${a2[1] - 46} ${a1[0]},${a1[1] - 46} ${a1[0]},${a1[1] - rad - 4}`, 'edge dash', { arrow: 'ah-v1' });
    lp.style.stroke = 'var(--c-im)'; lp.setAttribute('stroke-width', 2.5);
    const n0 = lv[0].length, t1 = [xs[0][n0 - 1], Y(0)], t2 = [xs[0][n0 - 2], Y(0)];
    const tp = path(tg, `M${t2[0]},${t2[1] + tk / 2 + 4} C${t2[0]},${t2[1] + 40} ${t1[0]},${t1[1] + 40} ${t1[0]},${t1[1] + tk / 2 + 4}`, 'edge dash', { arrow: true });
    tp.style.stroke = 'var(--c-pre)'; tp.setAttribute('stroke-width', 2.5);
    const q = svg('g', {}, tg);
    svg('rect', { x: t1[0] - tk / 2 - 1, y: t1[1] - tk / 2 - 1, width: tk + 2, height: tk + 2, rx: 3.5, cls: 'f-bg3', style: 'stroke:var(--c-pre);stroke-width:1.5' }, q);
    svg('text', { x: t1[0], y: t1[1] + 1, text: '?', 'text-anchor': 'middle', 'dominant-baseline': 'central', style: 'font:600 13px var(--sans);fill:var(--ink-2)' }, q);
    arcs = [lp, tp, q]; arcs.forEach(a => a.setAttribute('opacity', 0));
    return L;
  }
  return {
    init(s) {
      fig = s.querySelector('.fig'); const g = fig.querySelector('svg');
      tg = svg('g', {}, g);
      label(fig, 261, 24, 'hidden symbols', { cls: 'mono' }); label(fig, 261, 512, 'tokens', { cls: 'mono' });
      // plot
      const pg = svg('g', {}, g);
      svg('line', { x1: 596, x2: 976, y1: 476, y2: 476, cls: 'edge', 'stroke-width': 1.5 }, pg);
      svg('line', { x1: 596, x2: 596, y1: 476, y2: 46, cls: 'edge', 'stroke-width': 1.5 }, pg);
      for (let L = 2; L <= 7; L++) { svg('line', { x1: PX(L), x2: PX(L), y1: 476, y2: 483, cls: 'edge thin' }, pg); svg('text', { x: PX(L), y: 502, text: L, 'text-anchor': 'middle' }, pg); }
      label(fig, 786, 532, 'depth L', { cls: 'mono' }); label(fig, 596, 26, 'samples needed (log scale)', { cls: 'mono l' });
      const line = (f, col, w) => { let d = ''; for (let i = 0; i <= 50; i++) { const L = 2 + i / 10; d += (i ? 'L' : 'M') + PX(L).toFixed(1) + ',' + PY(f(L)).toFixed(1); } svg('path', { d, cls: 'f-none', style: `stroke:var(${col});stroke-width:${w};stroke-linecap:round` }, pg); };
      line(curves.sup, '--ink-3', 3); line(curves.tok, '--c-pre', 3.5); line(curves.lat, '--c-im', 4);
      [['token prediction', '--c-pre'], ['supervised', '--ink-3'], ['latent prediction', '--c-im']].forEach(([nm, c], i) => {
        const y = 66 + i * 30;
        svg('line', { x1: 626, x2: 652, y1: y, y2: y, style: `stroke:var(${c});stroke-width:4;stroke-linecap:round` }, pg);
        label(fig, 664, y, nm, { cls: 'mono l', style: { color: `var(${c})` } });
      });
      label(fig, 972, PY(curves.tok(7)) + 4, 'v\\,m^{L+1}', { tex: true, cls: 'l' });
      label(fig, 972, PY(curves.sup(7)) + 4, 'v\\,m^{L}', { tex: true, cls: 'l' });
      label(fig, 972, PY(curves.lat(7)), 'v\\,m^{3}', { tex: true, cls: 'l' });
      mk = svg('line', { y1: 170, y2: 476, cls: 'edge thin dash' }, pg);
      ['tok', 'sup', 'lat'].forEach((k, i) => { mkd[k] = svg('circle', { r: 6.5, style: `fill:var(${['--c-pre', '--ink-3', '--c-im'][i]});stroke:var(--bg);stroke-width:2.5` }, pg); });
    },
    enter() { t0 = performance.now(); cyc = -1; },
    frame(t) {
      const ms = Math.max(0, t - t0), k = Math.floor(ms / PER), u = ms % PER;
      if (k !== cyc) { cyc = k; const L = build(LS[k % LS.length]); Lnow.to(L, 900); }
      const L = LS[cyc % LS.length], out = U.smooth(PER - 500, PER - 80, u);
      nodes.forEach(nd => { const a = U.smooth(0, 1, (u - 250 - (L - nd.l) * 380) / 300) * (1 - out); nd.el.setAttribute('opacity', (nd.edge ? a * .9 : a).toFixed(2)); });
      const done = 250 + (L + 1) * 380 + 300, ar = U.smooth(0, 1, (u - done) / 400) * (1 - out);
      arcs.forEach(a => a.setAttribute('opacity', ar.toFixed(2)));
      const Lv = Lnow.v, x = PX(Lv);
      at(mk, { x1: x, x2: x });
      for (const kk in mkd) at(mkd[kk], { cx: x, cy: PY(curves[kk](Lv)) });
    },
  };
})());

/* ------------------------------------------------- learning by reconstruction -- */
/* PCA of all 8 × 8 patches (stride 2) of the 128 px puffin, each colour channel a sample. Top components
   (90% of the variance) and bottom components (20%) reconstructed with overlap-averaging; the bottom image is
   contrast-stretched. Left: the reconstruction from the first k components, built up slowly one component at a
   time (cross-fading between successive k) until all 64 give the image back; the cursor on the eigenvalue
   spectrum (log) below marks k. Accuracies are the paper's (TinyImageNet). */
Deck.register('recon', (() => {
  const RES = 128, PS = 8, STR = 2, D = PS * PS, IMS = 186, IX = [101, 407, 713], IY = 52;
  const BX0 = 40, BX1 = 960, BY = 518, BH = 116, SW = 14000, HOLD = 2600, REW = 1600, PER = SW + HOLD + REW;
  let cvs = [], rctx, rLbl, cum = [], snaps = [], bars = [], cursor, ready = false, lam = [], kTop = 0, botSet = [], lastKf = -1, t0 = 0;
  const xOf = k => BX0 + (BX1 - BX0) * k / D;
  function jacobi(A, n) {            // symmetric eigen-decomposition; returns {val, vec (columns)}
    const V = new Float64Array(n * n); for (let i = 0; i < n; i++) V[i * n + i] = 1;
    for (let sweep = 0; sweep < 12; sweep++) {
      let off = 0; for (let p = 0; p < n; p++) for (let q = p + 1; q < n; q++) off += A[p * n + q] ** 2;
      if (off < 1e-14) break;
      for (let p = 0; p < n; p++) for (let q = p + 1; q < n; q++) {
        const apq = A[p * n + q]; if (Math.abs(apq) < 1e-13) continue;
        const th = (A[q * n + q] - A[p * n + p]) / (2 * apq), tt = Math.sign(th || 1) / (Math.abs(th) + Math.sqrt(th * th + 1)), c = 1 / Math.sqrt(tt * tt + 1), s = tt * c;
        for (let k = 0; k < n; k++) { const akp = A[k * n + p], akq = A[k * n + q]; A[k * n + p] = c * akp - s * akq; A[k * n + q] = s * akp + c * akq; }
        for (let k = 0; k < n; k++) { const apk = A[p * n + k], aqk = A[q * n + k]; A[p * n + k] = c * apk - s * aqk; A[q * n + k] = s * apk + c * aqk; }
        for (let k = 0; k < n; k++) { const vkp = V[k * n + p], vkq = V[k * n + q]; V[k * n + p] = c * vkp - s * vkq; V[k * n + q] = s * vkp + c * vkq; }
      }
    }
    const idx = [...Array(n).keys()].sort((a, b) => A[b * n + b] - A[a * n + a]);
    return { val: idx.map(i => Math.max(1e-12, A[i * n + i])), vec: idx.map(i => Array.from({ length: n }, (_, k) => V[k * n + i])) };
  }
  function compute(img) {
    const N = RES, ch = [0, 1, 2].map(c => { const a = new Float32Array(N * N); for (let i = 0; i < N * N; i++) a[i] = img.data[i * 4 + c] / 255; return a; });
    const pos = []; for (let y = 0; y + PS <= N; y += STR) for (let x = 0; x + PS <= N; x += STR) pos.push([x, y]);
    const NS = pos.length * 3, X = new Float32Array(NS * D), mu = new Float64Array(D);
    pos.forEach(([x, y], pi) => { for (let c = 0; c < 3; c++) { const o = (pi * 3 + c) * D; for (let dy = 0; dy < PS; dy++) for (let dx = 0; dx < PS; dx++) { const v = ch[c][(y + dy) * N + x + dx]; X[o + dy * PS + dx] = v; mu[dy * PS + dx] += v; } } });
    for (let k = 0; k < D; k++) mu[k] /= NS;
    for (let s = 0; s < NS; s++) for (let k = 0; k < D; k++) X[s * D + k] -= mu[k];
    const Cv = new Float64Array(D * D);
    for (let s = 0; s < NS; s++) { const o = s * D; for (let a = 0; a < D; a++) { const xa = X[o + a]; if (!xa) continue; for (let b = a; b < D; b++) Cv[a * D + b] += xa * X[o + b]; } }
    for (let a = 0; a < D; a++) for (let b = a; b < D; b++) { Cv[a * D + b] /= NS; Cv[b * D + a] = Cv[a * D + b]; }
    const { val, vec } = jacobi(Cv, D); lam = val;
    const tot = val.reduce((a, b) => a + b, 0); let cum = 0; kTop = 0; while (cum / tot < .9) cum += val[kTop++];
    let bs = 0; botSet = []; for (let k = D - 1; k >= 0; k--) { if ((bs + val[k]) / tot > .2) break; bs += val[k]; botSet.push(k); }
    const coef = new Float32Array(NS * D);
    for (let s = 0; s < NS; s++) for (let k = 0; k < D; k++) { let v = 0; const e = vec[k], o = s * D; for (let j = 0; j < D; j++) v += X[o + j] * e[j]; coef[s * D + k] = v; }
    const cnt = new Float32Array(N * N); pos.forEach(([x, y]) => { for (let dy = 0; dy < PS; dy++) for (let dx = 0; dx < PS; dx++) cnt[(y + dy) * N + x + dx]++; });
    const acc = [0, 1, 2].map(() => new Float32Array(N * N));
    const addComp = (k, target) => pos.forEach(([x, y], pi) => { for (let c = 0; c < 3; c++) { const w = coef[(pi * 3 + c) * D + k], e = vec[k]; for (let dy = 0; dy < PS; dy++) for (let dx = 0; dx < PS; dx++) target[c][(y + dy) * N + x + dx] += w * e[dy * PS + dx]; } });
    const meanImg = [0, 1, 2].map(() => new Float32Array(N * N));
    pos.forEach(([x, y]) => { for (let c = 0; c < 3; c++) for (let dy = 0; dy < PS; dy++) for (let dx = 0; dx < PS; dx++) meanImg[c][(y + dy) * N + x + dx] += mu[dy * PS + dx]; });
    const toCanvas = (src, f) => { const cnv = document.createElement('canvas'); cnv.width = cnv.height = N; const g = cnv.getContext('2d'), im = g.createImageData(N, N); for (let i = 0; i < N * N; i++) { for (let c = 0; c < 3; c++) im.data[i * 4 + c] = U.clamp(f(src[c][i] / Math.max(1, cnt[i]), c, i), 0, 1) * 255; im.data[i * 4 + 3] = 255; } g.putImageData(im, 0, 0); return cnv; };
    const withMean = (c, i) => meanImg[c][i] / Math.max(1, cnt[i]);
    snaps = [];
    for (let k = 0; k < D; k++) { addComp(k, acc); snaps.push(toCanvas(acc, (v, c, i) => v + withMean(c, i))); }
    const bot = [0, 1, 2].map(() => new Float32Array(N * N)); botSet.forEach(k => addComp(k, bot));
    let mx = 1e-6; for (let c = 0; c < 3; c++) for (let i = 0; i < N * N; i++) mx = Math.max(mx, Math.abs(bot[c][i] / Math.max(1, cnt[i])));
    return { top: snaps[kTop - 1], bot: toCanvas(bot, v => .5 + v / mx * .5 * 1.6) };
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      IX.forEach((x, i) => {
        const w = U.html('div', { cls: 'cvpanel' }, fig); Object.assign(w.style, { left: x + 'px', top: IY + 'px', width: IMS + 'px', height: IMS + 'px', overflow: 'hidden' });
        const c = U.html('canvas', {}, w); c.width = c.height = RES; Object.assign(c.style, { width: '100%', height: '100%', display: 'block' });
        if (i === 0) rctx = c.getContext('2d'); else cvs.push(c);
        if (i) w.style.boxShadow = `0 0 0 3px var(${i === 1 ? '--hl' : '--acc'}), var(--shadow)`;
      });
      rLbl = label(fig, IX[0] + IMS / 2, 22, '', { cls: 'mono', style: { textAlign: 'center', lineHeight: '1.45' } });
      const t1 = label(fig, IX[1] + IMS / 2, 22, '', { cls: 'mono', style: { color: 'var(--hl)', textAlign: 'center', lineHeight: '1.45' } });
      const t2 = label(fig, IX[2] + IMS / 2, 22, '', { cls: 'mono', style: { color: 'var(--acc)', textAlign: 'center', lineHeight: '1.45' } });
      label(fig, IX[1] + IMS / 2, 272, '45%', { cls: 'big-pct', style: { color: 'var(--hl)' } });
      label(fig, IX[2] + IMS / 2, 272, '55%', { cls: 'big-pct', style: { color: 'var(--acc)' } });
      label(fig, (IX[1] + IX[2] + IMS) / 2, 306, 'test accuracy on TinyImageNet, from the paper', { cls: 'mono' });
      const bg = svg('g', {}, g);
      svg('line', { x1: BX0 - 6, x2: BX1 + 6, y1: BY, y2: BY, cls: 'edge line' }, bg);
      for (let k = 0; k < D; k++) bars.push(svg('rect', { x: xOf(k) + 1.5, width: (BX1 - BX0) / D - 3.5, y: BY - 4, height: 4, rx: 2, cls: 'f-line' }, bg));
      label(fig, (BX0 + BX1) / 2, 540, 'principal components of the patches, by variance (log scale)', { cls: 'mono' });
      cursor = svg('line', { y1: BY - BH - 18, y2: BY + 4, cls: 'edge rep', 'stroke-width': 2.5 }, g);
      P.pixels(RES).then(img => {
        const out = compute(img);
        cvs[0].getContext('2d').drawImage(out.top, 0, 0); cvs[1].getContext('2d').drawImage(out.bot, 0, 0);
        const tot = lam.reduce((a, b) => a + b, 0); let c0 = 0; cum = lam.map(v => (c0 += v) / tot);
        t1.innerHTML = `top ${kTop} of ${D} components<br>${Math.round(lam.slice(0, kTop).reduce((a, b) => a + b, 0) / tot * 100)}% of the variance`;
        t2.innerHTML = `bottom ${botSet.length} of ${D} components<br>${Math.round(botSet.reduce((a, k) => a + lam[k], 0) / tot * 100)}% of the variance`;
        const l0 = Math.log(lam[D - 1]), l1 = Math.log(lam[0]);
        bars.forEach((b, k) => { const h = 6 + (Math.log(lam[k]) - l0) / (l1 - l0) * BH; at(b, { y: BY - h, height: h }); b.setAttribute('class', k < kTop ? 'f-hl' : botSet.includes(k) ? 'f-acc' : 'f-line'); });
        ready = true;
      });
    },
    enter() { t0 = performance.now(); lastKf = -1; },
    frame(t) {
      if (!ready) return;
      // add components slowly, hold the full image, rewind
      const u = (t - t0) % PER;
      const kf = u < SW ? 1 + (D - 1) * U.ease(u / SW) : u < SW + HOLD ? D : D - (D - 1) * U.ease((u - SW - HOLD) / REW);
      const x = BX0 + (BX1 - BX0) * kf / D;
      at(cursor, { x1: x, x2: x });
      bars.forEach((b, i) => { b.style.opacity = i < kf ? 1 : .4; });
      if (Math.abs(kf - lastKf) < .004) return;
      lastKf = kf;
      const k0 = Math.floor(kf), f = kf - k0;                      // between k0 and k0 + 1 components: cross-fade
      rctx.globalAlpha = 1; rctx.drawImage(snaps[Math.max(0, k0 - 1)], 0, 0);
      if (f > .01 && k0 < D) { rctx.globalAlpha = f; rctx.drawImage(snaps[k0], 0, 0); rctx.globalAlpha = 1; }
      const k = Math.round(kf), pct = Math.round(cum[k - 1] * 100);
      rLbl.innerHTML = k >= D ? `all ${D} components<br>the image` : `first ${k} of ${D} components<br>${pct}% of the variance`;
    },
  };
})());

/* ------------------------------------------------------------- duality -- */
/* K (M = 8 dimensions × N = 12 samples), its Gram matrix KᵀK and covariance KKᵀ, computed live. The loop runs
   gradient descent on L_c (columns kept at unit norm), then scrambles K, then gradient descent on L_nc (rows kept
   at norm √(N/M)). The two bars are the two sides of the duality: off-diagonal loss plus norm terms; their total
   lengths are always equal, ‖KᵀK‖²_F = ‖KKᵀ‖²_F. */
Deck.register('duality', (() => {
  const M = 8, N = 12, PH = [['c', 5600], ['hold', 900], ['scr', 1300], ['nc', 5600], ['hold', 900], ['scr', 1300]];
  const PER = PH.reduce((a, p) => a + p[1], 0), BX = 330, BL = 560;
  const r = U.rng(66);
  let K = [], Kf = null, Kt = null, Gg, Cg, Kg, b1 = {}, b2 = {}, status, frG, frC, t0 = 0, cur = -1, kindNow = 'c', sc = 0;
  const mat = () => Array.from({ length: M }, () => new Float64Array(N));
  function normCols(A) { for (let j = 0; j < N; j++) { let s = 0; for (let i = 0; i < M; i++) s += A[i][j] ** 2; s = Math.sqrt(s) || 1; for (let i = 0; i < M; i++) A[i][j] /= s; } }
  function normRows(A) { const tg = Math.sqrt(N / M); for (let i = 0; i < M; i++) { let s = 0; for (let j = 0; j < N; j++) s += A[i][j] ** 2; s = Math.sqrt(s) || 1; for (let j = 0; j < N; j++) A[i][j] *= tg / s; } }
  function scrambled(kind) {
    const A = mat(), u = Array.from({ length: M }, () => [U.gauss(r), U.gauss(r)]), w = Array.from({ length: N }, () => [U.gauss(r), U.gauss(r)]);
    for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) A[i][j] = u[i][0] * w[j][0] + .7 * u[i][1] * w[j][1] + .3 * U.gauss(r);
    (kind === 'c' ? normCols : normRows)(A); return A;
  }
  const gram = () => { const G = Array.from({ length: N }, () => new Float64Array(N)); for (let a = 0; a < N; a++) for (let b = a; b < N; b++) { let v = 0; for (let i = 0; i < M; i++) v += K[i][a] * K[i][b]; G[a][b] = G[b][a] = v; } return G; };
  const cov = () => { const C = Array.from({ length: M }, () => new Float64Array(M)); for (let a = 0; a < M; a++) for (let b = a; b < M; b++) { let v = 0; for (let j = 0; j < N; j++) v += K[a][j] * K[b][j]; C[a][b] = C[b][a] = v; } return C; };
  function phaseAt(u) { let a = 0; for (let i = 0; i < PH.length; i++) { if (u < a + PH[i][1]) return { i, kind: PH[i][0], p: (u - a) / PH[i][1] }; a += PH[i][1]; } return { i: PH.length - 1, kind: 'scr', p: 1 }; }
  function bar(g, y, col) {
    const o = { off: svg('rect', { x: BX, y, height: 30, rx: 5, style: `fill:var(${col})` }, g), dg: svg('rect', { y, height: 30, rx: 5, style: 'fill:var(--bg-3);stroke:var(--line);stroke-width:1' }, g) };
    return o;
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      K = scrambled('c');
      Kg = U.grid(g, 0, 78, M, N, 22, 3, { rx: 4 });
      Gg = U.grid(g, 372, 62, N, N, 17, 2, { rx: 3 });
      Cg = U.grid(g, 660, 64, M, M, 26, 2, { rx: 4 });
      frG = svg('rect', { x: 364, y: 54, width: 242, height: 242, rx: 10, cls: 'f-none', style: 'stroke:var(--c-con);stroke-width:3', opacity: 0 }, g);
      frC = svg('rect', { x: 652, y: 56, width: 238, height: 238, rx: 10, cls: 'f-none', style: 'stroke:var(--c-im);stroke-width:3', opacity: 0 }, g);
      label(fig, 148, 44, 'K\\in\\R^{M\\times N}', { tex: true, cls: 'big' });
      label(fig, 148, 300, 'columns: samples', { cls: 'mono' }); label(fig, 148, 322, 'rows: dimensions', { cls: 'mono' });
      label(fig, 485, 28, '\\ccon{K^{\\top}K}', { tex: true, cls: 'big' }); label(fig, 771, 28, '\\cim{KK^{\\top}}', { tex: true, cls: 'big' });
      label(fig, 485, 320, 'sample-contrastive', { cls: 'mono', style: { color: 'var(--c-con)' } }); label(fig, 771, 320, 'dimension-contrastive', { cls: 'mono', style: { color: 'var(--c-im)' } });
      label(fig, 485, 342, 'SimCLR · DCL', { cls: 'mono' }); label(fig, 771, 342, 'VICReg · Barlow Twins', { cls: 'mono' });
      const bg = svg('g', {}, g);
      b1 = bar(bg, 392, '--c-con'); b2 = bar(bg, 440, '--c-im');
      label(fig, BX - 14, 407, '\\ccon{\\Lc_{c}}+\\sum_i\\|K_{\\cdot,i}\\|_2^4', { tex: true, cls: 'r' });
      label(fig, BX - 14, 455, '\\cim{\\Lc_{nc}}+\\sum_j\\|K_{j,\\cdot}\\|_2^4', { tex: true, cls: 'r' });
      b1.end = svg('line', { y1: 382, y2: 480, cls: 'edge thin dash' }, bg);
      status = label(fig, BX, 508, '', { tex: true, cls: 'l', style: { fontSize: '20px' } });
      label(fig, 640, 556, '\\|\\ccon{K^{\\top}K}\\|_F^2=\\|\\cim{KK^{\\top}}\\|_F^2\\quad\\text{for every }K', { tex: true, style: { fontSize: '24px' } });
    },
    enter() { t0 = performance.now(); cur = -1; K = scrambled('c'); },
    frame(t, dt) {
      const u = (Math.max(0, t - t0)) % PER, ph = phaseAt(u);
      if (ph.i !== cur) {
        cur = ph.i;
        if (ph.kind === 'scr') { Kf = K.map(row => Float64Array.from(row)); Kt = scrambled(PH[(ph.i + 1) % PH.length][0]); }
        if (ph.kind === 'c' || ph.kind === 'nc') kindNow = ph.kind;
        const nk = ph.kind === 'scr' ? PH[(ph.i + 1) % PH.length][0] : kindNow;
        U.tex(status, nk === 'c' ? '\\text{descending }\\ccon{\\Lc_c}\\text{, columns normalized}' : '\\text{descending }\\cim{\\Lc_{nc}}\\text{, rows normalized}');
        frG.setAttribute('opacity', nk === 'c' ? 1 : 0); frC.setAttribute('opacity', nk === 'nc' ? 1 : 0);
      }
      if (ph.kind === 'scr') { const e = U.ease(ph.p); for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) K[i][j] = U.lerp(Kf[i][j], Kt[i][j], e); }
      else if (ph.kind === 'c' || ph.kind === 'nc') {
        const lr = .016 * Math.min(dt, 34) / 16.7, Gm = ph.kind === 'c' ? gram() : null, Cm = ph.kind === 'nc' ? cov() : null, d = mat();
        if (Gm) { for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) { let v = 0; for (let q = 0; q < N; q++) if (q !== j) v += K[i][q] * Gm[q][j]; d[i][j] = 4 * v; } }
        else { for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) { let v = 0; for (let q = 0; q < M; q++) if (q !== i) v += Cm[i][q] * K[q][j]; d[i][j] = 4 * v; } }
        for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) K[i][j] -= lr * U.clamp(d[i][j], -3, 3);
        (ph.kind === 'c' ? normCols : normRows)(K);
      }
      // a little life
      const T = t / 1000;
      const G = gram(), C = cov();
      let offG = 0, diaG = 0, offC = 0, diaC = 0;
      for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) { const v = G[a][b] ** 2; if (a === b) diaG += v; else offG += v; }
      for (let a = 0; a < M; a++) for (let b = 0; b < M; b++) { const v = C[a][b] ** 2; if (a === b) diaC += v; else offC += v; }
      const gd = Math.max(...G.map((row, a) => row[a])), cd = Math.max(...C.map((row, a) => row[a]));
      for (let i = 0; i < M; i++) for (let j = 0; j < N; j++) Kg.set(i, j, K[i][j] * 1.1 + .02 * Math.sin(T * 2 + i + j * 1.7));
      for (let a = 0; a < N; a++) for (let b = 0; b < N; b++) Gg.set(a, b, G[a][b] / gd);
      for (let a = 0; a < M; a++) for (let b = 0; b < M; b++) Cg.set(a, b, C[a][b] / cd);
      const st = BL / Math.max(1e-6, offG + diaG); sc = sc ? sc + (st - sc) * .03 : st; const w1 = offG * sc, w2 = diaG * sc, w3 = offC * sc, w4 = diaC * sc;
      at(b1.off, { width: Math.max(1, w1) }); at(b1.dg, { x: BX + w1, width: Math.max(1, w2) });
      at(b2.off, { width: Math.max(1, w3) }); at(b2.dg, { x: BX + w3, width: Math.max(1, w4) });
      const xe = BX + Math.max(w1 + w2, w3 + w4) + 6; at(b1.end, { x1: xe, x2: xe });
    },
  };
})());
})();
