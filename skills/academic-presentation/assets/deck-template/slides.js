/* ==========================================================================
   slides.js — per-slide animations for the starter deck.
   Each hook: init(slide) once, enter(slide, step), step(slide, step, prevStep), frame(t, dt, slide).
   Coordinates inside a .fig are in figure pixels (the stage is a fixed 1600×900).
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, trap, flow } = U;
const PAL = ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl', '--c-pre'];
const at = (el, o) => { for (const k in o) el.setAttribute(k, typeof o[k] === 'number' ? o[k].toFixed(1) : o[k]); };

/* two views of one image: filled dot = view 1, ring = view 2, thin line between them */
function pairEls(g, color, r = 8) {
  return {
    ln: svg('line', { cls: 'edge thin', style: `stroke:var(${color});opacity:.55` }, g),
    a: svg('circle', { r, style: `fill:var(${color})` }, g),
    b: svg('circle', { r: r - 1, style: `fill:var(--card);stroke:var(${color});stroke-width:3` }, g),
    put(x1, y1, x2, y2) { at(this.a, { cx: x1, cy: y1 }); at(this.b, { cx: x2, cy: y2 }); at(this.ln, { x1, y1, x2, y2 }); },
  };
}

/* ------------------------------------------------ mechanism diagram ---- */
Deck.register('arch', (() => {
  const flows = [];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const G = k => svg('g', { 'data-step': k }, g);
      const g1 = G(1), g2 = G(2), g3 = G(3);
      svg('circle', { cx: 90, cy: 260, r: 44, cls: 'node' }, g);
      label(fig, 90, 260, 'x', { tex: true, cls: 'big' });
      [130, 390].forEach((y, j) => {
        const sup = `^{(${j + 1})}`;
        flows.push(flow(path(g1, `M134,260 C200,260 200,${y} 262,${y}`, 'edge', { arrow: true }), { n: 2 }));
        svg('circle', { cx: 300, cy: y, r: 36, cls: j ? 'node v2' : 'node v1' }, g1);
        label(fig, 300, y, `x${sup}`, { tex: true, step: 1 });
        label(fig, 196, j ? 440 : 80, `t${sup}\\sim\\T`, { tex: true, step: 1 });
        flows.push(flow(path(g2, `M338,${y} L408,${y}`, 'edge', { arrow: true }), { n: 1 }));
        trap(g2, 480, y, 140, 112, 64);
        label(fig, 480, y, 'f_\\theta', { tex: true, cls: 'big', step: 2 });
        flows.push(flow(path(g2, `M552,${y} L620,${y}`, 'edge', { arrow: true }), { n: 1 }));
        svg('circle', { cx: 656, cy: y, r: 32, cls: 'node acc' }, g2);
        label(fig, 656, y, `y${sup}`, { tex: true, step: 2 });
        flows.push(flow(path(g3, j ? `M690,${y} C780,${y} 780,280 836,276` : `M690,${y} C780,${y} 780,240 836,244`, 'edge', { arrow: true }), { n: 2 }));
      });
      path(g2, 'M480,190 L480,330', 'edge dash line');
      label(fig, 480, 260, 'shared weights', { cls: 'mono pill', step: 2 });
      svg('rect', { x: 840, y: 225, width: 150, height: 70, rx: 14, cls: 'lossbox' }, g3);
      label(fig, 915, 260, '\\Lc', { tex: true, cls: 'big', step: 3 });
      label(fig, 704, 510, '\\Lc=\\big\\|\\cvone{y^{(1)}}-\\cvtwo{y^{(2)}}\\big\\|_2^2+\\text{(term against collapse)}', { tex: true, display: true, step: 4, cls: 'eqlbl' });
    },
    frame(t) { flows.forEach(f => f.tick(t)); },
  };
})());

/* ------------------------------------------------ embedding space ------ */
Deck.register('pairs', (() => {
  const r = U.rng(12), P = 3200;
  let pairs = [];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      svg('rect', { x: 0, y: 0, width: 900, height: 560, rx: 24, cls: 'panel' }, g);
      label(fig, 26, 30, 'embedding space', { cls: 'mono l' });
      for (let i = 0; i < 8; i++) {
        const c = [120 + (i % 4) * 210 + r() * 40, 150 + Math.floor(i / 4) * 260 + r() * 40];
        pairs.push({ e: pairEls(g, PAL[i % PAL.length]), c, ph: r() * P, n: -1, o: [0, 0] });
      }
      label(fig, 1160, 260, 'f_\\theta\\big(t^{(1)}(x)\\big)\\approx f_\\theta\\big(t^{(2)}(x)\\big)', { tex: true, cls: 'big', step: 1 });
    },
    frame(t) {
      pairs.forEach((p, i) => {
        const k = Math.floor((t + p.ph) / P), ph = (t + p.ph) % P;
        if (k !== p.n) { p.n = k; const a = r() * 6.28, m = 50 + r() * 50; p.o = [Math.cos(a) * m, Math.sin(a) * m]; }
        const kk = ph < 300 ? U.ease(ph / 300) : Math.exp(-(ph - 300) / 650), w = 3 * Math.sin(t / 900 + i);
        p.e.put(p.c[0] + p.o[0] * kk + w, p.c[1] + p.o[1] * kk, p.c[0] - p.o[0] * kk, p.c[1] - p.o[1] * kk + w);
      });
    },
  };
})());

/* ------------------------------------------------ live matrix ---------- */
Deck.register('matrix', (() => {
  const d = 6, n = 160, r = U.rng(21), A = U.tw(0), B = U.tw(0);
  const mat = (a, b, f) => Array.from({ length: a }, () => Array.from({ length: b }, f));
  let S, E1, E2, M, grid;
  const std = Z => { const out = mat(n, d, () => 0); for (let k = 0; k < d; k++) { let m = 0, v = 0; for (let i = 0; i < n; i++) m += Z[i][k]; m /= n; for (let i = 0; i < n; i++) v += (Z[i][k] - m) ** 2; v = Math.sqrt(v / (n - 1)) || 1; for (let i = 0; i < n; i++) out[i][k] = (Z[i][k] - m) / v; } return out; };
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      S = mat(n, d, () => U.gauss(r)); E1 = mat(n, d, () => U.gauss(r)); E2 = mat(n, d, () => U.gauss(r));
      M = mat(d, d, () => .6 * U.gauss(r)); for (let k = 0; k < d; k++) M[k][k] += 1;
      grid = U.grid(g, 520, 40, d, d, 56, 4, { rx: 8 });
      label(fig, 700, 14, 'C_{kk\'}=\\operatorname{corr}\\big(z^{(1)}_k,\\,z^{(2)}_{k\'}\\big)', { tex: true });
      label(fig, 940, 120, 'diagonal → 1', { cls: 'l serif-l c-pos', step: 1 });
      label(fig, 940, 250, 'off-diagonal → 0', { cls: 'l serif-l c-acc', step: 2 });
    },
    step(s, k) { A.to(k >= 1 ? 1 : 0, 2400); B.to(k >= 2 ? 1 : 0, 2400); },
    frame() {
      const rho = .985, q = Math.sqrt(1 - rho * rho);
      for (let i = 0; i < n; i++) for (let k = 0; k < d; k++) { S[i][k] = rho * S[i][k] + q * U.gt(); E1[i][k] = rho * E1[i][k] + q * U.gt(); E2[i][k] = rho * E2[i][k] + q * U.gt(); }
      const sig = U.lerp(1.4, .1, A.v), b = B.v;
      const Am = M.map((row, k) => row.map((v, l) => (1 - b) * v + b * (k === l ? 1 : 0)));
      const Z1 = mat(n, d, () => 0), Z2 = mat(n, d, () => 0);
      for (let i = 0; i < n; i++) for (let k = 0; k < d; k++) { let v = 0; for (let l = 0; l < d; l++) v += S[i][l] * Am[k][l]; Z1[i][k] = v + sig * E1[i][k]; Z2[i][k] = v + sig * E2[i][k]; }
      const z1 = std(Z1), z2 = std(Z2);
      for (let k = 0; k < d; k++) for (let l = 0; l < d; l++) { let c = 0; for (let i = 0; i < n; i++) c += z1[i][k] * z2[i][l]; grid.set(k, l, c / (n - 1)); }
    },
  };
})());

/* ------------------------------------------------ items with visuals --- */
Deck.register('items', (() => {
  const V = {};
  return {
    init(s) {
      const viz = [...s.querySelectorAll('.item')].map(it => U.html('div', { cls: 'item-viz' }, it));
      { const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[0]);       // a layer stack that grows
        V.enc = { grow: U.tw(0), bars: Array.from({ length: 11 }, (_, i) => svg('rect', { x: 14 + i * 22, width: 14, rx: 4, class: 'enc' }, sv)) }; }
      { const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[1]);       // column (BN) vs row (LN) normalization
        const gx = 118, gy = 8, c = 14, S = c + 3; V.norm = { gx, gy, S, t0: 0, cells: [] };
        for (let i = 0; i < 5; i++) for (let j = 0; j < 8; j++) V.norm.cells.push(svg('rect', { x: gx + j * S, y: gy + i * S, width: c, height: c, rx: 3, class: 'f-bg3' }, sv));
        V.norm.lbl = svg('text', { x: 92, y: 54, 'text-anchor': 'end', style: 'font:600 22px var(--mono)' }, sv); }
      { const sv = svg('svg', { viewBox: '0 0 260 96' }, viz[2]);       // predictions lighting up in four directions
        const cx = 160, cy = 48, c = 24, st = 30;
        for (let i = -1; i <= 1; i++) for (let j = -1; j <= 1; j++) svg('rect', { x: cx + j * st - c / 2, y: cy + i * st - c / 2, width: c, height: c, rx: 5, class: i || j ? 'node v1' : 'node acc' }, sv);
        V.dir = [[0, 1], [1, 0], [0, -1], [-1, 0]].map(([dx, dy]) => { const G = svg('g', {}, sv);
          svg('path', { d: `M${cx + dx * 9},${cy + dy * 9} L${cx + dx * (st - 14)},${cy + dy * (st - 14)}`, class: 'edge acc', 'stroke-width': 2.5, 'marker-end': 'url(#ah-acc)' }, G); return G; }); }
    },
    step(s, n, prev) {
      if (n >= 1 && prev < 1) V.enc.grow.set(0).to(1, 1800);       // start each item's animation when it comes in
      if (n < 1) V.enc.grow.set(0);
      if (n >= 2 && prev < 2) V.norm.t0 = performance.now();
    },
    frame(t) {
      const T = t / 1000, g = V.enc.grow.v, nb = U.lerp(4, 11, g), h = U.lerp(26, 70, g);
      V.enc.bars.forEach((b, i) => { const hh = h * (.8 + .2 * Math.sin(i * 1.7 + 1)), p = Math.max(0, Math.cos(T * 3.2 - i * .55));
        at(b, { height: hh, y: 88 - hh }); b.setAttribute('opacity', (U.clamp(nb - i) * (.45 + .55 * p * p)).toFixed(2)); });
      const q = V.norm, u = ((t - q.t0) / 1000 % 6.4) / 6.4, bn = u < .5, k = bn ? u / .5 : (u - .5) / .5;
      const hit = bn ? Math.min(7, Math.floor(k * 8)) : Math.min(4, Math.floor(k * 5));
      q.cells.forEach((c, idx) => { const on = bn ? idx % 8 === hit : Math.floor(idx / 8) === hit; c.style.fill = on ? `color-mix(in oklab, var(${bn ? '--rep' : '--pos'}) 45%, var(--card))` : 'var(--bg-3)'; });
      q.lbl.textContent = bn ? 'BN' : 'LN'; q.lbl.style.fill = bn ? 'var(--rep)' : 'var(--pos)';
      V.dir.forEach((G, i) => G.setAttribute('opacity', (.2 + .8 * Math.max(0, Math.sin(T * 2.4 - i * 1.5708))).toFixed(2)));
    },
  };
})());
})();
