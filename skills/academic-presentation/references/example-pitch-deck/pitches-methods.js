/* ==========================================================================
   pitches-methods.js — DINO, SimCLR, MAE, LeJEPA, CleanDIFT, LeWorldModel
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, trap, flow } = U;
const { at, onCircle } = P;

/* ----------------------------------------------------------------- DINO -- */
/* Two global and four local crops of the image. The teacher (EMA of the student) sees the global crops; the
   student sees all. Teacher logits → minus the centre c (a running mean over batches) → softmax with a low
   temperature (sharpening) = P_t. The student's softmax P_s moves towards P_t over each cycle. A new set of crops
   every 4.4 s; the centre keeps updating. Values are illustrative (K = 10). */
Deck.register('dino', (() => {
  const K = 10, PER = 4400, tauT = .3, tauS = .6;
  const PX = 10, PY = 185, PS = 200, TY = 120, SY = 450;
  const XL = 548, XC = 712, XP = 876, BW = 110, BH = 84;
  const shared = Array.from({ length: K }, (_, i) => (i === 2 ? 1.25 : i === 8 ? .45 : .06));   // common to all images
  const own = Array.from({ length: K }, (_, i) => (i === 5 ? 1.05 : i === 6 ? .3 : 0));         // this image
  const r = U.rng(21);
  let rects = [], tiles = [], flows = [], ch = {}, cyc = -1, t0 = 0, st = null, c = null, cropF = [], cropT = [];
  const crop = glob => { const s = glob ? .58 + r() * .38 : .2 + r() * .2; return { x: r() * (1 - s), y: r() * (1 - s), s }; };
  const noise = s => Array.from({ length: K }, () => U.gauss(r) * s);
  const add = (a, b, k = 1) => a.map((v, i) => v + k * b[i]);
  function showTile(T, cr) {
    const bs = T.size / cr.s;
    Object.assign(T.el.style, { backgroundSize: `${bs.toFixed(1)}px ${bs.toFixed(1)}px`, backgroundPosition: `${(-cr.x * bs).toFixed(1)}px ${(-cr.y * bs).toFixed(1)}px` });
  }
  function newCycle() {
    const lt = st ? st.lt : add(shared, own), cNow = c.slice();
    const ltT = add(add(shared, own), noise(.09));
    const cT = cNow.map((v, i) => .55 * v + .45 * (shared[i] + .12));
    const target = ltT.map((v, i) => (v - cT[i]) * tauS / tauT);
    st = { ltF: lt, ltT, cF: cNow, cT, lsF: st ? add(target, noise(.7)) : add(target, noise(.9)), lsT: add(target, noise(.06)), lt, ls: null };
    cropF = cropT.length ? cropT : Array.from({ length: 6 }, (_, i) => crop(i < 2));
    cropT = Array.from({ length: 6 }, (_, i) => crop(i < 2));
    const f = U.view(r, .5).filter;
    tiles.forEach(T => { showTile(T, cropT[T.k]); T.el.style.filter = T.k < 2 ? f : U.view(r, .6).filter; });
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      // flows first, so the dots run under the nodes
      const fg = svg('g', {}, g);
      const pT = path(fg, `M110,183 C110,128 170,112 244,112`, 'edge', { arrow: true });
      const pS = path(fg, `M110,387 C110,440 160,446 222,446`, 'edge', { arrow: true });
      flows.push(flow(pT, { n: 2, speed: .35 }), flow(pS, { n: 2, speed: .35 }));
      flows.push(flow(path(fg, 'M340,120 L410,120', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M396,450 L410,450', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M518,120 L541,120', 'edge', { arrow: true }), { n: 1, speed: .6 }));
      flows.push(flow(path(fg, 'M518,450 L541,450', 'edge', { arrow: true }), { n: 1, speed: .6 }));
      path(fg, 'M662,120 L705,120', 'edge', { arrow: true }); path(fg, 'M826,120 L869,120', 'edge', { arrow: true });
      path(fg, 'M662,450 L869,450', 'edge', { arrow: true });
      flows.push(flow(path(fg, 'M684,66 L684,104', 'edge', { arrow: true }), { n: 1, speed: .4 }));
      const ema = path(fg, 'M465,402 L465,172', 'edge dash', { arrow: true });
      flows.push(flow(ema, { n: 3, speed: .18, cls: 'f-v2' }));
      const l1 = path(fg, 'M931,170 L931,256', 'edge rep dash'), l2 = path(fg, 'M931,314 L931,402', 'edge rep dash');
      flows.push(flow(l1, { n: 1, speed: .4, cls: 'f-rep' }), flow(l2, { n: 1, speed: .4, cls: 'f-rep', phase: .5 }));
      // image and crop outlines
      svg('image', { href: IMG.puffin, x: PX, y: PY, width: PS, height: PS, preserveAspectRatio: 'xMidYMid slice' }, g);
      svg('rect', { x: PX, y: PY, width: PS, height: PS, cls: 'frame' }, g);
      for (let k = 0; k < 6; k++) rects.push(svg('rect', { rx: 3, cls: 'f-none', style: `stroke:var(${k < 2 ? '--v2' : '--v1'});stroke-width:${k < 2 ? 2.6 : 2}` }, g));
      // crops as tiles
      const TP = [[285, 112, 0], [301, 128, 1], [262, 438, 0], [278, 454, 1], [334, 428, 2], [334, 470, 3], [374, 428, 4], [374, 470, 5]];
      TP.forEach(([x, y, k]) => {
        const size = k < 2 ? 64 : 36, el = U.html('div', { cls: 'crop' }, fig);
        Object.assign(el.style, { left: x + 'px', top: y + 'px', width: size + 'px', height: size + 'px', backgroundImage: `url(${IMG.puffin})` });
        el.style.setProperty('--rc', `var(${k < 2 ? '--v2' : '--v1'})`);
        tiles.push({ el, k, size });
      });
      label(fig, 293, 58, 'global', { cls: 'mono' });
      label(fig, 270, 506, 'global', { cls: 'mono' }); label(fig, 354, 506, 'local', { cls: 'mono' });
      // networks
      trap(g, 465, TY, 100, 104, 64, 'enc v2'); trap(g, 465, SY, 100, 104, 64, 'enc');
      label(fig, 460, TY, 'g_{\\theta_t}', { tex: true, cls: 'c-v2' }); label(fig, 460, SY, 'g_{\\theta_s}', { tex: true, cls: 'c-v1' });
      label(fig, 465, 50, 'teacher', { cls: 'mono c-v2' }); label(fig, 465, 520, 'student', { cls: 'mono c-v1' });
      label(fig, 465, 287, 'EMA', { cls: 'mono pill' });
      // bar charts
      const bg = svg('g', {}, g);
      ch.lt = P.bars(bg, XL, TY - BH / 2, BW, BH, K, { cls: 'f-v2', zero: .78 });
      ch.cn = P.bars(bg, XC, TY - BH / 2, BW, BH, K, { cls: 'f-v2', zero: .78 });
      ch.pt = P.bars(bg, XP, TY - BH / 2, BW, BH, K, { cls: 'f-v2' });
      ch.c = P.bars(bg, 650, 22, 68, 36, K, { cls: 'f-ink3', gap: 1.2 });
      ch.ls = P.bars(bg, XL, SY - BH / 2, BW, BH, K, { cls: 'f-v1', zero: .78 });
      ch.ps = P.bars(bg, XP, SY - BH / 2, BW, BH, K, { cls: 'f-v1' });
      // operations
      [[684, TY, '−'], [848, TY, '÷'], [848, SY, '÷']].forEach(([x, y, t]) => { svg('circle', { cx: x, cy: y, r: 12, cls: 'opc' }, g); svg('text', { x, y: y + 1, text: t, cls: 'opt' }, g); });
      label(fig, 638, 40, 'c', { tex: true, cls: 'c-neg' });
      label(fig, 684, 180, 'centering', { cls: 'mono' }); label(fig, 848, 180, 'sharpening', { cls: 'mono' });
      label(fig, 848, 92, '\\tau_t', { tex: true, cls: 'c-v2' }); label(fig, 848, 422, '\\tau_s', { tex: true, cls: 'c-v1' });
      label(fig, 931, 62, 'P_t', { tex: true, cls: 'c-v2' }); label(fig, 931, 512, 'P_s', { tex: true, cls: 'c-v1' });
      svg('rect', { x: 860, y: 258, width: 142, height: 54, rx: 12, cls: 'lossbox' }, g);
      label(fig, 931, 285, 'H(\\cvtwo{P_t},\\cvone{P_s})', { tex: true });
    },
    enter() { t0 = performance.now(); cyc = -1; st = null; c = shared.map(v => .7 * v + .05); cropT = []; },
    frame(t) {
      if (!c) this.enter();
      flows.forEach(f => f.tick(t));
      const ms = Math.max(0, t - t0), k = Math.floor(ms / PER), u = ms % PER;
      if (k !== cyc) { cyc = k; newCycle(); }
      const e1 = U.ease(U.clamp((u - 250) / 750)), e2 = U.ease(U.clamp((u - 1100) / 2600));
      const lt = st.ltF.map((v, i) => U.lerp(v, st.ltT[i], e1));
      c = st.cF.map((v, i) => U.lerp(v, st.cT[i], e1));
      const cen = lt.map((v, i) => v - c[i]), pt = U.softmax(cen.map(v => v / tauT));
      const ls = st.lsF.map((v, i) => U.lerp(v, st.lsT[i], e2)), ps = U.softmax(ls.map(v => v / tauS));
      st.lt = lt;
      ch.lt.set(lt, 36); ch.cn.set(cen, 36); ch.pt.set(pt, 82); ch.c.set(c, 21); ch.ls.set(ls.map(v => v * .5), 36); ch.ps.set(ps, 82);
      const ec = U.ease(U.clamp(u / 900));
      rects.forEach((el, i) => {
        const a = cropF[i], b = cropT[i], x = U.lerp(a.x, b.x, ec), y = U.lerp(a.y, b.y, ec), s = U.lerp(a.s, b.s, ec);
        at(el, { x: PX + x * PS, y: PY + y * PS, width: s * PS, height: s * PS });
      });
    },
  };
})());

/* --------------------------------------------------------------- SimCLR -- */
/* Six images, two random views each. Inner tile = view 1, outer tile = view 2, at the angle of its projection on
   the unit circle. Live gradient descent on InfoNCE (τ = 0.3): views of one image align, images spread out.
   Every few seconds everything is re-augmented and scattered again. The puffin's views on the left are the same
   two views as on the circle; the labels say which augmentations were drawn. */
Deck.register('simclr', (() => {
  const C = [770, 290], R = 178, n = 6, tau = .3, items = ['puffin', '🐈', '🚗', '🌻', '⛵', '🍎'];
  const COL = ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl'];
  const pos = Array.from({ length: 2 * n }, (_, i) => (i < n ? i + n : i - n));
  const cand = a => Array.from({ length: 2 * n }, (_, k) => k).filter(k => k !== a);
  const r = U.rng(8);
  let T, tiles = [], dots = [], chords = [], views = [], opsL = [], flows = [];
  function augment() {
    for (let i = 0; i < 2 * n; i++) {
      const v = P.aug(r, .85); tiles[i].view(v);
      if (i % n === 0) { const j = i < n ? 0 : 1; views[j].view(v); opsL[j].textContent = v.ops.join(' · '); }
    }
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const fg = svg('g', {}, g);
      flows.push(flow(path(fg, 'M168,236 C196,196 190,128 218,128', 'edge', { arrow: true }), { n: 2, speed: .35 }));
      flows.push(flow(path(fg, 'M168,334 C196,374 190,442 218,442', 'edge', { arrow: true }), { n: 2, speed: .35 }));
      flows.push(flow(path(fg, 'M340,128 C368,128 366,226 383,238', 'edge', { arrow: true }), { n: 1, speed: .45 }));
      flows.push(flow(path(fg, 'M340,442 C368,442 366,344 383,332', 'edge', { arrow: true }), { n: 1, speed: .45 }));
      flows.push(flow(path(fg, 'M478,285 L574,285', 'edge', { arrow: true }), { n: 2, speed: .5 }));
      U.thumb(fig, 90, 285, 150, { square: true });
      views.push(U.thumb(fig, 280, 128, 112, { square: true }), U.thumb(fig, 280, 442, 112, { square: true }));
      label(fig, 150, 168, "t\\sim\\T", { tex: true, cls: 'c-v1' }); label(fig, 150, 402, "t'\\sim\\T", { tex: true, cls: 'c-pos' });
      opsL.push(label(fig, 280, 202, '', { cls: 'ops' }), label(fig, 280, 516, '', { cls: 'ops' }));
      trap(g, 430, 285, 92, 236, 132, 'enc');
      label(fig, 428, 285, 'f,\\,g', { tex: true, cls: 'big' });
      label(fig, 430, 424, 'shared', { cls: 'mono' });
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, g);
      const cg = svg('g', {}, g), dg = svg('g', {}, g);
      for (let i = 0; i < n; i++) chords.push(svg('line', { cls: 'edge pos', 'stroke-width': 2.5 }, cg));
      for (let i = 0; i < 2 * n; i++) {
        const col = `var(${COL[i % n]})`;
        dots.push(svg('circle', { r: 6.5, style: i < n ? `fill:${col}` : `fill:var(--card);stroke:${col};stroke-width:3` }, dg));
        const tl = U.tile(fig, items[i % n], 44); tl.ring(col); tiles.push(tl);
      }
      label(fig, C[0], 548, 'projections on the unit sphere', { cls: 'mono' });
      T = P.trainer(2 * n, pos, cand, tau, 13, { lr: .003, clip: 3, train: 6000, hold: 2200, scramble: 1300 });
      augment();
    },
    enter() { T.reset(performance.now()); },
    frame(t, dt) {
      flows.forEach(f => f.tick(t));
      T.tick(t, dt, augment);
      T.th.forEach((a, i) => {
        const p = onCircle(C, R, a); at(dots[i], { cx: p[0], cy: p[1] });
        const q = onCircle(C, i < n ? R - 36 : R + 36, a); tiles[i].move(q[0], q[1]);
      });
      for (let i = 0; i < n; i++) {
        const a = onCircle(C, R, T.th[i]), b = onCircle(C, R, T.th[i + n]);
        at(chords[i], { x1: a[0], y1: a[1], x2: b[0], y2: b[1] });
      }
    },
  };
})());

/* ------------------------------------------------------------------ MAE -- */
/* 8 × 8 patches. Each 9 s cycle: 75% are masked (in random order), the 16 visible patches fly into the encoder,
   the decoder gets the encoded patches plus a mask token at every masked position, and the reconstruction fills
   in (masked patches from a blurred copy of the image); the loss is on the masked patches. */
Deck.register('mae', (() => {
  const G = 8, CS = 28, ST = 30, GW = G * ST - 2;
  const IN = [4, 166], OUT = [700, 166];
  const ENC = { x: 294, y: 172, w: 160, h: 226 }, DEC = { x: 506, y: 205, w: 140, h: 160 };
  const PER = 9000, NV = 16;
  const r = U.rng(3);
  let inP = [], fly = [], tok = [], outP = [], encBox, vis = [], visSet = new Set(), rankM = [], rankO = [], t0 = 0, cyc = -1, blurURL = '', flows = [];
  const cache = new Map();
  const set = (el, k, v) => { const key = el; let o = cache.get(key); if (!o) cache.set(key, o = {}); if (o[k] !== v) { o[k] = v; el.style[k] = v; } };
  const slot = k => [ENC.x + (ENC.w - (4 * ST - 2)) / 2 + (k % 4) * ST, ENC.y + (ENC.h - (4 * ST - 2)) / 2 + Math.floor(k / 4) * ST];
  function newCycle() {
    const idx = [...Array(G * G).keys()].sort(() => r() - .5);
    vis = idx.slice(0, NV).sort((a, b) => a - b); visSet = new Set(vis);
    const masked = idx.slice(NV);
    rankM = new Array(G * G).fill(0); masked.forEach((p, k) => { rankM[p] = k; });
    rankO = new Array(G * G).fill(0); [...Array(G * G).keys()].sort(() => r() - .5).forEach((p, k) => { rankO[p] = k; });
    vis.forEach((p, k) => { const i = Math.floor(p / G), j = p % G; fly[k].style.backgroundPosition = `${-j * ST}px ${-i * ST}px`; });
    outP.forEach((el, p) => {
      const i = Math.floor(p / G), j = p % G;
      el.style.backgroundImage = `url(${visSet.has(p) ? IMG.puffin : blurURL || IMG.puffin})`;
      el.style.backgroundPosition = `${-j * ST}px ${-i * ST}px`;
    });
    tok.forEach((el, p) => { el.setAttribute('class', visSet.has(p) ? 'f-v1' : 'f-bg3'); });
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      P.blurred(26, GW).then(u => { blurURL = u; outP.forEach((el, p) => { if (!visSet.has(p)) el.style.backgroundImage = `url(${u})`; }); });
      flows.push(flow(path(g, `M${IN[0] + GW + 8},285 L${ENC.x - 6},285`, 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(g, `M${ENC.x + ENC.w + 6},285 L${DEC.x - 6},285`, 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(g, `M${DEC.x + DEC.w + 6},285 L${OUT[0] - 8},285`, 'edge', { arrow: true }), { n: 1, speed: .5 }));
      encBox = svg('rect', { x: ENC.x, y: ENC.y, width: ENC.w, height: ENC.h, rx: 18, cls: 'enc' }, g);
      svg('rect', { x: DEC.x, y: DEC.y, width: DEC.w, height: DEC.h, rx: 14, cls: 'enc acc' }, g);
      for (let p = 0; p < G * G; p++) { const i = Math.floor(p / G), j = p % G; tok.push(svg('rect', { x: DEC.x + 11 + j * 15, y: DEC.y + 21 + i * 15, width: 13, height: 13, rx: 2.5, opacity: 0 }, g)); }
      svg('rect', { x: OUT[0] - 1, y: OUT[1] - 1, width: GW + 2, height: GW + 2, rx: 4, cls: 'f-none s-line', 'stroke-dasharray': '4 5', 'stroke-width': 1.5 }, g);
      const bg = `url(${IMG.puffin})`;
      for (let p = 0; p < G * G; p++) {
        const i = Math.floor(p / G), j = p % G;
        const a = U.html('div', { cls: 'patch-in' }, fig);
        Object.assign(a.style, { left: IN[0] + j * ST + 'px', top: IN[1] + i * ST + 'px', width: CS + 'px', height: CS + 'px', backgroundImage: bg, backgroundSize: `${GW}px ${GW}px`, backgroundPosition: `${-j * ST}px ${-i * ST}px` });
        U.html('i', {}, a); inP.push(a);
        const o = U.html('div', { cls: 'patch-out' }, fig);
        Object.assign(o.style, { left: OUT[0] + j * ST + 'px', top: OUT[1] + i * ST + 'px', width: CS + 'px', height: CS + 'px', backgroundSize: `${GW}px ${GW}px`, opacity: 0 });
        outP.push(o);
      }
      for (let k = 0; k < NV; k++) {
        const f = U.html('div', { cls: 'flyer' }, fig);
        Object.assign(f.style, { width: CS + 'px', height: CS + 'px', backgroundImage: bg, backgroundSize: `${GW}px ${GW}px`, opacity: 0 });
        fly.push(f);
      }
      label(fig, IN[0] + GW / 2, 142, '75% masked', { cls: 'mono' });
      label(fig, ENC.x + ENC.w / 2, 148, 'encoder', { cls: 'mono c-v1' });
      label(fig, ENC.x + ENC.w / 2, 422, 'visible patches only', { cls: 'mono' });
      label(fig, DEC.x + DEC.w / 2, 181, 'decoder', { cls: 'mono c-acc' });
      label(fig, DEC.x + DEC.w / 2, 389, '+ mask tokens', { cls: 'mono' });
      label(fig, OUT[0] + GW / 2, 142, 'reconstruction', { cls: 'mono' });
      label(fig, OUT[0] + GW / 2, 428, 'loss on masked patches', { cls: 'mono c-rep' });
    },
    enter() { t0 = performance.now(); cyc = -1; },
    frame(t) {
      flows.forEach(f => f.tick(t));
      const ms = Math.max(0, t - t0), k = Math.floor(ms / PER), u = ms % PER;
      if (k !== cyc) { cyc = k; newCycle(); }
      const back = U.smooth(8200, 8750, u);                     // end of cycle: everything returns
      for (let p = 0; p < G * G; p++) {
        const m = !visSet.has(p), el = inP[p];
        if (m) { set(el.firstChild, 'opacity', (U.smooth(0, 1, (u - 300 - rankM[p] * 22) / 260) * (1 - back)).toFixed(2)); set(el, 'opacity', '1'); }
        else { set(el.firstChild, 'opacity', '0'); set(el, 'opacity', '1'); }
        const o = outP[p], oa = U.smooth(0, 1, (u - 3900 - rankO[p] * 24) / 300) * (1 - back);
        set(o, 'opacity', oa.toFixed(2));
        o.classList.toggle('loss', m && u > 5400 && u < 8200);
        tok[p].setAttribute('opacity', (U.smooth(0, 1, (u - 3100 - p * 9) / 200) * (1 - back)).toFixed(2));
      }
      vis.forEach((p, kk) => {
        const fs = 1700 + kk * 40, e = U.ease(U.clamp((u - fs) / 900)), i = Math.floor(p / G), j = p % G, s2 = slot(kk);
        const x = U.lerp(IN[0] + j * ST, s2[0], e), y = U.lerp(IN[1] + i * ST, s2[1], e);
        set(fly[kk], 'transform', `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`);
        set(fly[kk], 'opacity', (u < fs ? 0 : 1 - back).toFixed(2));
      });
      const glow = u > 2650 && u < 3500;
      if (encBox._g !== glow) { encBox._g = glow; encBox.classList.toggle('glow', glow); }
    },
  };
})());

/* --------------------------------------------------------------- LeJEPA -- */
/* SIGReg computed live in 2-D. 240 embeddings start from a bad configuration (a line, two clumps, a ring, a
   square, a point). Each frame, 8 fresh random directions; the projections onto each are compared with N(0,1)
   by the Epps–Pulley statistic (characteristic functions, Gaussian weight, trapezoid rule on t ∈ [0, 5]), and the
   points take a gradient step on the mean statistic. Three directions are drawn with their histograms. */
Deck.register('lejepa', (() => {
  const C = [500, 262], S = 40, D = 168, NB = 24, BWD = 6 / NB, HS = 150, n = 240, M = 8, PER = 8800;
  const LR = .3;
  const TG = Array.from({ length: 11 }, (_, k) => k * .5);
  const WT = TG.map((t, k) => Math.exp(-t * t / 2) * .5 * (k === 0 || k === 10 ? .5 : 1));
  const PHI = TG.map(t => Math.exp(-t * t / 2));
  const r = U.rng(17);
  const z = new Float64Array(2 * n), from = new Float64Array(2 * n), shape = new Float64Array(2 * n), gz = new Float64Array(2 * n);
  const sv = new Float64Array(n), cs = new Float64Array(TG.length), sn = new Float64Array(TG.length);
  let dirs = [], dotEls = [], beta = U.tw(.3), lastTurn = 0, cyc = -1, t0 = 0, sig = 0, sigEl, lab = {}, shapeK = 0, rays = [];
  const SHAPES = [
    i => { const u = U.gauss(r) * 1.5, v = U.gauss(r) * .07, a = .5; return [u * Math.cos(a) - v * Math.sin(a) + .4, u * Math.sin(a) + v * Math.cos(a) - .2]; },   // line
    i => { const s = i % 2 ? 1 : -1; return [s * 1.3 + U.gauss(r) * .28 + .3, s * .45 + U.gauss(r) * .28]; },                                                    // two clumps
    () => { const a = r() * 6.2832, R = 1.7 + U.gauss(r) * .08; return [R * Math.cos(a), R * Math.sin(a)]; },                                                       // ring
    () => [(r() - .5) * 2.6 + .7, (r() - .5) * 2.6 - .4],                                                                                                             // square
    () => [U.gauss(r) * .12 - .9, U.gauss(r) * .12 + .7],                                                                                                             // a point
  ];
  const scr = (x, y) => [C[0] + x * S, C[1] - y * S];
  function stepSIG(lr) {
    gz.fill(0); let tot = 0;
    for (let m = 0; m < M; m++) {
      const a = r() * 6.2832, ax = Math.cos(a), ay = Math.sin(a);
      for (let i = 0; i < n; i++) sv[i] = z[2 * i] * ax + z[2 * i + 1] * ay;
      cs.fill(0); sn.fill(0);
      for (let i = 0; i < n; i++) for (let k = 1; k < TG.length; k++) { const q = TG[k] * sv[i]; cs[k] += Math.cos(q); sn[k] += Math.sin(q); }
      cs[0] = n;
      let ep = 0;
      for (let k = 0; k < TG.length; k++) { cs[k] /= n; sn[k] /= n; ep += 2 * WT[k] * ((cs[k] - PHI[k]) ** 2 + sn[k] ** 2); }
      tot += ep;
      for (let i = 0; i < n; i++) {
        let d = 0;
        for (let k = 1; k < TG.length; k++) { const t = TG[k], q = t * sv[i]; d += 4 * WT[k] * t * (-(cs[k] - PHI[k]) * Math.sin(q) + sn[k] * Math.cos(q)); }
        gz[2 * i] += d * ax; gz[2 * i + 1] += d * ay;
      }
    }
    for (let i = 0; i < 2 * n; i++) z[i] -= lr * U.clamp(gz[i] / M, -.7, .7);
    return tot / M;
  }
  function measure() { let tot = 0; for (let m = 0; m < 4; m++) { const a = m * .785, ax = Math.cos(a), ay = Math.sin(a); for (let i = 0; i < n; i++) sv[i] = z[2 * i] * ax + z[2 * i + 1] * ay; for (let k = 0; k < TG.length; k++) { let c = 0, s = 0; for (let i = 0; i < n; i++) { c += Math.cos(TG[k] * sv[i]); s += Math.sin(TG[k] * sv[i]); } tot += 2 * WT[k] * ((c / n - PHI[k]) ** 2 + (s / n) ** 2); } } return tot / 4; }
  function newCycle() {
    from.set(z);
    const f = SHAPES[shapeK++ % SHAPES.length];
    for (let i = 0; i < n; i++) { const p = f(i); shape[2 * i] = p[0]; shape[2 * i + 1] = p[1]; }
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const hg = svg('g', {}, g), rg = svg('g', {}, g), pg = svg('g', {}, g);
      for (let d = 0; d < 3; d++) {
        dirs.push({ axis: svg('line', { cls: 'edge thin dash' }, hg),
          hist: svg('path', { style: 'fill:color-mix(in oklab, var(--acc) 42%, transparent);stroke:var(--acc);stroke-width:1' }, hg),
          base: svg('line', { cls: 'edge thin' }, hg),
          curve: svg('path', { cls: 'f-none', style: 'stroke:var(--hl);stroke-width:2.6;stroke-linejoin:round' }, hg) });
        for (let j = 0; j < 7; j++) rays.push({ d, i: j * 31 + d * 7, el: svg('line', { cls: 'edge line thin', opacity: .8 }, rg) });
      }
      for (let i = 0; i < n; i++) dotEls.push(svg('circle', { r: 3.2, style: 'fill:var(--c-im);opacity:.8' }, pg));
      lab.proj = label(fig, 0, 0, '\\cacc{a^{\\top}\\!z}', { tex: true });
      lab.gauss = label(fig, 0, 0, '\\chl{\\mathcal N(0,1)}', { tex: true });
      label(fig, 880, 222, 'SIGReg', { cls: 'mono' });
      sigEl = label(fig, 880, 258, '', { cls: 'num c-rep', style: { fontSize: '34px' } });
      label(fig, 880, 300, 'random directions', { cls: 'mono' });
      label(fig, 880, 322, 'resampled every step', { cls: 'mono' });
      label(fig, 500, 548, '\\Lc_{\\text{LeJEPA}}=(1-\\lambda)\\,\\Lc_{\\text{pred}}+\\lambda\\,\\mathrm{SIGReg}', { tex: true, cls: 'eqlbl', style: { fontSize: '25px' } });
      for (let i = 0; i < n; i++) { const p = SHAPES[0](i); z[2 * i] = p[0]; z[2 * i + 1] = p[1]; }
    },
    enter() { t0 = performance.now(); cyc = -1; shapeK = 0; },
    frame(t, dt) {
      const ms = Math.max(0, t - t0), k = Math.floor(ms / PER), u = ms % PER;
      if (k !== cyc) { cyc = k; newCycle(); }
      if (u < 1100) { const e = U.ease(u / 1100); for (let i = 0; i < 2 * n; i++) z[i] = U.lerp(from[i], shape[i], e); sig = measure(); }
      else if (u < 7300) sig = stepSIG(LR * Math.min(dt, 34) / 16.7);
      else if (u % 500 < 20) sig = measure();
      if (t - lastTurn > 1700) { lastTurn = t; beta.to(beta.target + .6 + r() * 1.4, 900); }
      for (let i = 0; i < n; i++) { const p = scr(z[2 * i], z[2 * i + 1]); dotEls[i].setAttribute('cx', p[0].toFixed(1)); dotEls[i].setAttribute('cy', p[1].toFixed(1)); }
      const b = beta.v;
      dirs.forEach((dd, d) => {
        const a = b + d * 2.0944, ax = Math.cos(a), ay = Math.sin(a);
        const as = [ax, -ay], ns = [-ay, -ax];                 // screen: direction along the baseline, outward normal
        const O = [C[0] + ns[0] * D, C[1] + ns[1] * D], base = s => [O[0] + as[0] * s * S, O[1] + as[1] * s * S];
        const cnt = new Array(NB).fill(0);
        for (let i = 0; i < n; i++) { const s = z[2 * i] * ax + z[2 * i + 1] * ay, bi = Math.floor((s + 3) / BWD); if (bi >= 0 && bi < NB) cnt[bi]++; }
        let hp = '';
        cnt.forEach((c, bi) => {
          if (!c) return;
          const h = Math.min(92, c / (n * BWD) * HS), s0 = -3 + bi * BWD + .02, s1 = s0 + BWD - .04, p0 = base(s0), p1 = base(s1);
          hp += `M${p0[0].toFixed(1)},${p0[1].toFixed(1)}L${p1[0].toFixed(1)},${p1[1].toFixed(1)}L${(p1[0] + ns[0] * h).toFixed(1)},${(p1[1] + ns[1] * h).toFixed(1)}L${(p0[0] + ns[0] * h).toFixed(1)},${(p0[1] + ns[1] * h).toFixed(1)}Z`;
        });
        dd.hist.setAttribute('d', hp);
        let cp = '';
        for (let j = 0; j <= 48; j++) { const s = -3 + j / 8, p = base(s), h = Math.exp(-s * s / 2) / 2.5066 * HS; cp += (j ? 'L' : 'M') + (p[0] + ns[0] * h).toFixed(1) + ',' + (p[1] + ns[1] * h).toFixed(1); }
        dd.curve.setAttribute('d', cp);
        const b0 = base(-3.15), b1 = base(3.15);
        at(dd.base, { x1: b0[0], y1: b0[1], x2: b1[0], y2: b1[1] });
        at(dd.axis, { x1: C[0] - as[0] * 3.3 * S, y1: C[1] - as[1] * 3.3 * S, x2: C[0] + as[0] * 3.3 * S, y2: C[1] + as[1] * 3.3 * S });
        if (d === 0) {
          const pl = base(2.5), pg2 = base(-2.55);
          Object.assign(lab.proj.style, { left: (pl[0] + ns[0] * 40).toFixed(1) + 'px', top: (pl[1] + ns[1] * 40).toFixed(1) + 'px' });
          Object.assign(lab.gauss.style, { left: (pg2[0] + ns[0] * 40).toFixed(1) + 'px', top: (pg2[1] + ns[1] * 40).toFixed(1) + 'px' });
        }
      });
      rays.forEach(ry => {
        const a = b + ry.d * 2.0944, ax = Math.cos(a), ay = Math.sin(a), as = [ax, -ay], ns = [-ay, -ax];
        const x = z[2 * ry.i], y = z[2 * ry.i + 1], s = x * ax + y * ay, p = scr(x, y);
        const q = [C[0] + ns[0] * D + as[0] * s * S, C[1] + ns[1] * D + as[1] * s * S];
        at(ry.el, { x1: p[0], y1: p[1], x2: q[0], y2: q[1] });
      });
      sigEl.textContent = sig.toFixed(3);
    },
  };
})());

/* ------------------------------------------------------------ CleanDIFT -- */
/* Training: the frozen diffusion U-Net (teacher) sees the noisy image x_t; the trainable copy (student) sees the
   clean image and no timestep. A timestep-conditioned head h_t maps the student's features to the teacher's at t
   (cosine similarity). Three timesteps per image, one from each third of [1, 999]; the noisy image is computed
   live with Stable Diffusion's noise schedule (in pixel space here). Build 1: inference uses the student alone. */
Deck.register('cleandift', (() => {
  const IS = 150, PER = 5600, AX = [36, 404], AY = 262;
  const abar = (() => { const a = new Float64Array(1000); let p = 1; for (let i = 0; i < 1000; i++) { const b = Math.pow(Math.sqrt(.00085) + (Math.sqrt(.012) - Math.sqrt(.00085)) * i / 999, 2); p *= 1 - b; a[i] = p; } return a; })();
  const r = U.rng(4);
  let cvN, cvC, img = null, eps = null, out = null, lastT = -1, tNow = 0, ts = [10, 400, 800], cyc = -1, t0 = 0, cur, curL, marks = [], flows = [], featT, featS, featP, stepN = 0;
  const tx = t => AX[0] + (AX[1] - AX[0]) * t / 999;
  function unet(g, cx, cy, cls) {
    const H = [100, 66, 38, 66, 100], DY = [0, 15, 28, 15, 0], X = i => cx - 84 + i * 42;
    H.forEach((h, i) => { if (i) path(g, `M${X(i - 1) + 13},${cy + DY[i - 1] * .5 + DY[i] * .5} L${X(i) - 13},${cy + DY[i] * .5 + DY[i - 1] * .5}`, 'edge thin'); });
    path(g, `M${X(0)},${cy - 56} C${X(0)},${cy - 82} ${X(4)},${cy - 82} ${X(4)},${cy - 56}`, 'edge thin dash');
    path(g, `M${X(1)},${cy - 24} C${X(1)},${cy - 52} ${X(3)},${cy - 52} ${X(3)},${cy - 24}`, 'edge thin dash');
    H.forEach((h, i) => svg('rect', { x: X(i) - 12, y: cy + DY[i] - h / 2, width: 24, height: h, rx: 6, cls }, g));
  }
  function stack(g, cx, cy) {
    for (let k = 2; k >= 1; k--) svg('rect', { x: cx - 26 + k * 7, y: cy - 26 - k * 7, width: 52, height: 52, rx: 6, cls: 'node', 'stroke-width': 1.5 }, g);
    return U.grid(g, cx - 26, cy - 26, 4, 4, 12.25, 1, { rx: 2 });
  }
  const PAT = Array.from({ length: 16 }, (_, k) => .8 * Math.sin(k * 1.7 + .4) * Math.cos(k * .6));
  const PAT2 = Array.from({ length: 16 }, (_, k) => .8 * Math.cos(k * 2.3 + 1.1) * Math.sin(k * .9 + .3));
  function newCycle() {
    ts = [1 + r() * 332, 334 + r() * 332, 667 + r() * 332].map(Math.round);
    for (let i = 0; eps && i < eps.length; i++) eps[i] = U.gt();
    ts.forEach((t, k) => { marks[k].setAttribute('transform', `translate(${tx(t).toFixed(1)} 0)`); });
  }
  function noisy(t) {
    if (!img || !cvN) return;
    const a = Math.sqrt(abar[t]), b = Math.sqrt(1 - abar[t]), D = out.data, S = img.data;
    for (let p = 0, q = 0; p < S.length; p += 4, q += 3) {
      for (let c = 0; c < 3; c++) D[p + c] = 127.5 * (a * (S[p + c] / 127.5 - 1) + b * eps[q + c] + 1);
      D[p + 3] = 255;
    }
    cvN.putImageData(out, 0, 0);
  }
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const tg = svg('g', { 'data-dim': 1 }, g), sg = svg('g', {}, g);
      flows.push(flow(path(tg, 'M176,120 L208,120', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(tg, 'M408,120 L722,120', 'edge', { arrow: true }), { n: 2, speed: .35 }));
      flows.push(flow(path(sg, 'M176,420 L208,420', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(sg, 'M408,420 L470,420', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      const hg = svg('g', { 'data-dim': 1 }, g);
      flows.push(flow(path(hg, 'M550,420 L582,420', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(hg, 'M642,420 L722,420', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      const lk = path(hg, 'M760,374 L760,168', 'edge acc dash', { arrow: 'ah-acc' });
      flows.push(flow(lk, { n: 2, speed: .45, cls: 'f-acc' }));
      unet(tg, 310, 128, 'enc v2'); unet(sg, 310, 428, 'enc');
      label(fig, 310, 30, 'teacher · frozen', { cls: 'mono c-v2', dim: 1 });
      label(fig, 310, 508, 'student · trainable', { cls: 'mono c-v1' });
      featT = stack(tg, 760, 120); featS = stack(sg, 510, 420); featP = stack(hg, 760, 420);
      trap(hg, 612, 420, 60, 70, 44, 'enc acc');
      label(fig, 610, 420, 'h_t', { tex: true, cls: 'c-acc', dim: 1 });
      label(fig, 760, 270, 'cosine similarity', { cls: 'mono pill c-acc', dim: 1 });
      // images
      const wN = U.html('div', { cls: 'cvpanel' }, fig); Object.assign(wN.style, { left: '20px', top: '45px', width: IS + 'px', height: IS + 'px', overflow: 'hidden' });
      wN.dataset.dim = 1;
      const cN = U.html('canvas', {}, wN); cN.width = cN.height = IS; Object.assign(cN.style, { width: '100%', height: '100%', display: 'block' });
      const wC = U.html('div', { cls: 'cvpanel' }, fig); Object.assign(wC.style, { left: '20px', top: '345px', width: IS + 'px', height: IS + 'px', overflow: 'hidden' });
      const im = U.html('img', { src: IMG.puffin, alt: '', draggable: 'false' }, wC); Object.assign(im.style, { width: '100%', height: '100%', display: 'block', objectFit: 'cover' });
      label(fig, 95, 24, 'x_t', { tex: true, cls: 'c-v2', dim: 1 }); label(fig, 95, 514, 'x', { tex: true, cls: 'c-v1' });
      // timestep axis
      const ag = svg('g', { 'data-dim': 1 }, g);
      svg('line', { x1: AX[0], x2: AX[1], y1: AY, y2: AY, cls: 'edge', 'stroke-width': 2 }, ag);
      [333, 666].forEach(t => svg('line', { x1: tx(t), x2: tx(t), y1: AY - 7, y2: AY + 7, cls: 'edge thin' }, ag));
      svg('text', { x: AX[0], y: AY + 26, text: '1', 'text-anchor': 'middle' }, ag); svg('text', { x: AX[1], y: AY + 26, text: '999', 'text-anchor': 'middle' }, ag);
      for (let k = 0; k < 3; k++) { const m = svg('g', {}, ag); svg('path', { d: `M0,${AY - 9} l-6,-9 h12 Z`, cls: 'f-ink3', opacity: .55 }, m); marks.push(m); }
      cur = svg('g', {}, ag); svg('line', { x1: 0, x2: 0, y1: AY - 22, y2: AY + 12, cls: 'edge v2', 'stroke-width': 3 }, cur); svg('circle', { cx: 0, cy: AY, r: 6, cls: 'f-v2' }, cur);
      curL = label(fig, 0, AY - 40, '', { cls: 'ops c-v2', dim: 1 });
      label(fig, AX[0] - 22, AY, 't', { tex: true, dim: 1 });
      label(fig, 510, 486, 'used downstream', { cls: 'mono c-pos', step: 1 });
      label(fig, 220, 340, 'no noise, no t', { cls: 'mono c-pos', step: 1 });
      cvN = cN.getContext('2d'); out = cvN.createImageData(IS, IS);
      P.pixels(IS).then(d => { img = d; eps = new Float32Array(IS * IS * 3); for (let i = 0; i < eps.length; i++) eps[i] = U.gt(); lastT = -1; });
    },
    enter() { t0 = performance.now(); cyc = -1; },
    step(s, n) { stepN = n; },
    frame(t) {
      flows.forEach(f => f.tick(t));
      const ms = Math.max(0, t - t0), k = Math.floor(ms / PER), u = ms % PER;
      if (k !== cyc) { cyc = k; newCycle(); lastT = -1; }
      // cursor: move to t1, hold, t2, hold, t3, hold, back
      const seg = [[0, 500, 0, ts[0]], [500, 1600, ts[0], ts[0]], [1600, 2100, ts[0], ts[1]], [2100, 3200, ts[1], ts[1]], [3200, 3700, ts[1], ts[2]], [3700, 4900, ts[2], ts[2]], [4900, 5600, ts[2], 0]];
      for (const [a, b, x0, x1] of seg) if (u >= a && u < b) { tNow = Math.round(U.lerp(x0, x1, U.ease((u - a) / (b - a)))); break; }
      tNow = U.clamp(tNow, 0, 999);
      cur.setAttribute('transform', `translate(${tx(tNow).toFixed(1)} 0)`);
      curL.style.left = tx(tNow) + 'px'; curL.textContent = `t = ${tNow}`;
      if (Math.abs(tNow - lastT) >= 2 || lastT < 0) { lastT = tNow; noisy(tNow); }
      const nz = Math.sqrt(1 - abar[tNow]), T = t / 1000;
      for (let q = 0; q < 16; q++) {
        const i = q >> 2, j = q & 3, w = .12 * Math.sin(T * 1.3 + q);
        const tv = PAT[q] * (1 - .55 * nz) + .5 * nz * Math.sin(q * 12.9898 + Math.floor(T * 3) * 4.1);
        featT.set(i, j, tv + w); featP.set(i, j, tv + w * .8 + .04 * Math.sin(T * 2 + q * 3));
        featS.set(i, j, PAT2[q] + .1 * Math.sin(T * 1.1 + q * 1.7));
      }
    },
  };
})());

/* --------------------------------------------------------- LeWorldModel -- */
/* Push-T, scripted: the agent (blue) pushes the T-block onto the target (dashed). Frames o_t and o_{t+1} go
   through the shared encoder; the predictor gets z_t and the action and predicts the next embedding; the loss is
   the squared error plus SIGReg. The latent panel is schematic: a fixed linear map of the true state.
   Build 1: CEM planning in latent space towards the goal embedding (real CEM on a toy linear latent model). */
Deck.register('lewm', (() => {
  const PER = 10, DT = .6, START = { x: 34, y: 66, a: -.9 }, GOAL = { x: 66, y: 40, a: .35 };
  const PAN = { x: 612, y: 34, w: 376, h: 430 };
  const r = U.rng(12);
  const Wm = [[1.1, -.4, .3, -.25, .15, .05], [.8, .35, -.35, .4, -.05, .2]];
  let cvA, cvB, fit = null, trail, curD, nextD, predD, goalS, fan = [], elite, steps = [], curL, predL, planM = null, lastPlan = -1e9, it = 0, stepN = 0, flows = [], t0 = 0, cem = null;
  const dir = (() => { const dx = GOAL.x - START.x, dy = GOAL.y - START.y, L = Math.hypot(dx, dy); return [dx / L, dy / L]; })();
  function state(tau) {
    tau = ((tau % PER) + PER) % PER;
    const q = U.ease(U.clamp((tau - 1.2) / 6.3)), pose = { x: U.lerp(START.x, GOAL.x, q), y: U.lerp(START.y, GOAL.y, q), a: U.lerp(START.a, GOAL.a, q) };
    const contact = p => [p.x - dir[0] * 25, p.y - dir[1] * 25];
    let ag;
    if (tau < 1.2) { const e = U.ease(tau / 1.2), c0 = contact(START); ag = [U.lerp(16, c0[0], e), U.lerp(22, c0[1], e)]; }
    else if (tau < 7.5) { const c0 = contact(pose); ag = [c0[0] - dir[1] * 3 * Math.sin(tau * 3), c0[1] + dir[0] * 3 * Math.sin(tau * 3)]; }
    else { const c0 = contact(GOAL), e = U.ease(U.clamp((tau - 7.5) / 1.2)); ag = [c0[0] - dir[0] * 16 * e, c0[1] - dir[1] * 16 * e]; }
    return { pose, ag };
  }
  const feat = s => [s.pose.x / 30, s.pose.y / 30, Math.cos(s.pose.a), Math.sin(s.pose.a), s.ag[0] / 60, s.ag[1] / 60];
  const lat = s => { const f = feat(s); return Wm.map(w => w.reduce((a, v, i) => a + v * f[i], 0)); };
  const toPan = z => [fit.ox + z[0] * fit.k, fit.oy - z[1] * fit.k];
  const TS = 'M-20,-16 L20,-16 L20,-6 L5,-6 L5,20 L-5,20 L-5,-6 L-20,-6 Z';
  function drawEnv(cv, s) {
    const g = cv.begin(), c = P.cols(), k = cv.w / 100;
    g.fillStyle = c['--bg-2']; g.fillRect(0, 0, cv.w, cv.h);
    const shape = (p, fill, dash) => {
      g.save(); g.scale(k, k); g.translate(p.x, p.y); g.rotate(p.a);
      g.beginPath(); const pts = [[-20, -16], [20, -16], [20, -6], [5, -6], [5, 20], [-5, 20], [-5, -6], [-20, -6]];
      pts.forEach((q, i) => (i ? g.lineTo(q[0], q[1]) : g.moveTo(q[0], q[1]))); g.closePath();
      if (dash) { g.setLineDash([3, 2.5]); g.lineWidth = 1.4; g.strokeStyle = c['--pos']; g.stroke(); } else { g.fillStyle = fill; g.fill(); }
      g.restore();
    };
    shape(GOAL, null, true); shape(s.pose, c['--c-pre']);
    g.fillStyle = c['--v1']; g.beginPath(); g.arc(s.ag[0] * k, s.ag[1] * k, 4.6 * k, 0, 6.2832); g.fill();
  }
  function planCEM(z0, zg) {         // toy latent dynamics z_{k+1} = z_k + a_k (panel pixels), horizon 5
    const H = 5, N = 24, E = 5, ITER = 4, res = [];
    let mu = Array.from({ length: H }, () => [0, 0]), sd = Array.from({ length: H }, () => [22, 22]);
    for (let itn = 0; itn < ITER; itn++) {
      const smp = [];
      for (let j = 0; j < N; j++) {
        let p = z0.slice(); const tr = [p.slice()], c0 = [U.gauss(r), U.gauss(r)];        // smooth sequences: a shared offset plus a little per-step noise
        for (let h = 0; h < H; h++) { p = [p[0] + mu[h][0] + sd[h][0] * (.85 * c0[0] + .4 * U.gauss(r)), p[1] + mu[h][1] + sd[h][1] * (.85 * c0[1] + .4 * U.gauss(r))]; tr.push(p); }
        smp.push({ tr, cost: (p[0] - zg[0]) ** 2 + (p[1] - zg[1]) ** 2 });
      }
      smp.sort((a, b) => a.cost - b.cost);
      const el = smp.slice(0, E);
      mu = mu.map((_, h) => [0, 1].map(d => el.reduce((s2, e) => s2 + (e.tr[h + 1][d] - e.tr[h][d]), 0) / E));
      sd = sd.map((_, h) => [0, 1].map(d => Math.max(3, Math.sqrt(el.reduce((s2, e) => s2 + ((e.tr[h + 1][d] - e.tr[h][d]) - mu[h][d]) ** 2, 0) / E))));
      res.push({ smp, mean: mu.reduce((acc, m) => { const q = acc[acc.length - 1]; acc.push([q[0] + m[0], q[1] + m[1]]); return acc; }, [z0.slice()]) });
    }
    return res;
  }
  const poly = pts => pts.map(p => p[0].toFixed(1) + ',' + p[1].toFixed(1)).join(' ');
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const fg = svg('g', {}, g);
      flows.push(flow(path(fg, 'M134,115 L154,115', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M134,385 L154,385', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M235,115 L251,115', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M296,115 C330,115 350,150 362,201', 'edge', { arrow: true }), { n: 1, speed: .45 }));
      flows.push(flow(path(fg, 'M420,166 L420,201', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M452,245 L491,245', 'edge', { arrow: true }), { n: 1, speed: .5 }));
      flows.push(flow(path(fg, 'M235,385 L491,385', 'edge', { arrow: true }), { n: 2, speed: .4 }));
      const ml = path(fg, 'M515,268 L515,362', 'edge rep dash');
      flows.push(flow(ml, { n: 1, speed: .5, cls: 'f-rep' }));
      path(fg, 'M195,162 L195,338', 'edge dash line');
      path(fg, 'M306,80 L292,98', 'edge thin dash');
      trap(g, 195, 115, 76, 92, 54, 'enc'); trap(g, 195, 385, 76, 92, 54, 'enc');
      label(fig, 195, 52, 'encoder', { cls: 'mono c-v1' }); label(fig, 195, 250, 'shared', { cls: 'mono pill' });
      svg('circle', { cx: 275, cy: 115, r: 22, cls: 'node v1' }, g); label(fig, 275, 115, 'z_t', { tex: true, cls: 'c-v1' });
      svg('rect', { x: 330, y: 205, width: 122, height: 80, rx: 14, cls: 'enc acc' }, g); label(fig, 391, 245, 'predictor', { cls: 'mono c-acc' });
      label(fig, 420, 150, 'a_t', { tex: true });
      svg('circle', { cx: 515, cy: 245, r: 22, cls: 'node acc' }, g); label(fig, 515, 245, '\\hat z_{t+1}', { tex: true, cls: 'c-acc', style: { fontSize: '18px' } });
      svg('circle', { cx: 515, cy: 385, r: 22, cls: 'node pos' }, g); label(fig, 515, 385, 'z_{t+1}', { tex: true, cls: 'c-pos', style: { fontSize: '18px' } });
      label(fig, 546, 315, 'MSE', { cls: 'mono c-rep l' });
      // SIGReg glyph near z_t
      let bp = ''; for (let i = 0; i <= 24; i++) { const x = -3 + i / 4; bp += (i ? 'L' : 'M') + (322 + x * 8).toFixed(1) + ',' + (76 - 24 * Math.exp(-x * x / 2)).toFixed(1); }
      svg('path', { d: bp, cls: 'f-none', style: 'stroke:var(--c-im);stroke-width:2' }, g);
      label(fig, 352, 62, 'SIGReg', { cls: 'mono l', style: { color: 'var(--c-im)' } });
      // frames
      const mk = (x, y) => { const w = U.html('div', { cls: 'cvpanel' }, fig); Object.assign(w.style, { left: x + 'px', top: y + 'px', width: '110px', height: '110px', overflow: 'hidden' }); const cv = P.canvas(w, 0, 0, 110, 110); return cv; };
      cvA = mk(20, 60); cvB = mk(20, 330);
      label(fig, 75, 192, 'o_t', { tex: true }); label(fig, 75, 462, 'o_{t+1}', { tex: true });
      // latent panel
      svg('rect', { x: PAN.x, y: PAN.y, width: PAN.w, height: PAN.h, rx: 18, cls: 'panel' }, g);
      label(fig, PAN.x + PAN.w / 2, 16, 'latent space (schematic)', { cls: 'mono' });
      const cp = svg('clipPath', { id: 'lewm-clip' }, svg('defs', {}, g));
      svg('rect', { x: PAN.x + 2, y: PAN.y + 2, width: PAN.w - 4, height: PAN.h - 4, rx: 16 }, cp);
      const pg = svg('g', { 'data-step': 1, 'clip-path': 'url(#lewm-clip)' }, g);
      for (let j = 0; j < 24; j++) fan.push(svg('polyline', { cls: 'f-none', style: 'stroke:var(--ink-3);stroke-width:1.2;opacity:.45' }, pg));
      elite = svg('polyline', { cls: 'f-none', style: 'stroke:var(--acc);stroke-width:3;stroke-linejoin:round;stroke-linecap:round' }, pg);
      label(fig, PAN.x + 20, PAN.y + PAN.h - 22, 'planning: CEM toward the goal', { cls: 'mono l c-acc', step: 1, style: { translate: '0 -50%' } });
      trail = svg('polyline', { cls: 'f-none', style: 'stroke:var(--v1);stroke-width:2.5;opacity:.55;stroke-linecap:round' }, g);
      goalS = svg('path', { d: 'M0,-11 L3,-3.5 L11,-3.5 L4.5,1.5 L7,9.5 L0,4.5 L-7,9.5 L-4.5,1.5 L-11,-3.5 L-3,-3.5 Z', cls: 'f-pos' }, g);
      nextD = svg('circle', { r: 9, cls: 'f-none', style: 'stroke:var(--pos);stroke-width:2.5' }, g);
      for (let i = 0; i < 18; i++) steps.push(svg('circle', { r: 3.2, cls: 'f-v1', style: 'opacity:0' }, g));   // one dot per time step
      predD = svg('circle', { r: 9, cls: 'f-none', style: 'stroke:var(--acc);stroke-width:2.5;stroke-dasharray:4 3' }, g);
      curD = svg('circle', { r: 7.5, cls: 'f-v1' }, g);
      curL = label(fig, 0, 0, 'z_t', { tex: true, cls: 'c-v1 l', style: { fontSize: '19px' } });
      predL = label(fig, 0, 0, '\\hat z_{t+1}', { tex: true, cls: 'c-acc r', style: { fontSize: '19px' } });
      // fit the latent trajectory into the panel
      const Z = []; for (let i = 0; i <= 200; i++) Z.push(lat(state(i / 20)));
      const xs = Z.map(p => p[0]), ys = Z.map(p => p[1]), x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const k = Math.min((PAN.w - 90) / (x1 - x0), (PAN.h - 170) / (y1 - y0));
      fit = { k, ox: PAN.x + PAN.w / 2 - (x0 + x1) / 2 * k, oy: PAN.y + PAN.h / 2 - 10 + (y0 + y1) / 2 * k };
      const gz = toPan(lat({ pose: GOAL, ag: state(8.6).ag })); goalS.setAttribute('transform', `translate(${gz[0].toFixed(1)} ${gz[1].toFixed(1)})`);
      label(fig, gz[0], gz[1] - 26, 'goal', { cls: 'mono c-pos' });
      label(fig, 500, 536, '\\Lc=\\big\\|\\cacc{\\hat z_{t+1}}-\\cpos{z_{t+1}}\\big\\|_2^2+\\lambda\\,\\mathrm{SIGReg}(Z)', { tex: true, cls: 'eqlbl', style: { fontSize: '25px' } });
    },
    enter() { t0 = performance.now(); lastPlan = -1e9; },
    step(s, n) { stepN = n; },
    frame(t) {
      flows.forEach(f => f.tick(t));
      const tau = ((t - t0) / 1000) % PER, s0 = state(tau), s1 = state(Math.min(PER - .01, tau + DT));
      drawEnv(cvA, s0); drawEnv(cvB, s1);
      const z0 = toPan(lat(s0)), z1 = toPan(lat(s1));
      const hist = []; for (let x = 0; x <= tau + 1e-6; x += .1) hist.push(toPan(lat(state(x))));
      hist.push(z0); trail.setAttribute('points', poly(hist));
      at(curD, { cx: z0[0], cy: z0[1] }); at(nextD, { cx: z1[0], cy: z1[1] });
      const e = 7 + 2 * Math.sin(t / 700), pz = [z1[0] + e * Math.cos(t / 900), z1[1] + e * Math.sin(t / 900)]; at(predD, { cx: pz[0], cy: pz[1] });
      steps.forEach((d, i) => { const x = i * DT, on = x < tau - .05; if (on) { const q = toPan(lat(state(x))); at(d, { cx: q[0], cy: q[1] }); } d.style.opacity = on ? .5 : 0; });
      const lo = (1 - U.smooth(6.2, 7.2, tau)).toFixed(2);                      // near the goal the labels step aside
      Object.assign(curL.style, { left: (z0[0] + 16) + 'px', top: (z0[1] + 16) + 'px', opacity: lo });
      Object.assign(predL.style, { left: (pz[0] - 14) + 'px', top: (pz[1] - 18) + 'px', opacity: lo });
      if (stepN >= 1) {
        const zg = toPan(lat({ pose: GOAL, ag: state(8.6).ag }));
        if (t - lastPlan > 1000) { lastPlan = t; cem = planCEM(z0, zg); }
        const itn = Math.min(cem.length - 1, Math.floor((t - lastPlan) / 190)), R = cem[itn];
        R.smp.forEach((sm, j) => { fan[j].setAttribute('points', poly(sm.tr)); fan[j].style.opacity = j < 5 ? .85 : .32; fan[j].style.stroke = j < 5 ? 'var(--acc)' : 'var(--ink-3)'; });
        elite.setAttribute('points', poly(R.mean));
      }
    },
  };
})());
})();
