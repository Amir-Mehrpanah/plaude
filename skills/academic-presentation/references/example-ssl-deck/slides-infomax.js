/* ==========================================================================
   slides-infomax.js — §3 information maximization
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, trap, flow } = U;
const PAL = ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl', '--c-pre'];
const fmt = v => (Math.abs(v) < .005 ? 0 : v).toFixed(2);
const at = (el, o) => { for (const k in o) el.setAttribute(k, typeof o[k] === 'number' ? o[k].toFixed(1) : o[k]); };

/* small helper: a pair of view-points (filled = view 1, ring = view 2) + link */
function pairEls(g, color, r = 8) {
  return {
    ln: svg('line', { cls: 'edge thin', style: `stroke:var(${color});opacity:.55` }, g),
    a: svg('circle', { r, style: `fill:var(${color})` }, g),
    b: svg('circle', { r: r - 1, style: `fill:var(--card);stroke:var(${color});stroke-width:3` }, g),
    put(x1, y1, x2, y2, op = 1) {
      at(this.a, { cx: x1, cy: y1 }); at(this.b, { cx: x2, cy: y2 }); at(this.ln, { x1, y1, x2, y2 });
      if (op !== this._op) { this._op = op; [this.a, this.b, this.ln].forEach(e => e.setAttribute('opacity', op.toFixed(2))); }
    },
  };
}

/* ----------------------------------------------------------- invariance -- */
Deck.register('invariance', (() => {
  const P = 3400, r = U.rng(12);
  let pairs = [], views = [], wires = [], last = null;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      U.thumb(fig, 100, 280, 170); label(fig, 100, 392, 'x', { tex: true });
      [140, 420].forEach((y, j) => {
        path(g, `M186,280 C240,280 240,${y} 292,${y}`, 'edge', { arrow: true });
        label(fig, 214, j ? 400 : 160, `t^{(${j + 1})}`, { tex: true, cls: j ? 'c-pos' : 'c-v1' });
        views.push(U.thumb(fig, 360, y, 130));
        path(g, `M428,${y} L482,${y}`, 'edge', { arrow: true });
      });
      trap(g, 560, 280, 150, 360, 170);
      label(fig, 560, 280, 'f_\\theta', { tex: true, cls: 'huge' });
      svg('rect', { x: 760, y: 10, width: 620, height: 520, rx: 24, cls: 'panel' }, g);
      label(fig, 786, 38, 'embedding space', { cls: 'mono l' });
      wires = ['--v1', '--v2'].map((c, j) => svg('path', { cls: 'edge thin dash', style: `stroke:var(${c})` }, g));
      const pg = svg('g', {}, g), og = svg('g', { 'data-step': 1 }, g);
      const centers = [[990, 230], [870, 120], [1230, 110], [1290, 300], [1130, 430], [880, 420], [1060, 330]];
      centers.forEach((c, i) => {
        const e = pairEls(i ? og : pg, i ? PAL[(i + 1) % PAL.length] : '--v1', i ? 7 : 10);
        if (!i) { e.b.style.stroke = 'var(--v2)'; e.b.style.fill = 'var(--v2)'; e.ln.style.stroke = 'var(--ink-3)'; }
        pairs.push({ e, c, ph: i ? r() * P : 0, per: i ? P * (.8 + r() * .5) : P, o: [0, 0], n: -1 });
      });
      label(fig, 330, 528, 'f_\\theta\\big(\\cvone{t^{(1)}}(x)\\big)\\;\\approx\\;f_\\theta\\big(\\cpos{t^{(2)}}(x)\\big)', { tex: true, cls: 'big' });
      label(fig, 760, 546, 'Nothing here prevents mapping every image to the same point.', { cls: 'qline', step: 2, style: { translate: '0 0', whiteSpace: 'normal', textWrap: 'balance', width: '620px', fontSize: '30px' } });
    },
    enter() { last = null; },
    frame(t) {
      if (last == null) last = t;
      const T = t - last;
      pairs.forEach((p, i) => {
        const k = Math.floor((T + p.ph) / p.per), ph = (T + p.ph) % p.per;
        if (k !== p.n) {
          p.n = k; const a = r() * 6.28, m = 55 + r() * 60; p.o = [Math.cos(a) * m, Math.sin(a) * m];
          if (!i) views.forEach(v => v.view(U.view(r, 1)));
        }
        const kk = ph < 300 ? U.ease(ph / 300) : Math.exp(-(ph - 300) / 650);
        const wob = 3 * Math.sin(t / 900 + i);
        const x1 = p.c[0] + p.o[0] * kk + wob, y1 = p.c[1] + p.o[1] * kk, x2 = p.c[0] - p.o[0] * kk, y2 = p.c[1] - p.o[1] * kk + wob;
        p.e.put(x1, y1, x2, y2);
        if (!i) { const [ya, yb] = y1 <= y2 ? [240, 320] : [320, 240]; wires[0].setAttribute('d', `M635,${ya} C700,${ya} 700,${y1.toFixed(1)} ${(x1 - 12).toFixed(1)},${y1.toFixed(1)}`); wires[1].setAttribute('d', `M635,${yb} C700,${yb} 700,${y2.toFixed(1)} ${(x2 - 12).toFixed(1)},${y2.toFixed(1)}`); }
      });
    },
  };
})());

/* ------------------------------------------------------------- collapse -- */
Deck.register('collapse', (() => {
  const CX = 380, CY = 280, S = 118, r = U.rng(44);
  let pts = [], W = [U.tw(1), U.tw(0), U.tw(0)], cov, ui = {};
  const dir = [Math.cos(-.5), Math.sin(-.5)];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      svg('rect', { x: 0, y: 0, width: 760, height: 560, rx: 24, cls: 'panel' }, g);
      svg('line', { x1: CX, y1: 30, x2: CX, y2: 530, cls: 'edge line thin' }, g);
      svg('line', { x1: 30, y1: CY, x2: 730, y2: CY, cls: 'edge line thin' }, g);
      const pg = svg('g', {}, g);
      for (let i = 0; i < 12; i++) {
        const cx = U.gauss(r) * .95, cy = U.gauss(r) * .95, e = pairEls(pg, PAL[i % PAL.length], 8);
        const h1 = [cx + U.gauss(r) * .1, cy + U.gauss(r) * .1], h2 = [cx + U.gauss(r) * .1, cy + U.gauss(r) * .1];
        const pr = h => { const d = h[0] * dir[0] + h[1] * dir[1]; return [d * dir[0] * 1.5 - .01 * dir[1] * U.gauss(r), d * dir[1] * 1.5 + .01 * dir[0] * U.gauss(r)]; };
        pts.push({ e, h: [h1, h2], c: [[U.gauss(r) * .012, U.gauss(r) * .012], [U.gauss(r) * .012, U.gauss(r) * .012]], d: [pr(h1), pr(h2)], ph: r() * 6.28 });
      }
      const st = [['Healthy', 'invariant and informative'], ['Complete collapse', 'f(x) = c: perfectly invariant, zero information'],
                  ['Dimensional collapse', 'variation lies in fewer dimensions'], ['Information maximization', '']];
      st.forEach(([a, b], k) => {
        label(fig, 830, 40, a, { cls: 'l state-t', step: k, until: k });
        if (b) label(fig, 830, 90, b, { cls: 'l small', step: k, until: k });
      });
      label(fig, 24, 30, 'embeddings of a batch', { cls: 'mono l' });
      label(fig, 830, 150, 'covariance of z', { cls: 'mono l' });
      cov = U.grid(g, 830, 170, 2, 2, 92, 6, { rx: 10 });
      ui.cv = [[0, 0], [0, 1], [1, 0], [1, 1]].map(([i, j]) => svg('text', { x: 830 + j * 98 + 46, y: 170 + i * 98 + 52, 'text-anchor': 'middle', style: 'font:500 20px var(--mono);fill:var(--ink)' }, g));
      const meter = (y, name) => {
        label(fig, 1080, y, name, { cls: 'mono l' });
        const m = U.html('div', { cls: 'meter abs' }, fig); Object.assign(m.style, { left: '1080px', top: (y + 20) + 'px', width: '320px' });
        return U.html('i', {}, m);
      };
      ui.inv = meter(186, 'invariance loss'); ui.inv.parentNode.style.setProperty('--c', 'var(--pos)');
      ui.spr = meter(276, 'spread (log det Cov)'); ui.spr.parentNode.style.setProperty('--c', 'var(--acc)');
      ui.invN = label(fig, 1400, 186, '', { cls: 'mono r' }); ui.sprN = label(fig, 1400, 276, '', { cls: 'mono r' });
      const rem = U.html('div', { cls: 'abs', 'data-step': 3 }, fig);
      Object.assign(rem.style, { left: '830px', top: '400px', width: '570px' });
      rem.innerHTML = '<p class="takeaway" style="margin:0">Keep each feature\'s variance up and decorrelate the features.</p>';
      const eq = U.html('div', { cls: 'eq left', style: { marginTop: '18px' } }, rem); U.tex(eq, '\\cacc{\\operatorname{Cov}}(z)\\;\\longrightarrow\\;I', true);
    },
    step(s, n) {
      const tgt = n === 1 ? [0, 1, 0] : n === 2 ? [0, 0, 1] : [1, 0, 0];
      W.forEach((w, i) => w.to(tgt[i], 1600));
    },
    frame(t) {
      const T = t / 1000, w = W.map(x => x.v), P = [];
      let inv = 0;
      pts.forEach((p, i) => {
        const q = [0, 1].map(j => [0, 1].map(k => w[0] * p.h[j][k] + w[1] * p.c[j][k] + w[2] * p.d[j][k] + .025 * Math.sin(T * 1.1 + p.ph + j * 2 + k)));
        P.push(q[0], q[1]); inv += (q[0][0] - q[1][0]) ** 2 + (q[0][1] - q[1][1]) ** 2;
        p.e.put(CX + q[0][0] * S, CY + q[0][1] * S, CX + q[1][0] * S, CY + q[1][1] * S);
      });
      const [a, b, c] = U.cov2(P), M = [[a, b], [b, c]];
      [[0, 0], [0, 1], [1, 0], [1, 1]].forEach(([i, j], k) => { cov.set(i, j, M[i][j] / 1.1); ui.cv[k].textContent = fmt(M[i][j]); });
      inv /= pts.length;
      const ld = Math.log(Math.max(1e-9, a * c - b * b));
      ui.inv.style.transform = `scaleX(${U.clamp(inv / .09).toFixed(3)})`; ui.invN.textContent = inv.toFixed(3);
      ui.spr.style.transform = `scaleX(${U.clamp((ld + 9) / 9).toFixed(3)})`; ui.sprN.textContent = ld < -15 ? '−∞' : ld.toFixed(1);
    },
  };
})());

/* ------------------------------------------------------- transformations -- */
Deck.register('transforms', (() => {
  let E = {}, base = null, ctx, img, last = 0, flip = 0, lastFlip = 0, G;
  return {
    init(s) {
      E.blur = s.querySelector('#tt-blur'); E.jit = s.querySelector('#tt-jit'); E.crop = s.querySelector('#tt-crop'); E.flip = s.querySelector('#tt-flip');
      const cv = s.querySelector('#tt-noise'); ctx = cv.getContext('2d');
      G = new Float32Array(1 << 16); for (let i = 0; i < G.length; i++) G[i] = U.gauss();
      img = new Image(); img.onload = () => { ctx.drawImage(img, 0, 0, 232, 232); base = ctx.getImageData(0, 0, 232, 232); }; img.src = IMG.puffin;
    },
    frame(t) {
      const T = t / 1000;
      E.blur.style.filter = `blur(${(3.5 + 2.5 * Math.sin(T * .9)).toFixed(2)}px)`;
      E.jit.style.filter = `hue-rotate(${(80 * Math.sin(T * .55)).toFixed(1)}deg) saturate(${(1.1 + .7 * Math.sin(T * .8)).toFixed(2)}) brightness(${(1 + .14 * Math.sin(T * 1.2)).toFixed(2)})`;
      E.crop.style.transform = `scale(${(1.85 + .3 * Math.sin(T * .27)).toFixed(3)}) translate(${(10 * Math.sin(T * .31)).toFixed(2)}%, ${(9 * Math.sin(T * .23 + 1)).toFixed(2)}%)`;
      if (t - lastFlip > 2400) { lastFlip = t; flip = 1 - flip; E.flip.style.transform = `rotateY(${flip * 180}deg)`; }
      if (base && t - last > 90) {
        last = t; const out = ctx.createImageData(232, 232), d = out.data, b = base.data, sg = 42 + 26 * Math.sin(T * .8);
        let k = (Math.random() * G.length) | 0;
        for (let i = 0; i < d.length; i += 4) {
          d[i] = b[i] + sg * G[k++ & 65535]; d[i + 1] = b[i + 1] + sg * G[k++ & 65535]; d[i + 2] = b[i + 2] + sg * G[k++ & 65535]; d[i + 3] = 255;
          k += (i & 31);
        }
        ctx.putImageData(out, 0, 0);
      }
    },
  };
})());

/* --------------------------------------------------------- Barlow Twins -- */
Deck.register('barlow', (() => {
  const d = 8, n = 256, SH = 14, r = U.rng(21);
  const A = U.tw(0), B = U.tw(0);
  let S, E1, E2, M, Z1g, Z2g, Cg, ui = {}, flows = [], base = null;
  const mat = (a, b, f) => Array.from({ length: a }, () => Array.from({ length: b }, f));
  const std = Z => { // standardize columns (features) over batch
    const out = mat(n, d, () => 0);
    for (let k = 0; k < d; k++) {
      let m = 0; for (let i = 0; i < n; i++) m += Z[i][k]; m /= n;
      let v = 0; for (let i = 0; i < n; i++) v += (Z[i][k] - m) ** 2; v = Math.sqrt(v / (n - 1)) || 1;
      for (let i = 0; i < n; i++) out[i][k] = (Z[i][k] - m) / v;
    }
    return out;
  };
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      S = mat(n, d, () => U.gauss(r)); E1 = mat(n, d, () => U.gauss(r)); E2 = mat(n, d, () => U.gauss(r));
      M = mat(d, d, () => .62 * U.gauss(r)); for (let k = 0; k < d; k++) M[k][k] += 1;
      // batch glyph + branches
      [0, 1, 2].forEach(i => U.thumb(fig, 48 + i * 12, 208 + i * 12, 74, { square: true }));
      label(fig, 60, 300, 'X', { tex: true });
      const p1 = path(g, 'M112,206 C160,206 170,100 222,100', 'edge', { arrow: true }), p2 = path(g, 'M112,252 C160,252 170,360 222,360', 'edge', { arrow: true });
      flows.push(flow(p1, { n: 2 }), flow(p2, { n: 2 }));
      label(fig, 150, 128, 't^{(1)}', { tex: true, cls: 'c-v1' }); label(fig, 150, 336, 't^{(2)}', { tex: true, cls: 'c-pos' });
      label(fig, 168, 231, '\\text{shared } f_\\theta, g_\\phi', { tex: true, cls: 'l small' });
      Z1g = U.grid(g, 230, 30, d, SH, 16, 2, { rx: 3 }); Z2g = U.grid(g, 230, 290, d, SH, 16, 2, { rx: 3 });
      label(fig, 355, 12, 'Z^{(1)}', { tex: true, cls: 'c-v1' }); label(fig, 355, 272, 'Z^{(2)}', { tex: true, cls: 'c-pos' });
      label(fig, 355, 452, 'rows: features · cols: batch', { cls: 'mono' });
      // into C
      const cg = svg('g', { 'data-step': 1 }, g);
      flows.push(flow(path(cg, 'M488,101 C560,101 570,200 626,214', 'edge', { arrow: true }), { n: 2 }), flow(path(cg, 'M488,361 C560,361 570,262 626,248', 'edge', { arrow: true }), { n: 2 }));
      Cg = U.grid(cg, 640, 44, d, d, 44, 3, { rx: 6 });
      label(fig, 826, 16, '\\cacc{C_{kk\'}}=\\operatorname{corr}\\big(\\cvone{z^{(1)}_k},\\,\\cpos{z^{(2)}_{k\'}}\\big)', { tex: true, step: 1 });
      const dg = svg('g', { 'data-step': 2 }, g);
      for (let k = 0; k < d; k++) svg('rect', { x: 640 + k * 47 - 2, y: 44 + k * 47 - 2, width: 48, height: 48, rx: 8, cls: 'f-none s-pos', 'stroke-width': 3 }, dg);
      // annotations
      const ann = (y, step, cls, title, sub, diag) => {
        const a = svg('g', { 'data-step': step }, g);
        for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) {
          const on = diag ? i === j : i !== j;
          svg('rect', { x: 1062 + j * 15, y: y - 22 + i * 15, width: 13, height: 13, rx: 2, style: on ? `fill:var(${cls})` : 'fill:var(--bg-3)' }, a);
        }
        label(fig, 1124, y - 4, title, { cls: 'l ann-t', step, style: { color: `var(${cls})` } });
        label(fig, 1124, y + 30, sub, { cls: 'l small', step, style: { whiteSpace: 'normal', width: '280px' } });
      };
      ann(78, 2, '--pos', 'diagonal → 1', 'invariance: feature k agrees across views', true);
      ann(212, 3, '--acc', 'off-diagonal → 0', 'redundancy reduction: features are decorrelated', false);
      const meter = (y, name, c) => {
        label(fig, 1062, y, name, { cls: 'l', tex: true, step: 1, style: { fontSize: '19px' } });
        const m = U.html('div', { cls: 'meter abs', 'data-step': 1 }, fig);
        Object.assign(m.style, { left: '1062px', top: (y + 22) + 'px', width: '330px', '--c': `var(${c})` });
        return U.html('i', {}, m);
      };
      ui.m1 = meter(330, '\\cpos{\\textstyle\\sum_k (1-C_{kk})^2}', '--pos'); ui.m2 = meter(400, '\\cacc{\\textstyle\\sum_k\\sum_{k\'\\neq k} C_{kk\'}^2}', '--acc');
      label(fig, 704, 510, '\\Lc_{\\mathrm{BT}}=\\cpos{\\sum_{k}\\big(1-C_{kk}\\big)^2}\\;+\\;\\lambda\\cacc{\\sum_{k}\\sum_{k\'\\neq k}C_{kk\'}^2}', { tex: true, display: true, step: 4, cls: 'eqlbl' });
    },
    step(s, n) { A.to(n >= 2 ? 1 : 0, 2600); B.to(n >= 3 ? 1 : 0, 2600); },
    frame(t) {
      flows.forEach(f => f.tick(t));
      const rho = .985, q = Math.sqrt(1 - rho * rho);
      for (let i = 0; i < n; i++) for (let k = 0; k < d; k++) {
        S[i][k] = rho * S[i][k] + q * U.gt(); E1[i][k] = rho * E1[i][k] + q * U.gt(); E2[i][k] = rho * E2[i][k] + q * U.gt();
      }
      const a = A.v, b = B.v, sig = U.lerp(1.45, .1, a);
      const Am = M.map((row, k) => row.map((v, l) => (1 - b) * v + b * (k === l ? 1 : 0)));
      const Z1 = mat(n, d, () => 0), Z2 = mat(n, d, () => 0);
      for (let i = 0; i < n; i++) for (let k = 0; k < d; k++) {
        let v = 0; for (let l = 0; l < d; l++) v += S[i][l] * Am[k][l];
        Z1[i][k] = v + sig * E1[i][k]; Z2[i][k] = v + sig * E2[i][k];
      }
      const z1 = std(Z1), z2 = std(Z2);
      let l1 = 0, l2 = 0;
      for (let k = 0; k < d; k++) for (let l = 0; l < d; l++) {
        let c = 0; for (let i = 0; i < n; i++) c += z1[i][k] * z2[i][l]; c /= n - 1;
        Cg.set(k, l, c); if (k === l) l1 += (1 - c) ** 2; else l2 += c * c;
      }
      for (let k = 0; k < d; k++) for (let j = 0; j < SH; j++) { Z1g.set(k, j, z1[j][k] / 2.2); Z2g.set(k, j, z2[j][k] / 2.2); }
      if (!base || (a < .01 && b < .01)) base = [Math.max(l1, 1e-3), Math.max(l2, 1e-3)];
      ui.m1.style.transform = `scaleX(${U.clamp(l1 / base[0]).toFixed(3)})`; ui.m2.style.transform = `scaleX(${U.clamp(l2 / base[1]).toFixed(3)})`;
    },
  };
})());

/* --------------------------------------------------------------- VICReg -- */
Deck.register('vicreg', (() => {
  const r = U.rng(8);
  let V = {}, I = {}, C = {};
  return {
    init(s) {
      const sv = [...s.querySelectorAll('.vc-svg')];
      { // variance
        const g = sv[0]; V.rows = [];
        [44, 100, 156].forEach((y, k) => {
          svg('rect', { x: 185 - 38, y: y - 20, width: 76, height: 40, rx: 8, style: 'fill:color-mix(in oklab, var(--hl) 16%, transparent)' }, g);
          svg('line', { x1: 30, y1: y, x2: 340, y2: y, cls: 'edge line thin' }, g);
          svg('text', { x: 14, y: y + 5, text: `z${k + 1}`, 'text-anchor': 'middle' }, g);
          const vals = Array.from({ length: 15 }, () => U.gauss(r)), mu = vals.reduce((a, b) => a + b) / 15;
          const sd = Math.sqrt(vals.reduce((a, b) => a + (b - mu) ** 2, 0) / 14);
          const dots = vals.map(v => ({ v: (v - mu) / sd, el: svg('circle', { cy: y, r: 5, style: 'fill:var(--hl);opacity:.85' }, g) }));
          svg('rect', { x: 356, y: y - 5, width: 46, height: 10, rx: 5, cls: 'f-bg3' }, g);
          const bar = svg('rect', { x: 356, y: y - 5, height: 10, rx: 5 }, g);
          svg('line', { x1: 356 + 46 / 1.5, y1: y - 11, x2: 356 + 46 / 1.5, y2: y + 11, cls: 'edge', 'stroke-width': 1.5 }, g);
          V.rows.push({ dots, bar, off: k * 1.3 });
        });
        svg('text', { x: 185, y: 196, text: 'band = ±b', 'text-anchor': 'middle' }, g);
        svg('text', { x: 379, y: 196, text: 'std', 'text-anchor': 'middle' }, g);
      }
      { // invariance
        const g = sv[1]; I.pairs = [];
        for (let i = 0; i < 6; i++) I.pairs.push({ e: pairEls(g, PAL[i], 8), c: [50 + (i % 3) * 150 + r() * 30, 50 + Math.floor(i / 3) * 95 + r() * 20], o: [0, 0], n: -1, ph: r() * 3000 });
      }
      { // covariance
        const g = sv[2];
        svg('line', { x1: 190, y1: 8, x2: 190, y2: 192, cls: 'edge line thin' }, g); svg('line', { x1: 60, y1: 100, x2: 320, y2: 100, cls: 'edge line thin' }, g);
        svg('text', { x: 326, y: 104, text: 'z_k' }, g); svg('text', { x: 196, y: 16, text: "z_k'" }, g);
        C.pts = Array.from({ length: 90 }, () => ({ a: U.gauss(r), b: U.gauss(r), el: svg('circle', { r: 3.6, style: 'fill:var(--acc);opacity:.75' }, g) }));
        C.txt = svg('text', { x: 0, y: 196, 'text-anchor': 'start', style: 'font:500 15px var(--mono);fill:var(--acc)' }, g);
      }
    },
    frame(t) {
      const T = t / 1000;
      V.rows.forEach(row => {
        const P = 4.4, u = ((T + row.off) % P) / P;
        const sg = u < .42 ? U.lerp(1.35, .22, U.ease(u / .42)) : u < .78 ? U.lerp(.22, 1.04, U.ease((u - .42) / .36)) : U.lerp(1.04, 1.35, U.ease((u - .78) / .22));
        row.dots.forEach(d => d.el.setAttribute('cx', (185 + U.clamp(d.v * sg * 38, -150, 150)).toFixed(1)));
        row.bar.setAttribute('width', Math.min(46, 46 * sg / 1.5).toFixed(1));
        row.bar.style.fill = sg < 1 ? 'var(--rep)' : 'var(--hl)';
      });
      I.pairs.forEach(p => {
        const P = 3000, k = Math.floor((t + p.ph) / P), ph = (t + p.ph) % P;
        if (k !== p.n) { p.n = k; const a = r() * 6.28, m = 30 + r() * 30; p.o = [Math.cos(a) * m, Math.sin(a) * m]; }
        const kk = ph < 250 ? U.ease(ph / 250) : Math.exp(-(ph - 250) / 600);
        p.e.put(p.c[0] + p.o[0] * kk, p.c[1] + p.o[1] * kk, p.c[0] - p.o[0] * kk, p.c[1] - p.o[1] * kk);
      });
      { const P = 5.5, u = (T % P) / P;
        const rho = u < .18 ? .85 : u < .55 ? U.lerp(.85, 0, U.ease((u - .18) / .37)) : u < .88 ? 0 : U.lerp(0, .85, U.ease((u - .88) / .12));
        const q = Math.sqrt(1 - rho * rho);
        C.pts.forEach(p => { p.el.setAttribute('cx', (190 + U.clamp(p.a * 29, -95, 95)).toFixed(1)); p.el.setAttribute('cy', (100 - U.clamp((rho * p.a + q * p.b) * 29, -88, 88)).toFixed(1)); });
        C.txt.textContent = `Cov(z_k, z_k′) = ${rho.toFixed(2)}`;
      }
    },
  };
})());

/* ----------------------------------------------------------------- WMSE -- */
Deck.register('wmse', (() => {
  /* One autonomous 17 s loop: raw projections → centre → whiten with the triangular (Cholesky) W_Z, one feature at a
     time → pull positives together, while the same pull without whitening collapses → back to the start. */
  const CX = 350, CY = 290, SC = 84, r = U.rng(77), N = 14, GL = [-3, -2, -1, 0, 1, 2, 3].map(v => v * .8), PER = 17;
  let PW, ZC, Q = null, Q2 = null, Qend = null, els = [], els2 = [], t0 = 0, cyc = -1, ui = {}, cov, L, W = {};
  const Am = [[1.55 * Math.cos(.5), -.45 * Math.sin(.5)], [1.55 * Math.sin(.5), .45 * Math.cos(.5)]], MU = [.8, -.45];
  const mm = (M, p) => [M[0][0] * p[0] + M[0][1] * p[1], M[1][0] * p[0] + M[1][1] * p[1]];
  const ST = () => { const { l11, l21, l22 } = L; return [[[1, 0], [0, 1]], [[1 / l11, 0], [0, 1]], [[1 / l11, 0], [-l21 / l11, 1]], [[1 / l11, 0], [-l21 / (l11 * l22), 1 / l22]]]; };
  const lerpM = (A, B, q) => A.map((row, i) => row.map((v, j) => v + (B[i][j] - v) * q));
  const ease = (u, a, b) => U.ease(U.clamp((u - a) / (b - a)));
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const raw = [];
      for (let i = 0; i < N; i++) { const c = [U.gauss(r), U.gauss(r)]; raw.push([c[0] + U.gauss(r) * .38, c[1] + U.gauss(r) * .38], [c[0] + U.gauss(r) * .38, c[1] + U.gauss(r) * .38]); }
      PW = U.whiten2(raw);
      ZC = PW.map(p => mm(Am, p));                                   // centred projections, Cov = Am Amᵀ
      const [a, b, c] = U.cov2(ZC); L = { l11: Math.sqrt(a) }; L.l21 = b / L.l11; L.l22 = Math.sqrt(c - L.l21 * L.l21);
      svg('rect', { x: 0, y: 0, width: 700, height: 560, rx: 24, cls: 'panel' }, g);
      const cp = svg('clipPath', { id: 'wm-clip' }, g); svg('rect', { x: 0, y: 0, width: 700, height: 560, rx: 24 }, cp);
      ui.grid = svg('g', { 'clip-path': 'url(#wm-clip)' }, g);
      ui.gv = GL.map(() => svg('line', { cls: 'wm-gl' }, ui.grid)); ui.gh = GL.map(() => svg('line', { cls: 'wm-gl' }, ui.grid));
      ui.ell = svg('ellipse', { cls: 'f-none s-ink3', 'stroke-width': 1.5, 'stroke-dasharray': '5 6' }, g);
      ui.mu = svg('g', {}, g);
      svg('circle', { r: 9, cls: 'f-none s-rep', 'stroke-width': 2.5 }, ui.mu); svg('path', { d: 'M-15,0 H15 M0,-15 V15', cls: 'edge rep', 'stroke-width': 2 }, ui.mu);
      const pg = svg('g', {}, g);
      for (let i = 0; i < N; i++) els.push(pairEls(pg, PAL[i % PAL.length], 7.5));
      ui.cap = label(fig, 24, 30, '', { cls: 'mono l' });
      // W_Z, lower triangular, and the live covariance
      label(fig, 760, 22, 'W_Z', { tex: true, cls: 'l', style: { fontSize: '22px' } });
      const st3 = ST()[3];
      W.cells = [[0, 0], [0, 1], [1, 0], [1, 1]].map(([i, j]) => {
        const x = 760 + j * 92, y = 44 + i * 92;
        const rc = svg('rect', { x, y, width: 84, height: 84, rx: 12, cls: i === 0 && j === 1 ? 'wm-zero' : 'wm-cell' }, g);
        svg('text', { x: x + 42, y: y + 49, 'text-anchor': 'middle', text: fmt(st3[i][j]), style: `font:500 20px var(--mono);fill:var(${i === 0 && j === 1 ? '--ink-3' : '--ink'})` }, g);
        return { rc, i, j };
      });
      label(fig, 976, 22, 'covariance', { cls: 'mono l' });
      cov = U.grid(g, 976, 44, 2, 2, 84, 8, { rx: 12 });
      ui.cv = [[0, 0], [0, 1], [1, 0], [1, 1]].map(([i, j]) => svg('text', { x: 976 + j * 92 + 42, y: 44 + i * 92 + 49, 'text-anchor': 'middle', style: 'font:500 20px var(--mono);fill:var(--ink)' }, g));
      // the same pull without whitening
      svg('rect', { x: 760, y: 250, width: 396, height: 196, rx: 20, cls: 'panel' }, g);
      ui.ig = svg('g', {}, g);
      for (let i = 0; i < N; i++) els2.push(pairEls(ui.ig, PAL[i % PAL.length], 5));
      label(fig, 780, 274, 'same pull, no whitening', { cls: 'mono l' });
      ui.col = label(fig, 1136, 424, 'collapse', { cls: 'mono r' });
      const eq = U.html('div', { cls: 'abs', 'data-step': 1 }, fig);
      Object.assign(eq.style, { left: '760px', top: '462px', width: '648px' });
      const e1 = U.html('div', { cls: 'eq left', style: { fontSize: '23px' } }, eq);
      U.tex(e1, '\\tilde Z = W_Z\\,\\big(Z-\\mu\\mathbf 1^{\\top}\\big),\\quad W_Z W_Z^{\\top}=\\cacc{\\operatorname{Cov}(Z)}^{-1}', true);
      const e2 = U.html('div', { cls: 'eq left', style: { fontSize: '23px', marginTop: '8px' } }, eq);
      U.tex(e2, '\\Lc_{\\mathrm{WMSE}}=\\frac{2}{n\\,m(m-1)}\\sum_{i}\\sum_{j<k}\\crep{\\dnse}\\big(\\cvone{\\tilde z^{(j)}_i},\\cpos{\\tilde z^{(k)}_i}\\big)', true);
    },
    enter() { t0 = performance.now(); cyc = -1; },
    frame(t, dt) {
      const el = (t - t0) / 1000, u = el % PER, cycle = Math.floor(el / PER), S = ST(), k = .045 * Math.min(dt, 34) / 16.7;
      if (cycle !== cyc) { cyc = cycle; Q = null; Qend = null; }
      let P, M = S[0], act = 0, cap, gridA = 1, cen = ease(u, 1.2, 2.4), inset = 0;
      if (u < 8.2) {
        const KF = [[2.8, 0], [4.0, 1], [4.3, 1], [5.7, 2], [6.0, 2], [7.2, 3]];
        let i = 0; while (i < KF.length - 1 && u >= KF[i + 1][0]) i++;
        const [ta, sa] = KF[i], [tb, sb] = KF[Math.min(i + 1, KF.length - 1)], q = u < KF[0][0] ? 0 : tb > ta ? U.ease(U.clamp((u - ta) / (tb - ta))) : 1;
        M = lerpM(S[sa], S[sb], q); act = sb > sa && q > 0 && q < 1 ? sb : 0;
        cap = u < 1.2 ? 'projections Z' : u < 2.8 ? 'centre: Z − μ' : act === 1 ? '1 · scale feature 1' : act === 2 ? '2 · remove feature 1 from feature 2' : act === 3 ? '3 · scale feature 2'
          : u < 4.3 ? '1 · scale feature 1' : u < 6 ? '2 · remove feature 1 from feature 2' : u < 7.2 ? '3 · scale feature 2' : 'whitened: Cov = I';
        P = ZC.map(p => { const v = mm(M, p); return [v[0] + (1 - cen) * MU[0], v[1] + (1 - cen) * MU[1]]; });
      } else if (u < 14.6) {
        if (!Q) { Q = ZC.map(p => mm(S[3], p)); Q2 = Q.map(p => p.slice()); }
        if (u < 13.4) {
          for (let i = 0; i < N; i++) {
            const a = Q[2 * i], b = Q[2 * i + 1], m = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
            [a, b].forEach(p => { p[0] += (m[0] - p[0]) * k; p[1] += (m[1] - p[1]) * k; });
            const c = Q2[2 * i], d = Q2[2 * i + 1], m2 = [(c[0] + d[0]) / 2, (c[1] + d[1]) / 2];
            [c, d].forEach(p => { p[0] += (m2[0] - p[0]) * k; p[1] += (m2[1] - p[1]) * k; p[0] *= 1 - k * .55; p[1] *= 1 - k * .55; });
          }
          Q = U.whiten2(Q);
        }
        P = Q; M = S[3]; cap = 'pull positives together'; gridA = 1 - ease(u, 8.2, 9); inset = ease(u, 8.2, 8.8);
      } else {
        if (!Qend) Qend = (Q || ZC.map(p => mm(S[3], p))).map(p => p.slice());
        const q = ease(u, 14.6, 16.4);
        P = Qend.map((p, i) => [U.lerp(p[0], ZC[i][0] + MU[0], q), U.lerp(p[1], ZC[i][1] + MU[1], q)]);
        cap = 'projections Z'; gridA = q; inset = 1 - ease(u, 14.6, 15.2); cen = 0;
      }
      ui.cap.textContent = cap;
      for (let i = 0; i < N; i++) { const a = P[2 * i], b = P[2 * i + 1]; els[i].put(CX + a[0] * SC, CY + a[1] * SC, CX + b[0] * SC, CY + b[1] * SC); }
      W.cells.forEach(cl => cl.rc.classList.toggle('on', (act === 1 && cl.i === 0 && cl.j === 0) || (act === 2 && cl.i === 1 && cl.j === 0) || (act === 3 && cl.i === 1 && cl.j === 1)));
      // the coordinate grid of the centred data, carried along by the part of W_Z applied so far
      const off = u < 8.2 ? [(1 - cen) * MU[0], (1 - cen) * MU[1]] : u >= 14.6 ? MU : [0, 0], Mg = u >= 14.6 ? S[0] : M;
      ui.grid.style.opacity = gridA.toFixed(2);
      if (gridA > .01) GL.forEach((v, i) => {
        const a1 = mm(Mg, [v, -4]), b1 = mm(Mg, [v, 4]), a2 = mm(Mg, [-5, v]), b2 = mm(Mg, [5, v]);
        at(ui.gv[i], { x1: CX + (a1[0] + off[0]) * SC, y1: CY + (a1[1] + off[1]) * SC, x2: CX + (b1[0] + off[0]) * SC, y2: CY + (b1[1] + off[1]) * SC });
        at(ui.gh[i], { x1: CX + (a2[0] + off[0]) * SC, y1: CY + (a2[1] + off[1]) * SC, x2: CX + (b2[0] + off[0]) * SC, y2: CY + (b2[1] + off[1]) * SC });
        ui.gv[i].classList.toggle('on', act === 1); ui.gh[i].classList.toggle('on', act === 2 || act === 3);
      });
      // inset: the pull without whitening shrinks everything
      ui.ig.style.opacity = inset.toFixed(2);
      if (Q2) {
        for (let i = 0; i < N; i++) { const c = Q2[2 * i], d = Q2[2 * i + 1]; els2[i].put(958 + c[0] * 26, 357 + c[1] * 26, 958 + d[0] * 26, 357 + d[1] * 26); }
        let spread = 0; Q2.forEach(p => spread += p[0] * p[0] + p[1] * p[1]);
        ui.col.style.color = spread / Q2.length < .05 && inset > .5 ? 'var(--rep)' : 'var(--line)';
      }
      const [a, b, c, mx, my] = U.cov2(P), Mv = [[a, b], [b, c]];
      [[0, 0], [0, 1], [1, 0], [1, 1]].forEach(([i, j], kk) => { cov.set(i, j, Mv[i][j] / 2.2); ui.cv[kk].textContent = fmt(Mv[i][j]); });
      const tr = a + c, det = a * c - b * b, l1 = tr / 2 + Math.sqrt(Math.max(0, tr * tr / 4 - det)), l2 = tr / 2 - Math.sqrt(Math.max(0, tr * tr / 4 - det));
      const ang = Math.atan2(l1 - a, b || 1e-9) * 180 / Math.PI;
      at(ui.ell, { cx: CX + mx * SC, cy: CY + my * SC, rx: 2 * Math.sqrt(Math.max(l1, 1e-6)) * SC, ry: 2 * Math.sqrt(Math.max(l2, 1e-6)) * SC });
      ui.ell.setAttribute('transform', `rotate(${ang.toFixed(1)} ${(CX + mx * SC).toFixed(1)} ${(CY + my * SC).toFixed(1)})`);
      ui.mu.setAttribute('transform', `translate(${(CX + mx * SC).toFixed(1)} ${(CY + my * SC).toFixed(1)})`);
      ui.mu.style.opacity = U.clamp(Math.hypot(mx, my) * 2);
    },
  };
})());

/* -------------------------------------------------------- InfoMax recap -- */
Deck.register('im-sum', (() => {
  const r = U.rng(5), G = [];
  let V = {};
  const img = (g, x, y, s, filt) => {
    const id = 'imc' + Math.random().toString(36).slice(2, 8);
    const cp = svg('clipPath', { id }, g); svg('rect', { x: -s / 2, y: -s / 2, width: s, height: s, rx: 8 }, cp);
    const G2 = svg('g', { transform: `translate(${x} ${y})` }, g);
    const im = svg('image', { href: IMG.puffin, x: -s / 2, y: -s / 2, width: s, height: s, 'clip-path': `url(#${id})`, preserveAspectRatio: 'xMidYMid slice' }, G2);
    if (filt) im.style.filter = filt;
    svg('rect', { x: -s / 2, y: -s / 2, width: s, height: s, rx: 8, cls: 'f-none s-line', 'stroke-width': 1.5 }, G2);
    return G2;
  };
  return {
    init(s) {
      [...s.querySelectorAll('.imc svg')].forEach((g, m) => {
        const grid = U.grid(g, 2, 2, 6, 6, 30, 3.2, { rx: 5 });
        const R = Array.from({ length: 6 }, (_, i) => Array.from({ length: 6 }, (_, j) => (i === j ? .35 + .3 * r() : (r() - .5) * 1.1)));
        const D = Array.from({ length: 6 }, () => 1 + .5 * r());
        G.push({ grid, R, D, m, off: m * 1.1 });
      });
      const [v1, v2, v3] = [...s.querySelectorAll('.imp-viz')];
      // 1 · two views of one image pulled together; the other image is not needed
      V.a = img(v1, 40, 46, 46); V.b = img(v1, 120, 46, 46, 'hue-rotate(25deg) saturate(1.3)');
      V.pull = svg('path', { cls: 'edge pos', 'stroke-width': 3, 'marker-end': 'url(#ah-pos)', 'marker-start': 'url(#ah-pos)' }, v1);
      const ng = svg('g', { transform: 'translate(170 92)' }, v1);
      svg('rect', { x: -19, y: -19, width: 38, height: 38, rx: 8, style: 'fill:var(--bg-3)' }, ng);
      svg('text', { x: 0, y: 8, 'text-anchor': 'middle', text: '🐈', style: 'font-size:22px;opacity:.45' }, ng);
      svg('line', { x1: -24, y1: 24, x2: 24, y2: -24, cls: 'edge rep', 'stroke-width': 3 }, ng);
      // 2 · quality vs batch size: InfoMax stays, contrastive drops at small batches (qualitative)
      svg('path', { d: 'M14,104 H182 M14,104 V6', cls: 'edge thin' }, v2);
      svg('text', { x: 182, y: 117, 'text-anchor': 'end', text: 'batch size →', style: 'font-size:10px' }, v2);
      const X = u => 14 + u * 168, Yi = u => 26 + 3 * Math.sin(u * 9), Yc = u => 26 + 70 * Math.pow(1 - u, 2.2);
      const pts = f => Array.from({ length: 41 }, (_, i) => `${X(i / 40).toFixed(1)},${f(i / 40).toFixed(1)}`).join(' L');
      V.lc = svg('path', { d: 'M' + pts(Yc), style: 'fill:none;stroke:var(--c-con);stroke-width:3;stroke-dasharray:6 5;stroke-linecap:round' }, v2);
      V.li = svg('path', { d: 'M' + pts(Yi), style: 'fill:none;stroke:var(--c-im);stroke-width:3.5;stroke-linecap:round' }, v2);
      V.scan = svg('line', { y1: 6, y2: 104, cls: 'edge line', 'stroke-width': 1.5 }, v2);
      V.di = svg('circle', { r: 5.5, style: 'fill:var(--c-im)' }, v2); V.dc = svg('circle', { r: 5.5, style: 'fill:var(--c-con)' }, v2);
      svg('text', { x: 180, y: 72, 'text-anchor': 'end', text: 'InfoMax', style: 'font-size:10.5px;fill:var(--c-im)' }, v2);
      svg('text', { x: 180, y: 88, 'text-anchor': 'end', text: 'contrastive', style: 'font-size:10.5px;fill:var(--c-con)' }, v2);
      Object.assign(V, { X, Yi, Yc });
      // 3 · colour jitter makes two differently coloured puffins identical
      img(v3, 30, 28, 44); img(v3, 30, 90, 44, 'hue-rotate(170deg) saturate(1.4)');
      V.e1 = svg('path', { cls: 'edge thin', 'marker-end': 'url(#ah)' }, v3); V.e2 = svg('path', { cls: 'edge thin', 'marker-end': 'url(#ah)' }, v3);
      V.p1 = svg('circle', { r: 7, cls: 'f-v1' }, v3); V.p2 = svg('circle', { r: 7, cls: 'f-v2' }, v3);
      V.ring = svg('circle', { cx: 150, cy: 59, r: 12, cls: 'f-none s-rep', 'stroke-width': 2.5 }, v3);
      svg('text', { x: 150, y: 92, 'text-anchor': 'middle', text: 'same point', style: 'font-size:10.5px;fill:var(--rep)' }, v3);
      V.same = v3.lastChild;
    },
    frame(t) {
      const T = t / 1000;
      G.forEach(q => {
        const P = 7, u = ((T + q.off) % P) / P;
        const e = q.m === 2 ? (u < .3 ? 0 : u < .38 ? U.ease((u - .3) / .08) : u < .9 ? 1 : 1 - U.ease((u - .9) / .1))
                            : (u < .2 ? 0 : u < .55 ? U.ease((u - .2) / .35) : u < .9 ? 1 : 1 - U.ease((u - .9) / .1));
        for (let i = 0; i < 6; i++) for (let j = 0; j < 6; j++) {
          const tgt = i === j ? (q.m === 1 ? q.D[i] : 1) : 0, sh = .04 * Math.sin(T * 2 + i * 3 + j);
          q.grid.set(i, j, U.lerp(q.R[i][j], tgt, e) + (i === j ? 0 : sh * (q.m === 2 ? 1 - e : 1)));
        }
      });
      if (!V.a) return;
      // 1 · views drift apart (new augmentation) and are pulled back together
      { const u = T % 3.6, e = u < 1.2 ? U.ease(u / 1.2) : u < 2.8 ? 1 : 1 - U.ease((u - 2.8) / .8), d = U.lerp(80, 42, e);
        V.a.setAttribute('transform', `translate(${(80 - d / 2).toFixed(1)} 46)`); V.b.setAttribute('transform', `translate(${(80 + d / 2).toFixed(1)} 46)`);
        V.pull.setAttribute('d', `M${(80 - d / 2 + 16).toFixed(1)},86 L${(80 + d / 2 - 16).toFixed(1)},86`);
        V.pull.style.opacity = (u < 1.2 ? 1 : u < 1.6 ? 1 - (u - 1.2) / .4 : 0).toFixed(2); }
      // 2 · scan from large to small batches
      { const u = (T % 5) / 5, x = 1 - U.ease(U.clamp(u / .75)), X = V.X(x);
        at(V.scan, { x1: X, x2: X }); at(V.di, { cx: X, cy: V.Yi(x) }); at(V.dc, { cx: X, cy: V.Yc(x) }); }
      // 3 · the two embeddings meet
      { const u = T % 4, e = u < .6 ? 0 : u < 2 ? U.ease((u - .6) / 1.4) : u < 3.4 ? 1 : 1 - U.ease((u - 3.4) / .6);
        const y1 = U.lerp(28, 59, e), y2 = U.lerp(90, 59, e);
        at(V.p1, { cx: 150, cy: y1 }); at(V.p2, { cx: 150, cy: y2 });
        V.e1.setAttribute('d', `M56,28 C95,28 105,${y1.toFixed(1)} 138,${y1.toFixed(1)}`); V.e2.setAttribute('d', `M56,90 C95,90 105,${y2.toFixed(1)} 138,${y2.toFixed(1)}`);
        const on = e > .97 ? 1 : 0; V.ring.style.opacity = on; V.same.style.opacity = on; }
    },
  };
})());
})();
