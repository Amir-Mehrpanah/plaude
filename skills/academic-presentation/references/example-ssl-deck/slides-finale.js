/* ==========================================================================
   slides-finale.js — summary (two live 3-D scenes) and the closing shadow sculpture (WebGL)
   ========================================================================== */
(() => {
'use strict';
const css = U.css, { svg, label } = U;
const at = (el, o) => { for (const k in o) el.setAttribute(k, typeof o[k] === "number" ? o[k].toFixed(1) : o[k]); };
const isDark = () => (document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light')) === 'dark';

/* hi-dpi canvas of w×h stage pixels inside `parent`, kept sharp by the engine's resize */
function hiCanvas(parent, w, h, first, webgl) {
  const cv = U.html('canvas', {}, null);
  Object.assign(cv.style, { position: 'absolute', left: '0', top: '0', width: w + 'px', height: h + 'px', pointerEvents: 'none' });
  first ? parent.prepend(cv) : parent.appendChild(cv);
  const o = { cv, ctx: webgl ? null : cv.getContext('2d'), w, h, k: 0, onResize: null,
    resize() { const k = Deck.scale * Math.min(2, window.devicePixelRatio || 1); if (Math.abs(k - o.k) < 1e-3) return; o.k = k; cv.width = Math.round(w * k); cv.height = Math.round(h * k); o.onResize?.(); } };
  Deck.canvases.add(o); o.resize();
  return o;
}
/* soft glowing dot sprite in a colour */
function glowSprite(color, core = 9, halo = isDark() ? .55 : .28) {
  const c = document.createElement('canvas'); c.width = c.height = 64;
  const g = c.getContext('2d'), gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
  gr.addColorStop(0, color); gr.addColorStop(1, 'rgba(0,0,0,0)');
  g.globalAlpha = halo; g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
  g.globalAlpha = 1; g.fillStyle = color; g.beginPath(); g.arc(32, 32, core, 0, 6.2832); g.fill();
  return c;
}
const hex = h => { h = h.replace('#', ''); if (h.length === 3) h = [...h].map(c => c + c).join(''); return [0, 2, 4].map(i => parseInt(h.slice(i, i + 2), 16)); };
const rgb = (a, al = 1) => `rgba(${a[0] | 0},${a[1] | 0},${a[2] | 0},${al})`;
const mixc = (a, b, p) => a.map((v, i) => v + (b[i] - v) * p);

/* ---- small 3-D toolkit: y is up, the camera looks down −z */
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const norm = a => { const l = Math.hypot(a[0], a[1], a[2]) || 1; return [a[0] / l, a[1] / l, a[2] / l]; };
const mv = (M, p) => [M[0] * p[0] + M[1] * p[1] + M[2] * p[2], M[3] * p[0] + M[4] * p[1] + M[5] * p[2], M[6] * p[0] + M[7] * p[1] + M[8] * p[2]];
const camM = (yaw, pitch) => {   // rotate about y by yaw, then about x by pitch (positive pitch = seen from above)
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  return [cy, 0, sy, -sp * -sy, cp, -sp * cy, cp * -sy, sp, cp * cy];
};
const camInv = M => [M[0], M[3], M[6], M[1], M[4], M[7], M[2], M[5], M[8]];
const D3 = 6;
const proj = (q, c, R) => { const s = D3 / (D3 - q[2]); return [c[0] + R * q[0] * s, c[1] - R * q[1] * s, q[2], s]; };
/* eigen-decomposition of a symmetric 3×3 matrix (Jacobi); returns values and column eigenvectors (row-major V) */
function eig3(S) {
  const a = [[S[0], S[1], S[2]], [S[1], S[4], S[5]], [S[2], S[5], S[8]]], v = [[1, 0, 0], [0, 1, 0], [0, 0, 1]];
  for (let sweep = 0; sweep < 8; sweep++) {
    for (const [p, q] of [[0, 1], [0, 2], [1, 2]]) {
      if (Math.abs(a[p][q]) < 1e-12) continue;
      const th = .5 * Math.atan2(2 * a[p][q], a[q][q] - a[p][p]), c = Math.cos(th), s = Math.sin(th);
      for (let k = 0; k < 3; k++) { const x = a[k][p], y = a[k][q]; a[k][p] = c * x - s * y; a[k][q] = s * x + c * y; }
      for (let k = 0; k < 3; k++) { const x = a[p][k], y = a[q][k]; a[p][k] = c * x - s * y; a[q][k] = s * x + c * y; }
      for (let k = 0; k < 3; k++) { const x = v[k][p], y = v[k][q]; v[k][p] = c * x - s * y; v[k][q] = s * x + c * y; }
    }
  }
  return { l: [a[0][0], a[1][1], a[2][2]], V: v };
}
const cov3 = P => {
  const n = P.length, m = [0, 0, 0];
  for (const p of P) { m[0] += p[0]; m[1] += p[1]; m[2] += p[2]; }
  m[0] /= n; m[1] /= n; m[2] /= n;
  const S = [0, 0, 0, 0, 0, 0, 0, 0, 0];
  for (const p of P) { const d = [p[0] - m[0], p[1] - m[1], p[2] - m[2]]; for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) S[i * 3 + j] += d[i] * d[j]; }
  return S.map(x => x / (n - 1));
};
/* unit-sphere graticule as polylines */
const GRAT = (() => {
  const L = [], K = 72;
  for (const lat of [-60, -30, 0, 30, 60]) { const la = lat * Math.PI / 180, l = []; for (let i = 0; i <= K; i++) { const lo = i / K * 2 * Math.PI; l.push([Math.cos(la) * Math.cos(lo), Math.sin(la), Math.cos(la) * Math.sin(lo)]); } L.push(l); }
  for (let m = 0; m < 6; m++) { const lo = m * Math.PI / 6, l = []; for (let i = 0; i <= K; i++) { const la = i / K * 2 * Math.PI; l.push([Math.cos(la) * Math.cos(lo), Math.sin(la), Math.cos(la) * Math.sin(lo)]); } L.push(l); }
  return L;
})();
/* draw polylines (already in camera space) with front/back alpha */
function strokeLines(g, lines, c, R, col, aF, aB, w) {
  g.lineWidth = w; g.strokeStyle = col;
  for (const pass of [0, 1]) {
    g.globalAlpha = pass ? aF : aB; g.beginPath();
    for (const l of lines) {
      let pen = false;
      for (let i = 0; i < l.length; i++) {
        const q = l[i], front = q[2] >= -0.02;
        if (front === !!pass) { const p = proj(q, c, R); pen ? g.lineTo(p[0], p[1]) : g.moveTo(p[0], p[1]); pen = true; } else pen = false;
      }
    }
    g.stroke();
  }
  g.globalAlpha = 1;
}

/* ------------------------------------------------------------- summary -- */
/* Left, information maximization: a cloud of projections in 3-D with its live covariance ellipsoid and 3×3
   covariance. Each cycle it is crushed to a point (collapse), grows into a line and a plane (dimensional
   collapse), then is whitened back to a round ball (the whitening matrix is computed from the points).
   Right, contrastive: 28 images × 2 views on the unit sphere. They collapse to one point, then InfoNCE
   gradient descent (computed live, τ = 0.2) bursts them apart until pairs sit together and images spread
   evenly. Centre: the puffin keeps sending augmented views to both; each view that lands on the right
   displaces one view of an image and the loss pulls it back. Both globes can be dragged. */
Deck.register('takeaways', (() => {
  const FW = 1408, FH = 600, GL = [300, 258], GR = [1108, 258], S = [704, 222], RG = 168, PER = 16, NP = 28, TAU = .2;
  const r = U.rng(17);
  // --- InfoMax keyframes (all from the same standard-normal points, truncated at 2.4σ)
  const NC = 340, raw = [];
  while (raw.length < NC) { const p = [U.gauss(r), U.gauss(r), U.gauss(r)]; if (dot(p, p) < 2.4 * 2.4) raw.push(p); }
  const rot = (() => {   // orthonormal frame, chosen so that (with the left camera's turn) the line shows diagonally and the plane face-on
    const d3 = norm([-.233, .962, -.143]), w = [-.637, -.262, -.725], k = dot(w, d3), d1 = norm([w[0] - k * d3[0], w[1] - k * d3[1], w[2] - k * d3[2]]);
    const d2 = [d3[1] * d1[2] - d3[2] * d1[1], d3[2] * d1[0] - d3[0] * d1[2], d3[0] * d1[1] - d3[1] * d1[0]];
    return [d1[0], d2[0], d3[0], d1[1], d2[1], d3[1], d1[2], d2[2], d3[2]];
  })();
  const shape = (s1, s2, s3) => raw.map(p => mv(rot, [p[0] * s1, p[1] * s2, p[2] * s3]));
  const Kneedle = shape(1.25, .04, .04), Kplane = shape(1.15, .8, .04);
  const Kball = (() => {   // ZCA-whiten the plane: W = V Λ^{-1/2} Vᵀ from its sample covariance
    const { l, V } = eig3(cov3(Kplane)), W = [0, 0, 0, 0, 0, 0, 0, 0, 0];
    for (let i = 0; i < 3; i++) for (let j = 0; j < 3; j++) for (let k = 0; k < 3; k++) W[i * 3 + j] += V[i][k] * V[j][k] / Math.sqrt(l[k]);
    return Kplane.map(p => mv(W, p));
  })();
  const Kpoint = raw.map(p => [p[0] * .012, p[1] * .012, p[2] * .012]);
  const cloud = raw.map((_, i) => ({ c: i % 4 ? 0 : 1, ph: r() * 6.28 }));
  let X = Kball.map(p => p.slice());
  // --- contrastive: 2·NP unit vectors, pre-trained to a spread state
  const pos = i => (i < NP ? i + NP : i - NP);
  let Z = Array.from({ length: 2 * NP }, () => norm([U.gauss(r), U.gauss(r), U.gauss(r)]));
  const nceStep = (lr) => {
    const n = Z.length, G = Z.map(() => [0, 0, 0]), e = new Float64Array(n);
    for (let a = 0; a < n; a++) {
      let m = -1e9;
      for (let k = 0; k < n; k++) if (k !== a) { e[k] = dot(Z[a], Z[k]) / TAU; if (e[k] > m) m = e[k]; }
      let sum = 0; for (let k = 0; k < n; k++) if (k !== a) { e[k] = Math.exp(e[k] - m); sum += e[k]; }
      const pa = pos(a), ga = G[a], za = Z[a];
      for (let k = 0; k < n; k++) {
        if (k === a) continue;
        const w = (e[k] / sum - (k === pa ? 1 : 0)) / TAU, zk = Z[k], gk = G[k];
        ga[0] += w * zk[0]; ga[1] += w * zk[1]; ga[2] += w * zk[2];
        gk[0] += w * za[0]; gk[1] += w * za[1]; gk[2] += w * za[2];
      }
    }
    for (let i = 0; i < n; i++) {
      const z = Z[i], gi = G[i], rd = dot(gi, z), t = [gi[0] - rd * z[0], gi[1] - rd * z[1], gi[2] - rd * z[2]];
      const gn = Math.hypot(t[0], t[1], t[2]), sc = gn > 6 ? 6 / gn : 1;
      Z[i] = norm([z[0] - lr * sc * t[0], z[1] - lr * sc * t[1], z[2] - lr * sc * t[2]]);
    }
  };
  for (let i = 0; i < 400; i++) nceStep(.02);
  let Zfrom = null, cpt = null;
  // --- state
  let C, TR, img = null, variants = [], views = [], flashes = [], waves = [], t0 = 0, lastSpawn = 0, side = 0, cyc = -1, fired = {};
  let P = null, PV = -1, drag = null, cam = [{ yaw: 0, pitch: 0, vy: 0, vp: 0 }, { yaw: 0, pitch: 0, vy: 0, vp: 0 }];
  const pal = () => {
    if (PV === Deck.themeV && P) return P;
    PV = Deck.themeV;
    const im = hex(css('--c-im')), con = hex(css('--c-con')), cls = ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl'].map(v => css(v));
    P = { im, con, imS: glowSprite(css('--c-im')), accS: glowSprite(css('--acc')), clsS: cls.map(c => glowSprite(c)), clsS2: cls.map(c => glowSprite(c, 6)), cls: cls.map(hex),
      rep: css('--rep'), hl: css('--hl'), ink3: css('--ink-3'), line: css('--line'), card: css('--card'), ink: css('--ink'), ink2: css('--ink-2'),
      hmP: hex(css('--hm-pos')), hmN: hex(css('--hm-neg')), hmM: hex(css('--hm-mid')) };
    return P;
  };
  const makeVariants = () => {
    for (let i = 0; i < 16; i++) {
      const c = document.createElement('canvas'); c.width = c.height = 128; const g = c.getContext('2d');
      g.beginPath(); g.roundRect ? g.roundRect(0, 0, 128, 128, 22) : g.rect(0, 0, 128, 128); g.clip();
      const sc = .5 + r() * .5, sw = img.width * sc, sx = r() * (img.width - sw), sy = r() * (img.height - sw);
      g.filter = `hue-rotate(${((r() - .5) * 160) | 0}deg) saturate(${(.5 + r() * 1.3).toFixed(2)}) brightness(${(.8 + r() * .4).toFixed(2)}) grayscale(${r() < .2 ? 1 : 0}) blur(${r() < .25 ? 1.5 : 0}px)`;
      if (r() < .5) { g.translate(128, 0); g.scale(-1, 1); }
      g.drawImage(img, sx, sy, sw, sw, 0, 0, 128, 128);
      variants.push(c);
    }
  };
  const lerp3 = (a, b, e) => [a[0] + (b[0] - a[0]) * e, a[1] + (b[1] - a[1]) * e, a[2] + (b[2] - a[2]) * e];
  const spring = q => 1 + 2.2 * Math.pow(q - 1, 3) + 1.2 * Math.pow(q - 1, 2);   // eases in with a small overshoot
  const toFig = e => { const rc = Deck.stage.getBoundingClientRect(), k = rc.width / 1600; return [(e.clientX - rc.left) / k - 96, (e.clientY - rc.top) / k - 226]; };
  return {
    init(s) {
      const fig = s.querySelector('.sumfig');
      TR = hiCanvas(fig, FW, FH); TR.cv.style.display = 'none';     // trail buffer for the right globe
      C = hiCanvas(fig, FW, FH);
      img = new Image(); img.onload = makeVariants; img.src = IMG.puffin;
      [[GL[0], '--c-im', 'InfoMax', ' decorrelates features'], [S[0], '--pos', 'Both', ' rely on transformations'], [GR[0], '--c-con', 'Contrastive', ' repels negatives']]
        .forEach(([x, c, a, b], i) => { const l = U.label(fig, x, 556, `<span>${a}</span>${b}`, { cls: 'scap' }); l.style.setProperty('--c', `var(${c})`); l.style.setProperty('--i', i); });
      // drag either globe to turn it; a drag does not advance the slide
      let moved = 0;
      s.addEventListener('pointerdown', e => {
        const [x, y] = toFig(e), j = Math.hypot(x - GL[0], y - GL[1]) < RG * 1.3 ? 0 : Math.hypot(x - GR[0], y - GR[1]) < RG * 1.3 ? 1 : -1;
        if (j < 0) return; drag = { j, x, y }; moved = 0;
      });
      addEventListener('pointermove', e => {
        if (!drag) return; const [x, y] = toFig(e), c = cam[drag.j];
        const dx = (x - drag.x) / 160, dy = (y - drag.y) / 160; moved += Math.abs(x - drag.x) + Math.abs(y - drag.y);
        c.yaw += dx; c.pitch = U.clamp(c.pitch + dy, -1.1, 1.1); c.vy = dx; c.vp = dy; drag.x = x; drag.y = y;
      });
      addEventListener('pointerup', () => { drag = null; });
      s.addEventListener('click', e => { if (moved > 6) { e.stopPropagation(); moved = 0; } }, true);
    },
    enter() { t0 = performance.now(); cyc = -1; views = []; flashes = []; waves = []; },
    frame(t, dt) {
      if (!C.k) return;
      const pl = pal(), g = C.ctx, tg = TR.ctx, k = C.k, T = t / 1000, el = (t - t0) / 1000, u = el % PER, cycle = Math.floor(el / PER), dark = isDark();
      const fdt = Math.min(dt, 34) / 16.7;
      if (cycle !== cyc) { cyc = cycle; fired = {}; }
      const fire = (key, fn) => { if (!fired[key]) { fired[key] = 1; fn(); } };
      // cameras: slow turn plus whatever the user added (with inertia)
      cam.forEach(c => { if (!drag) { c.yaw += c.vy * .92; c.pitch = U.clamp(c.pitch + c.vp * .92, -1.1, 1.1); c.vy *= .92; c.vp *= .92; } });
      const ML = camM(cam[0].yaw + 2 * Math.PI * u / PER, .42 + cam[0].pitch), MR = camM(cam[1].yaw - T * .13, .36 + cam[1].pitch);   // left: one turn per cycle
      // ---------------- timeline
      // 0–1.4 healthy · 1.4–2.6 collapse · 2.6–3.6 collapsed · 3.6–4.8 line · 4.8–6.0 plane · 6.0–7.6 whitened · then hold
      let A, B, e, tag = '', tagC = pl.rep;
      if (u < 1.4) { A = Kball; B = Kball; e = 0; }
      else if (u < 2.6) { A = Kball; B = Kpoint; e = U.ease((u - 1.4) / 1.2); }
      else if (u < 3.6) { A = Kpoint; B = Kpoint; e = 0; tag = 'collapse'; }
      else if (u < 4.8) { A = Kpoint; B = Kneedle; e = spring((u - 3.6) / 1.2); tag = 'dimensional collapse'; tagC = pl.hl; }
      else if (u < 6.0) { A = Kneedle; B = Kplane; e = spring((u - 4.8) / 1.2); tag = 'dimensional collapse'; tagC = pl.hl; }
      else if (u < 7.6) { A = Kplane; B = Kball; e = spring((u - 6.0) / 1.6); tag = u < 7.2 ? 'whitening' : ''; tagC = css('--c-im'); }
      else { A = Kball; B = Kball; e = 0; }
      for (let i = 0; i < NC; i++) {
        const a = A[i], b = B[i], c = cloud[i], w = .035;
        X[i] = [a[0] + (b[0] - a[0]) * e + w * Math.sin(T * 1.3 + c.ph), a[1] + (b[1] - a[1]) * e + w * Math.cos(T * 1.1 + c.ph), a[2] + (b[2] - a[2]) * e + w * Math.sin(T * .9 + c.ph * 2)];
      }
      if (u >= 2.6) fire('col', () => { flashes.push({ x: GL[0], y: GL[1], t, R: 230, c: rgb(pl.im), w: 3 }); });
      if (u >= 7.0) fire('snap', () => flashes.push({ x: GL[0], y: GL[1], t, R: 220, c: rgb(pl.im), w: 4 }));
      // contrastive
      let rTag = '';
      if (u >= 1.4 && u < 3.6 && !Zfrom) { Zfrom = Z.map(z => z.slice()); cpt = norm(mv(camInv(MR), [.25, .3, .92])); }   // collapse point, facing the viewer
      if (u >= 1.4 && u < 2.6) {
        const q = U.ease((u - 1.4) / 1.2);
        Z = Zfrom.map(z => norm(lerp3(z, cpt, q)));
      } else if (u >= 2.6 && u < 3.6) {
        rTag = 'collapse';
        fire('rcol', () => { Z = Z.map(() => norm([cpt[0] + .02 * U.gauss(r), cpt[1] + .02 * U.gauss(r), cpt[2] + .02 * U.gauss(r)])); waves.push({ c: cpt, t }); });
      } else {
        Zfrom = null;
        const steps = u < 6 ? 2 : 1;
        for (let i = 0; i < steps; i++) nceStep((u < 6 ? .012 : .008) * fdt);
      }
      // ---------------- spawn augmented views from the centre
      if (variants.length && t - lastSpawn > 520) {
        lastSpawn = t; side = 1 - side;
        views.push({ v: variants[(r() * variants.length) | 0], t, side, j: side ? (r() * 2 * NP) | 0 : (r() * NC) | 0, bend: (r() < .5 ? -1 : 1) * (70 + r() * 90), spin: (r() - .5) * 1.2, from: [S[0] + (r() - .5) * 30, S[1] + (r() - .5) * 30] });
      }
      // ---------------- draw
      g.setTransform(k, 0, 0, k, 0, 0); g.clearRect(0, 0, FW, FH); g.globalCompositeOperation = 'source-over';
      // soft section-coloured halos
      const disc = (c, x, y, R, a) => { const gr = g.createRadialGradient(x, y, 0, x, y, R); gr.addColorStop(0, rgb(c, a)); gr.addColorStop(1, rgb(c, 0)); g.fillStyle = gr; g.beginPath(); g.arc(x, y, R, 0, 6.2832); g.fill(); };
      disc(pl.im, GL[0], GL[1], 260, dark ? .13 : .08); disc(pl.con, GR[0], GR[1], 260, dark ? .12 : .07);
      // ===== left: covariance ellipsoid + cloud
      const LS = 1 / 2.2, Sg = cov3(X), { l: lam, V } = eig3(Sg);      // the whitened ball (2.2σ) has unit radius on screen
      const toL = p => { const q = mv(ML, p); return [q[0] * LS, q[1] * LS, q[2] * LS]; };
      const E = [0, 1, 2].map(i => Math.sqrt(Math.max(1e-6, lam[i])) * 2.2);
      const ell = GRAT.map(line => line.map(p => toL([0, 1, 2].map(i => V[i][0] * E[0] * p[0] + V[i][1] * E[1] * p[1] + V[i][2] * E[2] * p[2]))));
      const ellOn = U.clamp(Math.max(...E) * 2);
      strokeLines(g, ell, GL, RG, rgb(pl.im), .34 * ellOn, .1 * ellOn, 1.3);
      // principal axes
      g.lineWidth = 2; g.strokeStyle = rgb(pl.im);
      for (let a = 0; a < 3; a++) {
        const ax = [V[0][a] * E[a], V[1][a] * E[a], V[2][a] * E[a]], p0 = proj(toL(ax), GL, RG), p1 = proj(toL(ax.map(x => -x)), GL, RG);
        g.globalAlpha = .55 * ellOn; g.beginPath(); g.moveTo(p0[0], p0[1]); g.lineTo(p1[0], p1[1]); g.stroke();
      }
      g.globalAlpha = 1;
      const pts = X.map((p, i) => { const q = toL(p), pr = proj(q, GL, RG); return { x: pr[0], y: pr[1], z: q[2], s: pr[3], i }; }).sort((a, b) => a.z - b.z);
      if (dark) g.globalCompositeOperation = 'lighter';
      for (const p of pts) {
        const d = U.clamp((p.z + 1.1) / 2.2), sz = (11 + 7 * d) * p.s;
        g.globalAlpha = .45 + .55 * d; g.drawImage(cloud[p.i].c ? pl.accS : pl.imS, p.x - sz / 2, p.y - sz / 2, sz, sz);
      }
      g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
      // ===== right: unit sphere, trails, pairs, points
      const grat = GRAT.map(line => line.map(p => mv(MR, p)));
      strokeLines(g, grat, GR, RG, rgb(pl.con), .22, .07, 1.2);
      g.strokeStyle = pl.line; g.lineWidth = 1.5; g.globalAlpha = .9; g.beginPath(); g.arc(GR[0], GR[1], RG * D3 / Math.sqrt(D3 * D3 - 1), 0, 6.2832); g.stroke(); g.globalAlpha = 1;
      const ZP = Z.map((z, i) => { const q = mv(MR, z), pr = proj(q, GR, RG); return { x: pr[0], y: pr[1], z: q[2], s: pr[3], i }; });
      // trails on a fading buffer (light painting while the points burst apart)
      tg.setTransform(k, 0, 0, k, 0, 0);
      tg.globalCompositeOperation = 'destination-out'; tg.fillStyle = 'rgba(0,0,0,.13)'; tg.fillRect(GR[0] - 240, GR[1] - 240, 480, 480);
      tg.globalCompositeOperation = 'source-over';
      for (const p of ZP) { tg.fillStyle = rgb(pl.cls[(p.i % NP) % 6], .75); tg.beginPath(); tg.arc(p.x, p.y, 2.4 * p.s, 0, 6.2832); tg.fill(); }
      g.setTransform(1, 0, 0, 1, 0, 0); g.globalAlpha = .8; g.drawImage(TR.cv, 0, 0); g.globalAlpha = 1; g.setTransform(k, 0, 0, k, 0, 0);
      // shock waves running over the sphere from the collapse point
      waves = waves.filter(w => {
        const q = Math.max(0, (t - w.t) / 1300); if (q >= 1) return false;
        const a = U.easeOut(q) * 1.9, c = w.c, uu = norm(Math.abs(c[1]) < .9 ? [-c[2], 0, c[0]] : [1, 0, 0]), vv = [c[1] * uu[2] - c[2] * uu[1], c[2] * uu[0] - c[0] * uu[2], c[0] * uu[1] - c[1] * uu[0]];
        const ring = Array.from({ length: 73 }, (_, i) => { const b = i / 72 * 6.2832; return mv(MR, [0, 1, 2].map(d => Math.cos(a) * c[d] + Math.sin(a) * (Math.cos(b) * uu[d] + Math.sin(b) * vv[d]))); });
        strokeLines(g, [ring], GR, RG, rgb(pl.con), .9 * (1 - q), .3 * (1 - q), 3 * (1 - q) + .6);
        return true;
      });
      // pair chords
      g.lineWidth = 1.6;
      for (let i = 0; i < NP; i++) { const a = ZP[i], b = ZP[i + NP]; g.strokeStyle = rgb(pl.cls[i % 6]); g.globalAlpha = .28 + .3 * U.clamp((a.z + b.z + 2) / 4); g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(b.x, b.y); g.stroke(); }
      g.globalAlpha = 1;
      if (dark) g.globalCompositeOperation = 'lighter';
      for (const p of ZP.slice().sort((a, b) => a.z - b.z)) {
        const d = (p.z + 1) / 2, sz = (p.i < NP ? 21 : 17) * p.s * (.7 + .3 * d);
        g.globalAlpha = .3 + .7 * d; g.drawImage((p.i < NP ? pl.clsS : pl.clsS2)[(p.i % NP) % 6], p.x - sz / 2, p.y - sz / 2, sz, sz);
      }
      g.globalAlpha = 1; g.globalCompositeOperation = 'source-over';
      // transient tags under the globes
      const tagAt = (x, txt, col, a) => {
        if (!txt || a <= 0) return;
        g.font = '600 13px ' + css('--mono'); g.textAlign = 'center'; g.textBaseline = 'middle';
        if (g.letterSpacing !== undefined) g.letterSpacing = '2px';
        g.globalAlpha = a; g.fillStyle = col; g.fillText(txt.toUpperCase(), x, GL[1] + RG + 52); g.globalAlpha = 1;
        if (g.letterSpacing !== undefined) g.letterSpacing = '0px';
      };
      const tA = q => U.clamp(q * 4) * U.clamp((1 - q) * 4);
      if (tag === 'collapse') tagAt(GL[0], tag, tagC, tA((u - 2.6) / 1));
      else if (tag === 'dimensional collapse') tagAt(GL[0], tag, tagC, tA((u - 3.6) / 2.4));
      else if (tag === 'whitening') tagAt(GL[0], tag, tagC, tA((u - 6.0) / 1.2));
      if (rTag) tagAt(GR[0], rTag, pl.rep, tA((u - 2.6) / 1));
      else if (u >= 3.6 && u < 5.6) tagAt(GR[0], 'repel negatives', css('--c-con'), tA((u - 3.6) / 2));
      // ===== centre: the puffin, breathing, with views flying out to both sides
      if (img && img.complete) {
        const b = 1 + .025 * Math.sin(T * 2.2), w = 150 * b, x = S[0] - w / 2, y = S[1] - w / 2;
        g.save(); g.shadowColor = dark ? 'rgba(0,0,0,.5)' : 'rgba(30,30,40,.22)'; g.shadowBlur = 30; g.shadowOffsetY = 10;
        g.beginPath(); g.roundRect ? g.roundRect(x, y, w, w, 24) : g.rect(x, y, w, w); g.fillStyle = pl.card; g.fill(); g.restore();
        g.save(); g.beginPath(); g.roundRect ? g.roundRect(x + 6, y + 6, w - 12, w - 12, 19) : g.rect(x + 6, y + 6, w - 12, w - 12); g.clip();
        g.drawImage(img, x + 6, y + 6, w - 12, w - 12); g.restore();
      }
      views = views.filter(v => {
        const q = Math.max(0, (t - v.t) / 1350);
        const tgt = v.side ? ZP[v.j] : (() => { const pr = proj(toL(X[v.j]), GL, RG); return { x: pr[0], y: pr[1] }; })();
        if (q >= 1) {
          flashes.push({ x: tgt.x, y: tgt.y, t, R: 40, c: v.side ? rgb(pl.con) : rgb(pl.im), w: 2.5 });
          if (v.side && u > 7) {   // a new view of image j lands: displace it, the loss pulls it back to its partner
            const z = Z[v.j], tng = norm([U.gauss(r), U.gauss(r), U.gauss(r)]), d = dot(tng, z), tt = norm([tng[0] - d * z[0], tng[1] - d * z[1], tng[2] - d * z[2]]);
            Z[v.j] = norm([z[0] + .55 * tt[0], z[1] + .55 * tt[1], z[2] + .55 * tt[2]]);
          }
          return false;
        }
        const e2 = U.ease(q), mx = (v.from[0] + tgt.x) / 2, my = (v.from[1] + tgt.y) / 2 + v.bend;
        const x = (1 - e2) * (1 - e2) * v.from[0] + 2 * (1 - e2) * e2 * mx + e2 * e2 * tgt.x, y = (1 - e2) * (1 - e2) * v.from[1] + 2 * (1 - e2) * e2 * my + e2 * e2 * tgt.y;
        const sz = U.lerp(58, 9, Math.pow(e2, 1.2));
        g.save(); g.translate(x, y); g.rotate(v.spin * e2); g.scale(Math.cos(q * Math.PI * 1.5) * .3 + .7, 1);
        g.globalAlpha = q < .08 ? q / .08 : q > .85 ? (1 - q) / .15 : 1;
        g.drawImage(v.v, -sz / 2, -sz / 2, sz, sz); g.restore(); g.globalAlpha = 1;
        return true;
      });
      flashes = flashes.filter(f => {
        const q = Math.max(0, (t - f.t) / (f.R > 100 ? 1000 : 600)); if (q >= 1) return false;
        g.strokeStyle = f.c; g.globalAlpha = (1 - q) * .8; g.lineWidth = f.w * (1 - q) + .5;
        g.beginPath(); g.arc(f.x, f.y, f.R * U.easeOut(q), 0, 6.2832); g.stroke(); g.globalAlpha = 1;
        return true;
      });
    },
  };
})());

/* ------------------------------------------------------- point layer (WebGL) -- */
/* N soft round points on a full-stage canvas: WebGL with additive glow in the dark theme, a 2-D fallback that
   draws every 5th point. Fill `data` with [x, y, size, r, g, b, alpha] per point (stage pixels, colours 0–1). */
function pointLayer(slide, N) {
  const W = 1600, H = 900, data = new Float32Array(N * 7);
  let C = hiCanvas(slide, W, H, true, true), gl = null, prog, buf, ctx2 = null, loc = {};
  const VS = `attribute vec2 a_p; attribute float a_s; attribute vec4 a_c; uniform vec2 u_r; uniform float u_k; varying vec4 v_c;
    void main(){ vec2 c = a_p / u_r * 2.0 - 1.0; gl_Position = vec4(c.x, -c.y, 0.0, 1.0); gl_PointSize = a_s * u_k; v_c = a_c; }`;
  const FS = `precision mediump float; varying vec4 v_c; uniform float u_g;
    void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
      float core = 1.0 - smoothstep(0.38, 0.62, r); float halo = exp(-r * r * 4.0) * u_g;
      float a = clamp(core + halo, 0.0, 1.0) * v_c.a; gl_FragColor = vec4(v_c.rgb * a, a); }`;
  try {
    const g = C.cv.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: false });
    if (g) {
      const sh = (type, src) => { const s = g.createShader(type); g.shaderSource(s, src); g.compileShader(s); if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s)); return s; };
      prog = g.createProgram(); g.attachShader(prog, sh(g.VERTEX_SHADER, VS)); g.attachShader(prog, sh(g.FRAGMENT_SHADER, FS)); g.linkProgram(prog); g.useProgram(prog);
      buf = g.createBuffer(); g.bindBuffer(g.ARRAY_BUFFER, buf); g.bufferData(g.ARRAY_BUFFER, data.byteLength, g.DYNAMIC_DRAW);
      const at = (n, sz, off) => { const l = g.getAttribLocation(prog, n); g.enableVertexAttribArray(l); g.vertexAttribPointer(l, sz, g.FLOAT, false, 28, off); };
      at('a_p', 2, 0); at('a_s', 1, 8); at('a_c', 4, 12);
      loc = { r: g.getUniformLocation(prog, 'u_r'), k: g.getUniformLocation(prog, 'u_k'), g: g.getUniformLocation(prog, 'u_g') };
      g.enable(g.BLEND); gl = g;
    }
  } catch (e) { console.warn('WebGL unavailable', e); gl = null; }
  if (!gl) { C.cv.remove(); Deck.canvases.delete(C); C = hiCanvas(slide, W, H, true); ctx2 = C.ctx; }
  return {
    data, get k() { return C.k; },
    draw(n, dark) {
      if (gl) {
        const g = gl; g.viewport(0, 0, C.cv.width, C.cv.height); g.clearColor(0, 0, 0, 0); g.clear(g.COLOR_BUFFER_BIT);
        g.useProgram(prog); g.bindBuffer(g.ARRAY_BUFFER, buf); g.bufferSubData(g.ARRAY_BUFFER, 0, data.subarray(0, n * 7));
        g.uniform2f(loc.r, W, H); g.uniform1f(loc.k, C.k); g.uniform1f(loc.g, dark ? .5 : .12);
        dark ? g.blendFunc(g.ONE, g.ONE) : g.blendFunc(g.ONE, g.ONE_MINUS_SRC_ALPHA);
        g.drawArrays(g.POINTS, 0, n);
      } else {
        const g = ctx2; g.setTransform(C.k, 0, 0, C.k, 0, 0); g.clearRect(0, 0, W, H);
        for (let i = 0; i < n; i += 5) { const o = i * 7; g.fillStyle = `rgb(${data[o + 3] * 255 | 0},${data[o + 4] * 255 | 0},${data[o + 5] * 255 | 0})`; g.globalAlpha = data[o + 6]; g.fillRect(data[o] - 2.5, data[o + 1] - 2.5, 5, 5); }
        g.globalAlpha = 1;
      }
    },
  };
}
/* clustered points on a sphere of radius R (K clusters on octahedron directions); returns [x, y, z, k] */
const clusterSphere = (n, R, s, r) => {
  const cen = [[1, .2, 0], [-1, -.2, 0], [.2, 1, 0], [0, -1, .2], [0, .2, 1], [-.2, 0, -1]].map(norm);
  return Array.from({ length: n }, (_, i) => { const k = i % 6, c = cen[k], v = norm([c[0] + s * U.gauss(r), c[1] + s * U.gauss(r), c[2] + s * U.gauss(r)]); return [v[0] * R, -v[1] * R, v[2] * R, k]; });
};
const POINT_COLS = ['--c-con', '--v2', '--hl', '--pos', '--v1', '--acc'];
const mouseOn = (slide, set) => {
  slide.addEventListener('pointermove', e => { const rc = Deck.stage.getBoundingClientRect(), k = rc.width / 1600; set([(e.clientX - rc.left) / k, (e.clientY - rc.top) / k]); });
  slide.addEventListener('pointerleave', () => set(null));
};

/* ---------------------------------------------------------------- title -- */
/* About 7 000 points drift as a shapeless grey cloud, then organise into coloured clusters on a turning sphere,
   hold, and dissolve again (22 s loop). It is the same sphere the closing slide passes through. */
Deck.register('title', (() => {
  const N = 7000, CX = 1200, CY = 440, F = 1500, R = 250, PER = 22, r = U.rng(5);
  let L = null, px, py, vx, vy, cloud, sph, delay, seed, pal = -1, cols = null, grey = null, t0 = 0, mouse = null;
  const colours = () => { cols = POINT_COLS.map(v => hex(css(v)).map(x => x / 255)); grey = hex(css('--ink-3')).map(x => x / 255); pal = Deck.themeV; };
  return {
    init(s) {
      L = pointLayer(s, N);
      px = new Float32Array(N); py = new Float32Array(N); vx = new Float32Array(N); vy = new Float32Array(N); delay = new Float32Array(N); seed = new Float32Array(N);
      cloud = Array.from({ length: N }, () => [U.gauss(r) * 105, U.gauss(r) * 95, U.gauss(r) * 105]);
      sph = clusterSphere(N, R, .2, r);
      for (let i = 0; i < N; i++) { seed[i] = r() * 6.2832; const c = sph[i]; delay[i] = U.clamp((c[0] / R + 1) / 2 + (r() - .5) * .3); }   // sweep left to right
      mouseOn(s, m => { mouse = m; });
      this.enter();
    },
    enter() {
      t0 = performance.now();
      if (!px) return;
      for (let i = 0; i < N; i++) { px[i] = CX + cloud[i][0]; py[i] = CY + cloud[i][1]; vx[i] = vy[i] = 0; }
    },
    frame(t, dt) {
      if (!L || !L.k) return;
      if (pal !== Deck.themeV) colours();
      const T = t / 1000, u = ((t - t0) / 1000) % PER, s = Math.min(dt, 34) / 16.7, dark = isDark(), D = L.data;
      const M = camM(T * .16, .36), damp = Math.pow(.86, s);
      for (let i = 0; i < N; i++) {
        // organisation 0 (cloud) → 1 (clusters on the sphere), staggered across the sphere
        const g0 = U.clamp((u - 1.2 - delay[i] * 2.6) / 2.4), g1 = U.clamp((u - 17.5 - delay[i] * 2.2) / 2.2), e0 = g0 * g0 * (3 - 2 * g0), e1 = g1 * g1 * (3 - 2 * g1);
        const e = e0 * (1 - e1), c = cloud[i], q = sph[i], w = 14 * (1 - e);
        const bx = c[0] + (q[0] - c[0]) * e + w * Math.sin(T * .5 + seed[i]), by = c[1] + (q[1] - c[1]) * e + w * Math.cos(T * .43 + seed[i] * 1.3), bz = c[2] + (q[2] - c[2]) * e;
        const X = M[0] * bx + M[1] * by + M[2] * bz, Y = M[3] * bx + M[4] * by + M[5] * bz, Z = M[6] * bx + M[7] * by + M[8] * bz;
        const sc = F / (F - Z), tx = CX + X * sc, ty = CY + Y * sc;
        let ax = (tx - px[i]) * .05, ay = (ty - py[i]) * .05;
        if (mouse) { const dx = px[i] - mouse[0], dy = py[i] - mouse[1], d2 = dx * dx + dy * dy; if (d2 < 19600) { const d = Math.sqrt(d2) + 1, f = (1 - d / 140) * 3.4; ax += dx / d * f; ay += dy / d * f; } }
        vx[i] = (vx[i] + ax * s) * damp; vy[i] = (vy[i] + ay * s) * damp; px[i] += vx[i] * s; py[i] += vy[i] * s;
        const o = i * 7, cc = cols[q[3]], depth = U.clamp(.3 + (sc - .85) * 2.2, .22, 1);
        D[o] = px[i]; D[o + 1] = py[i]; D[o + 2] = (3.3 + .9 * e) * Math.pow(sc, 1.6);
        D[o + 3] = grey[0] + (cc[0] - grey[0]) * e; D[o + 4] = grey[1] + (cc[1] - grey[1]) * e; D[o + 5] = grey[2] + (cc[2] - grey[2]) * e;
        D[o + 6] = (dark ? .7 : .85) * (.5 + .5 * e) * (e > .5 ? depth : 1 - .4 * (1 - depth));
      }
      L.draw(N, dark);
    },
  };
})());

/* ------------------------------------------------------------ history -- */
/* Results over time, in order of first arXiv appearance. Left: ImageNet linear probe with a ResNet-50 (top-1 dot,
   top-5 ring above it). Right: COCO instance segmentation (mask AP, fine-tuned Mask R-CNN). Methods from this talk
   carry their family's colour, the rest are grey. A time cursor sweeps once from 2018 to 2022 and each result lands
   as the cursor passes its date; the grey line is the best top-1 so far.
   Sources: Uelwer et al. 2025, Tables 4 and 5; WMSE from Ermolov et al. 2021, Table 3 (the survey's 79.0 is ImageNet-100). */
Deck.register('history', (() => {
  const IN = [   // n, first arXiv date (decimal year), top-1, top-5, family (con / im / undefined = not covered today), label offset
    { n: 'CPC', d: 2018.54, t1: 48.7, t5: 73.6, f: 'con', note: 'ResNet-101', o: [14, 0, 'l'] },
    { n: 'CPC v2', d: 2019.38, t1: 63.8, t5: 85.3, f: 'con', o: [-14, 0, 'r'] },
    { n: 'CMC', d: 2019.46, t1: 66.2, t5: 87.0, f: 'con', o: [14, 0, 'l'] },
    { n: 'MoCo', d: 2019.88, t1: 60.6, f: 'con', o: [0, 26, ''] },
    { n: 'SeLa', d: 2019.84, t1: 61.5, t5: 84.0, o: [-12, -12, 'r'] },
    { n: 'PIRL', d: 2019.96, t1: 63.6, o: [12, -10, 'l'] },
    { n: 'SimCLR', d: 2020.12, t1: 69.3, t5: 89.0, f: 'con', o: [-14, 0, 'r'] },
    { n: 'MoCo v2', d: 2020.2, t1: 71.1, t5: 90.1, o: [0, -20, 't2'] },
    { n: 'BYOL', d: 2020.45, t1: 74.3, t5: 91.6, o: [-12, 12, 'r'] },
    { n: 'SwAV', d: 2020.47, t1: 75.3, o: [0, -22, 't2'] },
    { n: 'WMSE', d: 2020.54, t1: 72.6, f: 'im', o: [0, 24, ''] },
    { n: 'SimSiam', d: 2020.88, t1: 71.3, o: [0, -20, ''] },
    { n: 'Barlow Twins', d: 2021.21, t1: 73.2, t5: 91.0, f: 'im', o: [-6, 26, ''] },
    { n: 'DINO', d: 2021.33, t1: 75.3, o: [0, -22, 't2'] },
    { n: 'VICReg', d: 2021.37, t1: 73.2, t5: 91.1, f: 'im', o: [14, 0, 'l'] },
  ];
  const SEG = [  // COCO instance segmentation, mask AP: best values reported in each paper (mixed backbones and schedules)
    { n: 'MoCo', d: 2019.88, v: 36.9, f: 'con', o: [14, 0, 'l'] },
    { n: 'SwAV', d: 2020.47, v: 37.8, o: [0, -22, 't2'] },
    { n: 'SimSiam', d: 2020.88, v: 34.4, o: [0, -20, ''] },
    { n: 'Barlow Twins', d: 2021.21, v: 34.3, f: 'im', o: [0, 26, ''] },
    { n: 'VICReg', d: 2021.37, v: 36.4, f: 'im', o: [14, 0, 'l'] },
    { n: 'EsViT', d: 2021.46, v: 41.6, note: 'Swin-B', o: [-12, 0, 'r'] },
    { n: 'MAE', d: 2021.87, v: 47.2, note: 'ViT-L', o: [-12, 0, 'r'] },
  ];
  const A = { x0: 90, x1: 900, y0: 70, y1: 520, t0: 2018.35, t1: 2021.7, v0: 45, v1: 95 };    // ImageNet panel
  const B = { x0: 1040, x1: 1390, y0: 70, y1: 520, t0: 2019.6, t1: 2022.05, v0: 30, v1: 50 }; // COCO panel
  const X = (P, d) => P.x0 + (d - P.t0) / (P.t1 - P.t0) * (P.x1 - P.x0), Y = (P, v) => P.y1 - (v - P.v0) / (P.v1 - P.v0) * (P.y1 - P.y0);
  const COL = f => f === 'con' ? 'var(--c-con)' : f === 'im' ? 'var(--c-im)' : 'var(--ink-3)';
  const C0 = 2018.2, C1 = 2022.15, SWEEP = 6.5, START = .7;     // calendar span of the sweep, seconds, delay
  let t0 = 0, pts = [], frontier, cur = [], curLbl, axes = [];
  const back = t => { const c = 1.6; return 1 + (c + 1) * Math.pow(t - 1, 3) + c * Math.pow(t - 1, 2); };
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      // axes, grid and ticks
      const panel = (P, ticks, yTicks, title) => {
        const G = svg('g', {}, g); axes.push(G);
        yTicks.forEach(v => { svg('line', { x1: P.x0, x2: P.x1, y1: Y(P, v), y2: Y(P, v), style: 'stroke:var(--line);stroke-width:1' }, G);
          axes.push(label(fig, P.x0 - 12, Y(P, v), String(v), { cls: 'mono r' })); });
        ticks.forEach(y => { const x = X(P, y); svg('line', { x1: x, x2: x, y1: P.y1, y2: P.y1 + 8, style: 'stroke:var(--ink-3);stroke-width:1.5' }, G);
          axes.push(label(fig, x, P.y1 + 26, String(y), { cls: 'mono' })); });
        svg('line', { x1: P.x0, x2: P.x1, y1: P.y1, y2: P.y1, style: 'stroke:var(--ink-3);stroke-width:1.5' }, G);
        axes.push(label(fig, P.x0, P.y0 - 34, title, { cls: 'mono l' }));
      };
      panel(A, [2019, 2020, 2021], [50, 60, 70, 80, 90], 'ImageNet · linear probe · ResNet-50 · accuracy %');
      panel(B, [2020, 2021, 2022], [30, 35, 40, 45, 50], 'COCO instance segmentation · mask AP');
      // supervised ResNet-50 (Table 4)
      [[76.9, 'supervised top-1'], [93.3, 'supervised top-5']].forEach(([v, t], k) => {
        const G = svg('g', {}, g); axes.push(G);
        svg('line', { x1: A.x0, x2: A.x1, y1: Y(A, v), y2: Y(A, v), style: `stroke:var(--ink-2);stroke-width:1.5;stroke-dasharray:3 7;opacity:${k ? .55 : .8}` }, G);
        axes.push(label(fig, A.x0 + 4, Y(A, v) - 14, t, { cls: 'mono l', style: { textTransform: 'none', letterSpacing: '.04em' } }));
      });
      // legend
      const lg = U.html('div', { cls: 'hist-leg abs' }, fig); Object.assign(lg.style, { left: A.x0 + 'px', top: '582px' });
      lg.innerHTML = '<span><i class="dot"></i>top-1</span><span><i class="ring"></i>top-5</span>'
        + '<span style="color:var(--c-con)"><i class="dot" style="background:var(--c-con)"></i>contrastive</span>'
        + '<span style="color:var(--c-im)"><i class="dot" style="background:var(--c-im)"></i>information maximization</span>'
        + '<span><i class="dot" style="background:var(--ink-3);opacity:.55"></i>not covered today</span>';
      axes.push(lg);
      // the best top-1 so far
      frontier = svg('path', { style: 'fill:none;stroke:var(--ink-3);stroke-width:2;stroke-linejoin:round;opacity:.45' }, g);
      // cursor
      [A, B].forEach(P => cur.push(svg('line', { y1: P.y0 - 10, y2: P.y1, style: 'stroke:var(--ink-2);stroke-width:1.5;opacity:0' }, g)));
      curLbl = label(fig, 0, A.y0 - 6, '', { cls: 'mono', style: { opacity: 0, textTransform: 'none' } });
      // points
      const point = (P, m, v, v5) => {
        const talk = !!m.f, col = COL(m.f), x = X(P, m.d), y = Y(P, v), G = svg('g', { style: talk ? '' : 'opacity:.6' }, g);
        const stem = v5 != null ? svg('line', { x1: x, x2: x, y1: y, y2: y, style: `stroke:${col};stroke-width:${talk ? 2.5 : 1.5}` }, G) : null;
        const ring = v5 != null ? svg('circle', { cx: x, cy: y, r: talk ? 6.5 : 5, style: `fill:var(--bg);stroke:${col};stroke-width:${talk ? 2.5 : 1.8}` }, G) : null;
        const dot = svg('circle', { cx: x, cy: y, r: talk ? 8 : 5.5, style: `fill:${col}` }, G);
        const [dx, dy, an] = m.o, txt = m.n + (m.note ? `<span class="hist-note">${m.note}</span>` : '');
        const L = label(fig, x + dx, (an === 't2' ? Y(P, v5 ?? v) : y) + dy, txt, { cls: (an === 'l' ? 'l ' : an === 'r' ? 'r ' : '') + (talk ? 'hist-lb' : 'hist-lb mute'), style: { color: talk ? col : 'var(--ink-3)', opacity: 0 } });
        pts.push({ P, m, x, y, y5: v5 != null ? Y(P, v5) : null, G, stem, ring, dot, L });
      };
      IN.forEach(m => point(A, m, m.t1, m.t5));
      SEG.forEach(m => point(B, m, m.v, null));
    },
    enter() { t0 = performance.now(); },
    frame(t) {
      const el = (t - t0) / 1000, ax = U.ease(U.clamp(el / .7));
      axes.forEach(a => { a.style.opacity = ax.toFixed(3); });
      const u = U.clamp((el - START) / SWEEP), c = C0 + (C1 - C0) * U.ease(u), done = U.clamp((el - START - SWEEP) / .8);
      // the cursor and its date
      [A, B].forEach((P, k) => {
        const on = c >= P.t0 && c <= P.t1, x = X(P, U.clamp(c, P.t0, P.t1));
        at(cur[k], { x1: x, x2: x }); cur[k].style.opacity = (on ? .55 * (1 - done) * ax : 0).toFixed(3);
      });
      const yr = Math.floor(c), mo = Math.min(12, Math.floor((c - yr) * 12) + 1);
      curLbl.textContent = `${yr} · ${String(mo).padStart(2, '0')}`;
      const P0 = c <= A.t1 ? A : B; curLbl.style.left = X(P0, U.clamp(c, P0.t0, P0.t1)) + 'px'; curLbl.style.top = (P0.y0 - 14) + 'px';
      curLbl.style.opacity = (u > 0 ? .9 * (1 - done) : 0).toFixed(3);
      // each result lands as the cursor passes it: the dot pops, the top-5 ring rises out of it, the name fades in
      pts.forEach(p => {
        const a = U.clamp((c - p.m.d) / .22), s = a > 0 ? back(a) : 0, q = U.ease(U.clamp((c - p.m.d - .08) / .4));
        p.dot.setAttribute('r', (s * (p.m.f ? 8 : 5.5)).toFixed(2));
        if (p.ring) { const yy = p.y + (p.y5 - p.y) * q; at(p.ring, { cy: yy }); p.ring.setAttribute('r', (Math.min(1, a * 2) * (p.m.f ? 6.5 : 5)).toFixed(2)); at(p.stem, { y2: yy }); }
        p.L.style.opacity = U.clamp((c - p.m.d - .05) / .25).toFixed(3);
      });
      // the best ImageNet top-1 so far, drawn up to the cursor
      const seen = IN.filter(m => m.d <= c).sort((a, b) => a.d - b.d);
      if (seen.length) {
        let best = -1, d = '';
        seen.forEach((m, i) => { const v = Math.max(best, m.t1); const x = X(A, m.d); d += i ? ` H${x.toFixed(1)} V${Y(A, v).toFixed(1)}` : `M${x.toFixed(1)},${Y(A, v).toFixed(1)}`; best = v; });
        d += ` H${X(A, U.clamp(c, A.t0, A.t1)).toFixed(1)}`;
        frontier.setAttribute('d', d);
      } else frontier.setAttribute('d', '');
    },
  };
})());

/* ------------------------------------------------------------ shadows -- */
/* The closing slide: a shadow sculpture, no text. About 13 000 points float in front of the corner of a room, lit by
   two parallel beams of light. On the left wall their shadow is the puffin (an image); on the back wall it is a speech
   bubble with a question mark cut out of it (language, a question). The points themselves are neither: each one takes
   its height from both shadows at once (the one axis they share, coloured from InfoMax blue to contrastive vermilion),
   its depth from the puffin and its width from the bubble. The five Platonic solids, in the five taxonomy colours,
   circle it on a saddle-shaped orbit that keeps their shadows clear of the two pictures. The beams show in the haze:
   the form and the solids cut dark shafts through them, so one sees every shadow being cast.
   Shadows come from shadow maps (splatted density and the nearest occluder per texel), not from dots on the walls.
   The form assembles out of haze, holds, makes a slow full turn (both shadows melt and resolve again) and loops.
   Touch it and both shadows ripple; drag to turn it; click and it collapses to a point, and so does every shadow. */
Deck.register('end', (() => {
  const W = 1600, H = 900, N = 13000, NR = 300, r = U.rng(31), r2 = U.rng(7), PER = 30;
  const XW = 4.4, ZW = 4.4, HS = 1.05, STR = 1.2;            // walls x = −XW (left) and z = −ZW (back); half height; anamorphic stretch
  const CAM = { az: Math.PI / 4, el: .17, dist: 15, tgt: [-1.1, -.02, -1.25], F: 2450, cx: 800, cy: 446 };
  const SM = 1024, EXT = 3.4, VW = 800, VH = 450, NM = 700;  // shadow map per wall (SM² texels over ±EXT on the wall); light-shaft buffer; dust motes
  const BEAM = [2.9, 2.5, 3.1, 2.5];                          // beam radii on the left and on the back wall (across, up)
  const RO = 2.3;                                             // orbit radius of the solids
  const PUF = { body: [[167,32],[181,31],[194,37],[202,46],[213,53],[225,66],[231,80],[233,92],[221,93],[209,92],[201,93],[206,104],[209,120],[208,140],[203,158],[194,175],[180,191],[166,203],[150,218],[136,224],[118,220],[102,210],[88,204],[68,205],[48,209],[33,212],[41,201],[46,191],[42,181],[53,175],[66,167],[74,150],[86,133],[100,114],[116,98],[133,91],[137,75],[142,57],[150,43],[158,35]],
    legs: [[[159,204],[157,234]], [[127,222],[139,257]]], feet: [[[152,232],[168,230],[203,240],[196,255],[170,258]], [[132,254],[146,256],[182,273],[176,281],[150,274]]], box: [33, 31, 233, 281] };
  /* each shape → for every row, the sorted list of inked columns (as fractions of the shape's width) */
  const rows = (draw, w, h) => {
    const c = document.createElement('canvas'); c.width = w; c.height = h; const g = c.getContext('2d'); g.fillStyle = '#000'; draw(g);
    const d = g.getImageData(0, 0, w, h).data, R = Array.from({ length: h }, () => []);
    for (let y = 0; y < h; y++) for (let x = 0; x < w; x++) if (d[(y * w + x) * 4 + 3] > 120) R[y].push(x / w);
    return R;
  };
  const smoothPath = (g, pts, sx, sy) => {          // closed Catmull–Rom through the traced points
    const P = pts.map(([x, y]) => [x * sx, y * sy]), n = P.length;
    g.beginPath(); g.moveTo(P[0][0], P[0][1]);
    for (let i = 0; i < n; i++) {
      const p0 = P[(i - 1 + n) % n], p1 = P[i], p2 = P[(i + 1) % n], p3 = P[(i + 2) % n];
      g.bezierCurveTo(p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6, p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6, p2[0], p2[1]);
    }
    g.closePath(); g.fill();
  };
  /* the five Platonic solids: unit circumradius, faces (outer normal, vertex ring), edges (with the faces they bound) */
  const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
  const SOLIDS = (() => {
    const PH = (1 + Math.sqrt(5)) / 2, IP = 1 / PH, sg = [-1, 1], cube = [], ico = [], dod = [];
    for (const a of sg) for (const b of sg) for (const c of sg) cube.push([a, b, c]);
    for (const a of sg) for (const b of sg) { ico.push([0, a, b * PH], [a, b * PH, 0], [b * PH, 0, a]); dod.push([0, a * IP, b * PH], [a * IP, b * PH, 0], [b * PH, 0, a * IP]); }
    dod.push(...cube);
    const oct = [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]], tet = [[1, 1, 1], [1, -1, -1], [-1, 1, -1], [-1, -1, 1]];
    const dist = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
    const solid = (V, duals, col) => {                 // the faces' normals are the dual solid's vertices
      const s = 1 / Math.hypot(...V[0]); V = V.map(v => v.map(c => c * s));
      const faces = duals.map(n => {
        n = norm(n); const top = Math.max(...V.map(v => dot(v, n)));
        const f = V.map((v, i) => i).filter(i => dot(V[i], n) > top - 1e-6);
        const c = [0, 1, 2].map(k => f.reduce((a, i) => a + V[i][k], 0) / f.length);
        const u = norm(V[f[0]].map((x, k) => x - c[k])), w = cross(n, u);
        const ang = i => { const d = V[i].map((x, k) => x - c[k]); return Math.atan2(dot(d, w), dot(d, u)); };
        return { n, f: f.sort((a, b) => ang(a) - ang(b)) };
      });
      let md = Infinity; V.forEach((a, i) => V.forEach((b, j) => { if (j > i) md = Math.min(md, dist(a, b)); }));
      const edges = [];
      V.forEach((a, i) => V.forEach((b, j) => { if (j > i && dist(a, b) < md * 1.001) edges.push([i, j, faces.map((F, k) => F.f.includes(i) && F.f.includes(j) ? k : -1).filter(k => k >= 0)]); }));
      return { V, faces, edges, col, ax: norm([r2() - .5, r2() - .5, r2() - .5]), sp: .22 + r2() * .3 };
    };
    // fire, earth, air, the cosmos, water — in the colours of the taxonomy
    return [solid(tet, tet.map(v => v.map(c => -c)), '--c-con'), solid(cube, oct, '--c-pre'), solid(oct, cube, '--c-ts'),
      solid(dod, ico, '--c-clu'), solid(ico, dod, '--c-im')];
  })();
  const hull = Pt => {                               // convex hull (monotone chain): a convex solid's shadow is the hull of its vertices' shadows
    const P = Pt.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]), cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
    const lo = [], up = [];
    for (const p of P) { while (lo.length > 1 && cr(lo[lo.length - 2], lo[lo.length - 1], p) <= 0) lo.pop(); lo.push(p); }
    for (let i = P.length - 1; i >= 0; i--) { const p = P[i]; while (up.length > 1 && cr(up[up.length - 2], up[up.length - 1], p) <= 0) up.pop(); up.push(p); }
    return lo.slice(0, -1).concat(up.slice(0, -1));
  };
  let B = null, X, V, SH, COL = null, SEED, MP, MS, ready = false, gl = null, CV, t0 = 0, pal = -1, TH = null, SOLC = [];
  let PP, PT, PV, PC, PM, PB, VF2, bufP, bufC, bufS, bufQ, bufT, bufM, bufMS, SMF, VF, mm = null, TRI, nT = 0;
  let mouse = null, lastMove = -1e9, drag = null, moved = 0, yawU = 0, pitchU = 0, lastDrag = -1e9, coll = null, rot = [1, 0, 0, 0, 1, 0, 0, 0, 1];
  let PW = 1, BW = 1;
  const build = () => {
    // the puffin (left wall), its rows
    const [bx0, by0, bx1, by1] = PUF.box, pw = bx1 - bx0, ph = by1 - by0, PC = Math.round(NR * pw / ph);
    const pr = rows(g => {
      const sx = PC / pw, sy = NR / ph; g.translate(-bx0 * sx, -by0 * sy);
      smoothPath(g, PUF.body, sx, sy);
      g.lineCap = 'round'; g.strokeStyle = '#000'; g.lineWidth = 8 * sx;
      PUF.legs.forEach(([a, b]) => { g.beginPath(); g.moveTo(a[0] * sx, a[1] * sy); g.lineTo(b[0] * sx, b[1] * sy); g.stroke(); });
      PUF.feet.forEach(f => smoothPath(g, f, sx, sy));
    }, PC, NR);
    // a speech bubble with a question mark cut out of it (back wall), same rows
    const BCw = Math.round(NR * 1.08), bodyH = NR * .76;
    const br = rows(g => {
      const w = BCw, h = bodyH, rr = h * .3;
      g.beginPath(); g.roundRect ? g.roundRect(0, 0, w, h, rr) : g.rect(0, 0, w, h); g.fill();
      g.beginPath(); g.moveTo(w * .2, h - 2); g.quadraticCurveTo(w * .2, h + NR * .16, w * .06, NR - 1); g.quadraticCurveTo(w * .3, h + NR * .12, w * .4, h - 2); g.closePath(); g.fill();
      g.globalCompositeOperation = 'destination-out';
      const fs = h * .78; g.font = `700 ${fs}px ${css('--serif')}`; g.textAlign = 'center'; g.textBaseline = 'alphabetic';
      const m = g.measureText('?'), gh = m.actualBoundingBoxAscent + m.actualBoundingBoxDescent;
      g.fillText('?', w / 2, h / 2 + gh / 2 - m.actualBoundingBoxDescent);
    }, BCw, NR);
    PW = HS * 2 * pw / ph * STR; BW = HS * 2 * BCw / NR * STR;          // physical widths on the walls (pre-stretched)
    B = new Float32Array(N * 3); SEED = new Float32Array(N); SH = new Float32Array(N);
    // rows are drawn in proportion to their ink, so neither shadow gets dark where the other shape is thin
    const wr = pr.map((p, y) => Math.sqrt(p.length * br[y].length)), tw = wr.reduce((a, b) => a + b, 0), cum = [];
    wr.reduce((a, w, y) => (cum[y] = a + w / tw), 0);
    for (let i = 0; i < N; i++) {
      const u0 = r(); let y = cum.findIndex(v => v >= u0); if (y < 0) y = NR - 1;
      const P = pr[y], Bq = br[y]; if (!P.length || !Bq.length) { i--; continue; }
      // pair the two shadows' points loosely by rank: the form is a thick, abstract sheet in which neither shape
      // can be recognised, even though both shadows are exact
      const q = r(), qz = (1 - q + (r() - .5) * .9 + 2) % 1;
      const zP = P[Math.min(P.length - 1, Math.max(0, Math.round(qz * (P.length - 1))))] + r() / PC;
      const xB = Bq[Math.min(Bq.length - 1, Math.round(q * (Bq.length - 1)))] + r() / BCw;
      const yy = HS * (1 - 2 * (y + r()) / NR);
      B[i * 3] = (xB - .5) * BW;                        // across the back wall
      B[i * 3 + 1] = yy;                                // shared: height
      B[i * 3 + 2] = (.5 - zP) * PW;                    // along the left wall (the beak points towards the corner)
      SH[i] = (y + .5) / NR; SEED[i] = r();
    }
    X = new Float32Array(N * 3); V = new Float32Array(N * 3);
    // dust, drifting through the room; only what is lit shows
    MP = new Float32Array(NM * 3); MS = new Float32Array(NM);
    for (let i = 0; i < NM; i++) { MP[i * 3] = -XW + r2() * (XW + 3.2); MP[i * 3 + 1] = (r2() - .5) * 5; MP[i * 3 + 2] = -ZW + r2() * (ZW + 3.2); MS[i] = r2(); }
  };
  const colours = () => {
    const dark = isDark(), f = v => hex(css(v)).map(c => c / 255), a = f('--c-im'), b = f('--acc'), c = f('--c-con');
    COL = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) { const s = SH[i], cc = s < .5 ? mixc(a, b, s * 2) : mixc(b, c, (s - .5) * 2); COL.set(cc, i * 3); }
    if (gl) { gl.bindBuffer(gl.ARRAY_BUFFER, bufC); gl.bufferData(gl.ARRAY_BUFFER, COL, gl.STATIC_DRAW); }
    SOLC = SOLIDS.map(S => f(S.col));
    const bg = f('--bg'), ink = f('--ink');
    // k1: light on the walls, shadow strength, light in the haze, dimness of the unlit room · k2: tint of the form's shadow, darkness of the shafts' shadows, half height
    TH = dark ? { bg, room: bg.map(v => v * .45), lc: [1, .84, .64], shc: bg.map(v => v * .5), k1: [.18, .85, .62, 0], k2: [.14, .9, HS, 0], dens: .19, ma: 1.4, cA: a, cB: b, cC: c }
      : { bg, room: ink, lc: [1, .99, .95], shc: ink, k1: [.05, .52, .3, .11], k2: [.3, .5, HS, 0], dens: .13, ma: .8, cA: a, cB: b, cC: c };
    pal = Deck.themeV;
  };
  /* ---- camera: world → stage pixels, and the same as a WebGL matrix */
  let CAMV = null;
  const camera = () => {
    const { az, el, dist, tgt, F, cx, cy } = CAM;
    const E = [tgt[0] + dist * Math.cos(el) * Math.sin(az), tgt[1] + dist * Math.sin(el), tgt[2] + dist * Math.cos(el) * Math.cos(az)];
    const f = norm([tgt[0] - E[0], tgt[1] - E[1], tgt[2] - E[2]]), right = norm([-f[2], 0, f[0]]);
    const up = [right[1] * f[2] - right[2] * f[1], right[2] * f[0] - right[0] * f[2], right[0] * f[1] - right[1] * f[0]];
    return { E, f, right, up, F, cx, cy };
  };
  const toScreen = p => { const c = CAMV, d = [p[0] - c.E[0], p[1] - c.E[1], p[2] - c.E[2]], z = dot(d, c.f); return [c.cx + c.F * dot(d, c.right) / z, c.cy - c.F * dot(d, c.up) / z, z]; };
  const matrix = () => {
    const c = CAMV, hw = CV.Wc / 2, hh = CV.Hc / 2, kx = c.F / hw, ky = c.F / hh, ox = (c.cx - CV.x0 - hw) / hw, oy = 1 - (c.cy - CV.y0) / hh;
    const row = (v, s) => [v[0] * s, v[1] * s, v[2] * s, -dot(v, c.E) * s];
    const rx = row(c.right, kx), ry = row(c.up, ky), rw = row(c.f, 1);
    const mx = rx.map((v, i) => v + ox * rw[i]), my = ry.map((v, i) => v + oy * rw[i]);
    return new Float32Array([mx[0], my[0], 0, rw[0], mx[1], my[1], 0, rw[1], mx[2], my[2], 0, rw[2], mx[3], my[3], 0, rw[3]]);
  };
  /* ---- shaders */
  // points: the form on screen (mode 0), or its splats in the shadow map of the left (1) or the back (2) wall
  const VP = `attribute vec3 a_p; attribute vec3 a_c; attribute float a_s;
    uniform mat4 u_m; uniform int u_mode; uniform vec2 u_fl; uniform float u_xw, u_zw, u_size, u_k, u_alpha, u_d0, u_ext, u_tpu;
    varying vec4 v_c; varying float v_d;
    void main(){
      vec3 p = a_p;
      if (u_mode == 0) {
        vec4 c = u_m * vec4(p, 1.0); gl_Position = vec4(c.xy, 0.0, c.w);
        gl_PointSize = u_size * u_k * (u_d0 / c.w) * (0.75 + 0.5 * a_s);
        v_c = vec4(a_c, u_alpha); v_d = 0.0;
      } else {
        float t = u_mode == 1 ? p.x + u_xw : p.z + u_zw;
        vec2 w = (u_mode == 1 ? p.zy : p.xy) + u_fl * t;
        gl_Position = vec4(w / u_ext, 0.0, 1.0);
        gl_PointSize = 2.0 * (0.02 + 0.007 * t) * u_tpu;       // penumbra grows with the distance to the wall
        v_c = vec4(u_alpha, 0.0, 0.0, 0.0); v_d = clamp(t / (u_mode == 1 ? 2.0 * u_xw : 2.0 * u_zw), 0.0, 1.0);
      }
    }`;
  const FP = `precision mediump float; varying vec4 v_c; varying float v_d; uniform float u_soft, u_smf;
    void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
      if (u_smf > 0.5) { gl_FragColor = vec4(exp(-r * r * 3.0) * (1.0 - r * r) * v_c.r, 0.0, 0.0, v_d); return; }
      float a = mix(1.0 - smoothstep(0.45, 0.75, r), exp(-r * r * 3.2) * (1.0 - r * r), u_soft) * v_c.a;
      gl_FragColor = vec4(v_c.rgb * a, a); }`;
  // flat triangles (the solids, and their shadows in the shadow map)
  const VT = `attribute vec2 a_xy; attribute vec4 a_c; varying vec4 v_c; void main(){ gl_Position = vec4(a_xy, 0.0, 1.0); v_c = a_c; }`;
  const FT = `precision mediump float; varying vec4 v_c; void main(){ gl_FragColor = v_c; }`;
  const VQ = `attribute vec2 a_xy; void main(){ gl_Position = vec4(a_xy, 0.0, 1.0); }`;
  // how much of each beam reaches a point (x: lit, y: the beam there unoccluded)
  const LIGHT = `uniform sampler2D u_S; uniform vec2 u_fl; uniform float u_xw, u_zw, u_ext, u_depth, u_time; uniform vec4 u_beam;
    float h2(vec2 p) { p = fract(p * vec2(0.3183099, 0.3678794) + 0.1); p *= 17.0; return fract(p.x * p.y * (p.x + p.y)); }
    float vn2(vec2 x) { vec2 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f); return mix(mix(h2(i), h2(i + vec2(1.0, 0.0)), f.x), mix(h2(i + vec2(0.0, 1.0)), h2(i + vec2(1.0, 1.0)), f.x), f.y); }
    // the beams come in broken into rays (as through leaves); constant along the beam, drifting slowly
    float rays(vec2 w) { return smoothstep(0.28, 0.78, 0.6 * vn2(w * 1.25 + vec2(u_time * 0.05, 0.0)) + 0.4 * vn2(w * 3.2 - vec2(0.0, u_time * 0.035))); }
    float formOcc(float d) { return smoothstep(0.03, 0.24, d); }
    vec2 smUV(vec2 w, float h) { vec2 q = clamp(w / u_ext, -1.0, 1.0) * 0.5 + 0.5; return vec2((q.x + h) * 0.5, q.y); }
    float beam(vec2 w, vec2 R) { return 1.0 - smoothstep(0.62, 1.0, length(w / R)); }
    vec3 lightL(vec3 p) { float t = p.x + u_xw; vec2 w = p.zy + u_fl * t; vec4 s = texture2D(u_S, smUV(w, 0.0));
      float D = mix(0.0, s.a * 2.0 * u_xw - u_xw, u_depth), occ = clamp(formOcc(s.r) + s.g, 0.0, 1.0) * (1.0 - smoothstep(D - 0.12, D + 0.03, p.x)), pr = beam(w, u_beam.xy);
      return vec3(pr * (1.0 - occ), pr, rays(w)); }
    vec3 lightB(vec3 p) { float t = p.z + u_zw; vec2 w = p.xy + u_fl * t; vec4 s = texture2D(u_S, smUV(w, 1.0));
      float D = mix(0.0, s.a * 2.0 * u_zw - u_zw, u_depth), occ = clamp(formOcc(s.r) + s.g, 0.0, 1.0) * (1.0 - smoothstep(D - 0.12, D + 0.03, p.z)), pr = beam(w, u_beam.zw);
      return vec3(pr * (1.0 - occ), pr, rays(w + 7.3)); }
    float ign(vec2 p) { return fract(52.9829189 * fract(dot(p, vec2(0.06711056, 0.00583715)))); }`;
  const RAY = `uniform vec3 u_E, u_f, u_r, u_u; uniform vec4 u_cam, u_view;
    vec3 ray(vec2 fc, vec2 res) { vec2 px = u_view.xy + vec2(fc.x / res.x, 1.0 - fc.y / res.y) * u_view.zw; return u_f + u_r * (px.x - u_cam.y) / u_cam.x - u_u * (px.y - u_cam.z) / u_cam.x; }`;
  // light shafts: march each pixel's ray through the haze, through both beams, to the wall
  const FV = `precision highp float; ${LIGHT} ${RAY} uniform vec2 u_res; uniform float u_dens;
    float h3(vec3 p) { p = fract(p * 0.3183099 + 0.1); p *= 17.0; return fract(p.x * p.y * p.z * (p.x + p.y + p.z)); }
    float vn(vec3 x) { vec3 i = floor(x), f = fract(x); f = f * f * (3.0 - 2.0 * f);
      return mix(mix(mix(h3(i), h3(i + vec3(1.0, 0.0, 0.0)), f.x), mix(h3(i + vec3(0.0, 1.0, 0.0)), h3(i + vec3(1.0, 1.0, 0.0)), f.x), f.y),
                 mix(mix(h3(i + vec3(0.0, 0.0, 1.0)), h3(i + vec3(1.0, 0.0, 1.0)), f.x), mix(h3(i + vec3(0.0, 1.0, 1.0)), h3(i + vec3(1.0, 1.0, 1.0)), f.x), f.y), f.z); }
    void main() {
      vec3 d = ray(gl_FragCoord.xy, u_res) + vec3(1e-5);
      vec3 ta = (vec3(-u_xw, -2.8, -u_zw) - u_E) / d, tb = (vec3(6.5, 2.8, 6.5) - u_E) / d, mn = min(ta, tb), mx = max(ta, tb);
      float t0 = max(max(mn.x, mn.y), max(mn.z, 0.0)), t1 = min(min(mx.x, mx.y), mx.z);
      if (t1 <= t0) { gl_FragColor = vec4(0.0); return; }
      float j = ign(gl_FragCoord.xy), dt = (t1 - t0) / 48.0;
      vec3 acc = vec3(0.0);
      for (int i = 0; i < 48; i++) {
        vec3 p = u_E + d * (t0 + (float(i) + j) * dt);
        float n = 0.68 + 0.32 * vn(p * 1.7 + vec3(u_time * 0.06, u_time * 0.025, -u_time * 0.04));
        vec3 a = lightL(p), b = lightB(p);
        float fa = (1.0 - smoothstep(-0.8, 3.2, p.x)) * (0.5 + 0.5 * a.z), fb = (1.0 - smoothstep(-0.8, 3.2, p.z)) * (0.5 + 0.5 * b.z);
        acc += vec3(a.x * fa, b.x * fb, a.y * fa + b.y * fb) * n;
      }
      gl_FragColor = vec4(acc * dt * length(d) * u_dens + (j - 0.5) / 255.0, 1.0);
    }`;
  const FB = `precision mediump float; uniform sampler2D u_T; uniform vec2 u_dir, u_res;
    void main(){ vec2 uv = gl_FragCoord.xy / u_res; vec4 c = texture2D(u_T, uv) * 0.2270270;
      c += (texture2D(u_T, uv + u_dir * 1.3846154) + texture2D(u_T, uv - u_dir * 1.3846154)) * 0.3162162;
      c += (texture2D(u_T, uv + u_dir * 3.2307692) + texture2D(u_T, uv - u_dir * 3.2307692)) * 0.0702703;
      gl_FragColor = c; }`;
  // the room: dim walls, pools of light, the shadows in them, the shafts in the air
  const FC = `precision highp float; ${LIGHT} ${RAY} uniform vec2 u_res; uniform sampler2D u_V;
    uniform vec3 u_bg, u_room, u_lc, u_shc, u_cA, u_cB, u_cC; uniform vec4 u_k1, u_k2;
    void main() {
      vec3 d = ray(gl_FragCoord.xy, u_res);
      float tL = d.x < 0.0 ? (-u_xw - u_E.x) / d.x : 1e6, tB = d.z < 0.0 ? (-u_zw - u_E.z) / d.z : 1e6, isL = step(tL, tB);
      vec3 P = u_E + d * min(tL, tB);
      vec2 w = mix(P.xy, P.zy, isL), uv = smUV(w, 1.0 - isL), o = vec2(0.8 / ${SM}.0, 1.6 / ${SM}.0);
      vec4 s = 0.25 * texture2D(u_S, uv)
        + 0.125 * (texture2D(u_S, uv + vec2(o.x, 0.0)) + texture2D(u_S, uv - vec2(o.x, 0.0)) + texture2D(u_S, uv + vec2(0.0, o.y)) + texture2D(u_S, uv - vec2(0.0, o.y)))
        + 0.0625 * (texture2D(u_S, uv + o) + texture2D(u_S, uv - o) + texture2D(u_S, uv + vec2(o.x, -o.y)) + texture2D(u_S, uv + vec2(-o.x, o.y)));
      float oF = formOcc(s.r), occ = clamp(oF + s.g + s.b, 0.0, 1.0), pr = beam(w, mix(u_beam.zw, u_beam.xy, isL)), on = pr * (1.0 - occ) * (0.84 + 0.16 * rays(w + 7.3 * (1.0 - isL)));
      vec4 v = texture2D(u_V, gl_FragCoord.xy / u_res); float lit = v.r + v.g;
      vec3 col = mix(u_bg, u_room, u_k1.w * (1.0 - clamp(on * 1.15 + lit * 3.5, 0.0, 1.0)));
      col += u_lc * (u_k1.x * on + u_k1.z * lit);
      float hl = clamp((u_k2.z - w.y) / (2.0 * u_k2.z), 0.0, 1.0);
      vec3 hc = hl < 0.5 ? mix(u_cA, u_cB, hl * 2.0) : mix(u_cB, u_cC, hl * 2.0 - 1.0);
      col = mix(col, mix(u_shc, hc, u_k2.x * oF / max(occ, 0.001)), u_k1.y * occ * (0.08 + 0.92 * pr));
      col = mix(col, u_room, clamp(u_k2.y * 1.3 * max(v.b - lit, 0.0), 0.0, 1.0));
      gl_FragColor = vec4(col + (ign(gl_FragCoord.xy) - 0.5) / 255.0, 1.0);
    }`;
  // dust: tiny motes that glint only where a beam reaches them
  const VM = `attribute vec3 a_p; attribute float a_s; uniform mat4 u_m; uniform float u_k, u_d0; varying vec3 v_p; varying float v_s;
    void main(){ vec4 c = u_m * vec4(a_p, 1.0); gl_Position = vec4(c.xy, 0.0, c.w); gl_PointSize = u_k * (1.3 + 2.2 * a_s) * u_d0 / c.w; v_p = a_p; v_s = a_s; }`;
  const FM = `precision highp float; ${LIGHT} uniform vec3 u_lc; uniform float u_ma; varying vec3 v_p; varying float v_s;
    void main(){ float r = length(gl_PointCoord - 0.5) * 2.0; if (r > 1.0) discard;
      vec3 la = lightL(v_p), lb = lightB(v_p); float l = la.x * la.z * (1.0 - smoothstep(0.5, 5.0, v_p.x)) + lb.x * lb.z * (1.0 - smoothstep(0.5, 5.0, v_p.z));
      float a = exp(-r * r * 3.0) * l * (0.5 + 0.5 * sin(u_time * (0.7 + 1.6 * v_s) + v_s * 40.0)) * u_ma;
      gl_FragColor = vec4(u_lc * a, a); }`;
  const setupGL = cv => {
    const g = cv.getContext('webgl', { alpha: true, premultipliedAlpha: true, antialias: true });
    if (!g) return null;
    mm = g.getExtension('EXT_blend_minmax');
    const sh = (type, src) => { const s = g.createShader(type); g.shaderSource(s, src); g.compileShader(s); if (!g.getShaderParameter(s, g.COMPILE_STATUS)) throw new Error(g.getShaderInfoLog(s)); return s; };
    const mk = (vs, fs) => {
      const p = g.createProgram(); g.attachShader(p, sh(g.VERTEX_SHADER, vs)); g.attachShader(p, sh(g.FRAGMENT_SHADER, fs)); g.linkProgram(p);
      if (!g.getProgramParameter(p, g.LINK_STATUS)) throw new Error(g.getProgramInfoLog(p));
      const u = {}, a = {};
      for (let i = 0; i < g.getProgramParameter(p, g.ACTIVE_UNIFORMS); i++) { const n = g.getActiveUniform(p, i).name; u[n] = g.getUniformLocation(p, n); }
      for (let i = 0; i < g.getProgramParameter(p, g.ACTIVE_ATTRIBUTES); i++) { const n = g.getActiveAttrib(p, i).name; a[n] = g.getAttribLocation(p, n); }
      return { p, u, a };
    };
    PP = mk(VP, FP); PT = mk(VT, FT); PV = mk(VQ, FV); PC = mk(VQ, FC); PM = mk(VM, FM); PB = mk(VQ, FB);
    const buf = (data, usage) => { const b = g.createBuffer(); g.bindBuffer(g.ARRAY_BUFFER, b); g.bufferData(g.ARRAY_BUFFER, data, usage); return b; };
    bufP = buf(N * 12, g.DYNAMIC_DRAW); bufC = buf(N * 12, g.STATIC_DRAW); bufS = buf(SEED, g.STATIC_DRAW);
    bufQ = buf(new Float32Array([-1, -1, 3, -1, -1, 3]), g.STATIC_DRAW);
    TRI = new Float32Array(6 * 6000); bufT = buf(TRI.byteLength, g.DYNAMIC_DRAW);
    bufM = buf(NM * 12, g.DYNAMIC_DRAW); bufMS = buf(MS, g.STATIC_DRAW);
    const target = (w, h) => {
      const t = g.createTexture(); g.bindTexture(g.TEXTURE_2D, t); g.texImage2D(g.TEXTURE_2D, 0, g.RGBA, w, h, 0, g.RGBA, g.UNSIGNED_BYTE, null);
      [[g.TEXTURE_MIN_FILTER, g.LINEAR], [g.TEXTURE_MAG_FILTER, g.LINEAR], [g.TEXTURE_WRAP_S, g.CLAMP_TO_EDGE], [g.TEXTURE_WRAP_T, g.CLAMP_TO_EDGE]].forEach(([k, v]) => g.texParameteri(g.TEXTURE_2D, k, v));
      const fb = g.createFramebuffer(); g.bindFramebuffer(g.FRAMEBUFFER, fb); g.framebufferTexture2D(g.FRAMEBUFFER, g.COLOR_ATTACHMENT0, g.TEXTURE_2D, t, 0); g.bindFramebuffer(g.FRAMEBUFFER, null);
      return { t, fb };
    };
    SMF = target(2 * SM, SM); VF = target(VW, VH); VF2 = target(VW, VH);
    return g;
  };
  const axisRot = (u, th) => { const c = Math.cos(th), s = Math.sin(th), t = 1 - c, [x, y, z] = u;
    return [t * x * x + c, t * x * y - s * z, t * x * z + s * y, t * x * y + s * z, t * y * y + c, t * y * z - s * x, t * x * z - s * y, t * y * z + s * x, t * z * z + c]; };
  const mul = (A, Bm) => [0, 1, 2].flatMap(i => [0, 1, 2].map(j => A[i * 3] * Bm[j] + A[i * 3 + 1] * Bm[3 + j] + A[i * 3 + 2] * Bm[6 + j]));
  const AXIS = norm([.35, 1, .25]);
  /* ---- the solids, as triangles: their shadows (in shadow-map space) and their glass and edges (on screen) */
  const tv = (x, y, c) => { const o = nT * 6; TRI[o] = x; TRI[o + 1] = y; TRI[o + 2] = c[0]; TRI[o + 3] = c[1]; TRI[o + 4] = c[2]; TRI[o + 5] = c[3]; nT++; };
  const fan = (P, c) => { for (let k = 1; k < P.length - 1; k++) { tv(P[0][0], P[0][1], c); tv(P[k][0], P[k][1], c); tv(P[k + 1][0], P[k + 1][1], c); } };
  const clip = q => [(q[0] - CV.x0) / (CV.Wc / 2) - 1, 1 - (q[1] - CV.y0) / (CV.Hc / 2)];
  const quad = (a, b, wpx, c) => {
    const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1, nx = -dy / l * wpx / 2, ny = dx / l * wpx / 2;
    const p = [[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]].map(clip);
    fan(p, c);
  };
  const seg2 = (a, b, hw, c) => {                     // a line of half-width hw, already in clip space
    const dx = b[0] - a[0], dy = b[1] - a[1], l = Math.hypot(dx, dy) || 1, nx = -dy / l * hw, ny = dx / l * hw, ex = dx / l * hw, ey = dy / l * hw;
    fan([[a[0] - ex + nx, a[1] - ey + ny], [b[0] + ex + nx, b[1] + ey + ny], [b[0] + ex - nx, b[1] + ey - ny], [a[0] - ex - nx, a[1] - ey - ny]], c);
  };
  const solids = (T, el, fl, dark) => {
    const app = U.ease(U.clamp((el - 4) / 3));        // they arrive once the form has gathered
    const ss = SOLIDS.map((S, i) => {
      // a saddle orbit: high where a shadow would cross the puffin or the bubble, level in between
      const ph = 2 * Math.PI * (i / 5 + T / 64), cy = .2 + 1.4 * Math.tanh(2.2 * Math.cos(2 * ph)) / Math.tanh(2.2);
      const c = [RO * Math.cos(ph), cy, RO * Math.sin(ph)], M = axisRot(S.ax, T * S.sp + i * 1.3), sz = .3 * (.3 + .7 * app);
      const P = S.V.map(v => { const q = mv(M, v); return [c[0] + sz * q[0], c[1] + sz * q[1], c[2] + sz * q[2]]; });
      return { S, i, c, M, P, z: toScreen(c)[2] };
    });
    nT = 0; const seg = {};
    [0, 1].forEach(wl => {
      const st = nT;
      ss.forEach(o => {
        const pts = o.P.map(p => { const t = wl ? p[2] + ZW : p[0] + XW; return [((wl ? p[0] : p[2]) + fl * t) / EXT, (p[1] + fl * .6 * t) / EXT]; });
        const dep = Math.max(...o.P.map(p => wl ? (p[2] + ZW) / (2 * ZW) : (p[0] + XW) / (2 * XW)));
        fan(hull(pts), [0, .16 * app, 0, dep]);
        o.S.edges.forEach(([a, b]) => seg2(pts[a], pts[b], .016 / EXT, [0, 0, app, dep]));
      });
      seg[wl] = [st, nT - st];
    });
    const draw = o => {
      const S = o.S, base = SOLC[o.i], Q = o.P.map(toScreen), E = CAMV.E;
      const front = S.faces.map(F => { const n = mv(o.M, F.n), c = [0, 1, 2].map(k => F.f.reduce((a, i) => a + o.P[i][k], 0) / F.f.length); return dot(n, [E[0] - c[0], E[1] - c[1], E[2] - c[2]]) > 0; });
      S.faces.forEach((F, k) => {
        if (!front[k]) return;
        const n = mv(o.M, F.n), lam = .5 + .35 * Math.max(0, n[0]) + .35 * Math.max(0, n[2]) + .2 * Math.max(0, n[1]), al = (dark ? .13 : .1) * app;
        fan(F.f.map(i => clip(Q[i])), [Math.min(1, base[0] * lam) * al, Math.min(1, base[1] * lam) * al, Math.min(1, base[2] * lam) * al, al]);
      });
      S.edges.forEach(([a, b, fs]) => { const fr = fs.some(k => front[k]), al = (fr ? .95 : .3) * app; quad(Q[a], Q[b], fr ? 2 : 1.2, [base[0] * al, base[1] * al, base[2] * al, al]); });
    };
    const zc = toScreen([0, 0, 0])[2], far = ss.filter(o => o.z > zc).sort((a, b) => b.z - a.z), near = ss.filter(o => o.z <= zc).sort((a, b) => b.z - a.z);
    let st = nT; far.forEach(draw); seg.back = [st, nT - st];
    st = nT; near.forEach(draw); seg.front = [st, nT - st];
    return seg;
  };
  return {
    init(s) {
      CV = hiCanvas(s, W, H, false, true);
      // the room fills the whole window, past the stage's 16:9 box (no bars above or below on other screen shapes)
      CV.resize = () => {
        const v = Deck.view || { s: Deck.scale, tx: 0, ty: 0, vw: W * Deck.scale, vh: H * Deck.scale }, k = v.s * Math.min(2, window.devicePixelRatio || 1);
        Object.assign(CV, { x0: -v.tx / v.s, y0: -v.ty / v.s, Wc: v.vw / v.s, Hc: v.vh / v.s, k });
        Object.assign(CV.cv.style, { left: CV.x0 + 'px', top: CV.y0 + 'px', width: CV.Wc + 'px', height: CV.Hc + 'px' });
        CV.cv.width = Math.round(CV.Wc * k); CV.cv.height = Math.round(CV.Hc * k);
      };
      CV.resize();
      CAMV = camera();
      try { build(); gl = setupGL(CV.cv); } catch (e) { console.warn('end: WebGL unavailable', e); gl = null; }
      ready = true; this.enter();
      const pos = e => { const rc = Deck.stage.getBoundingClientRect(), k = rc.width / W; return [(e.clientX - rc.left) / k, (e.clientY - rc.top) / k]; };
      s.addEventListener('pointermove', e => { const p = pos(e);
        if (drag) { const dx = p[0] - drag[0], dy = p[1] - drag[1]; yawU += dx / 230; pitchU = U.clamp(pitchU + dy / 230, -1.4, 1.4); moved += Math.abs(dx) + Math.abs(dy); drag = p; lastDrag = performance.now(); }
        mouse = p; lastMove = performance.now(); });
      s.addEventListener('pointerleave', () => { mouse = null; drag = null; });
      s.addEventListener('pointerdown', e => { drag = pos(e); moved = 0; });
      addEventListener('pointerup', () => { if (drag && moved < 6 && Deck.slides[Deck.idx] === s) coll = performance.now(); drag = null; });
    },
    enter() {
      t0 = performance.now(); coll = null; yawU = pitchU = 0;
      if (!X) return;
      for (let i = 0; i < N; i++) { const v = norm([U.gauss(r), U.gauss(r), U.gauss(r)]), d = 3 + r() * 6; X[i * 3] = v[0] * d - 1; X[i * 3 + 1] = v[1] * d * .7; X[i * 3 + 2] = v[2] * d - 1; V[i * 3] = V[i * 3 + 1] = V[i * 3 + 2] = 0; }
    },
    frame(t, dt) {
      if (!ready || !gl || !CV.k) return;
      if (pal !== Deck.themeV) colours();
      const T = t / 1000, el = (t - t0) / 1000, u = el < PER ? el : 5 + ((el - 5) % (PER - 5)), dark = isDark(), s = Math.min(dt, 34) / 16.7;
      // assemble (0–5 s) and hold; one slow full turn about a tilted axis (12–26 s); hold
      const th = u < 12 ? 0 : u < 26 ? 2 * Math.PI * U.ease((u - 12) / 14) : 0;
      if (t - lastDrag > 3500) { yawU *= Math.pow(.975, s); pitchU *= Math.pow(.975, s); }
      rot = mul(mul(camM(yawU, 0), camM(0, pitchU)), axisRot(AXIS, th));
      // click: collapse to a point, hold, spring back
      let kc = 1, kk = .16, dmp = .72;
      if (coll) { const q = (t - coll) / 1000; if (q < .5) kc = 1 - U.ease(q / .5); else if (q < .85) kc = 0; else if (q < 2.6) { kk = .05; dmp = .87; } else coll = null; }
      const asm = el < 6.5;                              // assembling: each point sets off at its own moment
      if (asm) { kk = .03; dmp = .9; }
      const breathe = 1 + .01 * Math.sin(T * 1.2);
      const mx = mouse && !drag && t - lastMove < 1500 ? mouse : null, R = rot, f = Math.pow(dmp, s), rt = CAMV.right, up = CAMV.up;
      for (let i = 0; i < N; i++) {
        const i3 = i * 3, ph = SEED[i] * 40, sh = .012 * kc, bx = B[i3] + sh * Math.sin(T * .9 + ph), by = B[i3 + 1] + sh * Math.cos(T * .8 + ph * 1.3), bz = B[i3 + 2] + sh * Math.sin(T * .7 + ph * .7), g2 = kc * breathe;
        const ki = asm ? kk * U.clamp((el - .4 - SEED[i] * 3.6) / 1.6) : kk;
        let ax = ((R[0] * bx + R[1] * by + R[2] * bz) * g2 - X[i3]) * ki, ay = ((R[3] * bx + R[4] * by + R[5] * bz) * g2 - X[i3 + 1]) * ki, az = ((R[6] * bx + R[7] * by + R[8] * bz) * g2 - X[i3 + 2]) * ki;
        if (mx) {
          const sc = toScreen([X[i3], X[i3 + 1], X[i3 + 2]]), dx = sc[0] - mx[0], dy = sc[1] - mx[1], d2 = dx * dx + dy * dy;
          if (d2 < 105 * 105) { const d = Math.sqrt(d2) + 1, k3 = (1 - d / 105) * .07 / d; ax += (rt[0] * dx - up[0] * dy) * k3; ay += (rt[1] * dx - up[1] * dy) * k3; az += (rt[2] * dx - up[2] * dy) * k3; }
        }
        V[i3] = (V[i3] + ax * s) * f; V[i3 + 1] = (V[i3 + 1] + ay * s) * f; V[i3 + 2] = (V[i3 + 2] + az * s) * f;
        X[i3] += V[i3] * s; X[i3 + 1] += V[i3 + 1] * s; X[i3 + 2] += V[i3 + 2] * s;
      }
      // dust drifts, and wraps around the room
      const ds = Math.min(dt, 50) / 1000;
      for (let i = 0; i < NM; i++) {
        const i3 = i * 3, q = MS[i] * 50;
        MP[i3] += (.06 * Math.sin(MP[i3 + 1] * 1.1 + T * .11 + q) + .015) * ds;
        MP[i3 + 1] += (.04 * Math.sin(MP[i3 + 2] * 1.3 + T * .09 + q) - .01) * ds;
        MP[i3 + 2] += (.06 * Math.cos(MP[i3] * 1.2 + T * .07 + q) + .015) * ds;
        if (MP[i3] > 3.2) MP[i3] = -XW + .05; if (MP[i3 + 2] > 3.2) MP[i3 + 2] = -ZW + .05; if (MP[i3 + 1] < -2.5) MP[i3 + 1] = 2.5;
      }
      // firelight: both lights waver a little
      const fl = .005 * (Math.sin(T * 7.3) + .6 * Math.sin(T * 13.1 + 1) + .4 * Math.sin(T * 3.7 + 2));
      const G = gl, cw = CV.cv.width, ch = CV.cv.height, fade = U.clamp((el - .3) / 2.5), M4 = matrix();
      const seg = solids(T, el, fl, dark);
      G.bindBuffer(G.ARRAY_BUFFER, bufT); G.bufferSubData(G.ARRAY_BUFFER, 0, TRI.subarray(0, nT * 6));
      G.bindBuffer(G.ARRAY_BUFFER, bufP); G.bufferSubData(G.ARRAY_BUFFER, 0, X);
      G.bindBuffer(G.ARRAY_BUFFER, bufM); G.bufferSubData(G.ARRAY_BUFFER, 0, MP);
      const use = P => { for (let i = 0; i < 4; i++) G.disableVertexAttribArray(i); G.useProgram(P.p); };
      const attr = (P, name, b, size) => { const l = P.a[name]; if (l == null) return; G.bindBuffer(G.ARRAY_BUFFER, b); G.enableVertexAttribArray(l); G.vertexAttribPointer(l, size, G.FLOAT, false, 0, 0); };
      const tris = (a, n) => { use(PT); G.bindBuffer(G.ARRAY_BUFFER, bufT);
        G.enableVertexAttribArray(PT.a.a_xy); G.vertexAttribPointer(PT.a.a_xy, 2, G.FLOAT, false, 24, 0);
        G.enableVertexAttribArray(PT.a.a_c); G.vertexAttribPointer(PT.a.a_c, 4, G.FLOAT, false, 24, 8);
        if (n) G.drawArrays(G.TRIANGLES, a, n); };
      const points = () => { use(PP); attr(PP, 'a_p', bufP, 3); attr(PP, 'a_c', bufC, 3); attr(PP, 'a_s', bufS, 1);
        G.uniform2f(PP.u.u_fl, fl, fl * .6); G.uniform1f(PP.u.u_xw, XW); G.uniform1f(PP.u.u_zw, ZW); G.uniform1f(PP.u.u_ext, EXT); G.uniform1f(PP.u.u_tpu, SM / (2 * EXT)); };
      const light = P => { const q = P.u; G.uniform1i(q.u_S, 0); G.uniform2f(q.u_fl, fl, fl * .6); G.uniform1f(q.u_xw, XW); G.uniform1f(q.u_zw, ZW); G.uniform1f(q.u_ext, EXT); G.uniform1f(q.u_depth, mm ? 1 : 0); G.uniform4fv(q.u_beam, BEAM); G.uniform1f(q.u_time, T); };
      const cam = P => { const q = P.u, c = CAMV; G.uniform3fv(q.u_E, c.E); G.uniform3fv(q.u_f, c.f); G.uniform3fv(q.u_r, c.right); G.uniform3fv(q.u_u, c.up); G.uniform4f(q.u_cam, c.F, c.cx, c.cy, 0); G.uniform4f(q.u_view, CV.x0, CV.y0, CV.Wc, CV.Hc); };
      // 1 · shadow maps, one per wall: splatted density of the form (R), cover of the solids (G), the occluder nearest the light (A)
      G.bindFramebuffer(G.FRAMEBUFFER, SMF.fb); G.viewport(0, 0, 2 * SM, SM); G.clearColor(0, 0, 0, 0); G.clear(G.COLOR_BUFFER_BIT);
      G.enable(G.BLEND); G.blendFunc(G.ONE, G.ONE); if (mm) G.blendEquationSeparate(G.FUNC_ADD, mm.MAX_EXT);
      points(); G.uniform1f(PP.u.u_alpha, .075 * fade); G.uniform1f(PP.u.u_smf, 1);
      [1, 2].forEach(m => { G.viewport(m === 1 ? 0 : SM, 0, SM, SM); G.uniform1i(PP.u.u_mode, m); G.drawArrays(G.POINTS, 0, N); });
      [0, 1].forEach(wl => { G.viewport(wl ? SM : 0, 0, SM, SM); tris(...seg[wl]); });
      G.blendEquation(G.FUNC_ADD);
      // 2 · light shafts, at half resolution
      G.bindFramebuffer(G.FRAMEBUFFER, VF.fb); G.viewport(0, 0, VW, VH); G.disable(G.BLEND);
      G.activeTexture(G.TEXTURE0); G.bindTexture(G.TEXTURE_2D, SMF.t);
      use(PV); attr(PV, 'a_xy', bufQ, 2); cam(PV); light(PV); G.uniform2f(PV.u.u_res, VW, VH); G.uniform1f(PV.u.u_dens, TH.dens);
      G.drawArrays(G.TRIANGLES, 0, 3);
      use(PB); attr(PB, 'a_xy', bufQ, 2); G.uniform2f(PB.u.u_res, VW, VH); G.uniform1i(PB.u.u_T, 1); G.activeTexture(G.TEXTURE1);
      [[VF2, VF, 1.4 / VW, 0], [VF, VF2, 0, 1.4 / VH]].forEach(([dst, src, dx, dy]) => {
        G.bindFramebuffer(G.FRAMEBUFFER, dst.fb); G.bindTexture(G.TEXTURE_2D, src.t); G.uniform2f(PB.u.u_dir, dx, dy); G.drawArrays(G.TRIANGLES, 0, 3); });
      // 3 · the room
      G.bindFramebuffer(G.FRAMEBUFFER, null); G.viewport(0, 0, cw, ch);
      G.activeTexture(G.TEXTURE1); G.bindTexture(G.TEXTURE_2D, VF.t);
      use(PC); attr(PC, 'a_xy', bufQ, 2); cam(PC); light(PC); G.uniform2f(PC.u.u_res, cw, ch); G.uniform1i(PC.u.u_V, 1);
      ['bg', 'room', 'lc', 'shc', 'cA', 'cB', 'cC'].forEach(k => G.uniform3fv(PC.u['u_' + k], TH[k]));
      G.uniform4fv(PC.u.u_k1, TH.k1); G.uniform4fv(PC.u.u_k2, TH.k2);
      G.drawArrays(G.TRIANGLES, 0, 3);
      // 4 · solids behind the form, the form, solids in front
      G.enable(G.BLEND); dark ? G.blendFunc(G.ONE, G.ONE) : G.blendFunc(G.ONE, G.ONE_MINUS_SRC_ALPHA);
      tris(...seg.back);
      points(); G.uniformMatrix4fv(PP.u.u_m, false, M4); G.uniform1f(PP.u.u_k, CV.k); G.uniform1f(PP.u.u_d0, CAM.dist); G.uniform1i(PP.u.u_mode, 0); G.uniform1f(PP.u.u_smf, 0);
      G.uniform1f(PP.u.u_size, dark ? 2.2 : 2.1); G.uniform1f(PP.u.u_soft, dark ? .35 : 0); G.uniform1f(PP.u.u_alpha, (dark ? .7 : .9) * U.clamp(el / 1.5));
      G.drawArrays(G.POINTS, 0, N);
      tris(...seg.front);
      // 5 · dust in the beams
      G.blendFunc(G.ONE, G.ONE); G.activeTexture(G.TEXTURE0);
      use(PM); attr(PM, 'a_p', bufM, 3); attr(PM, 'a_s', bufMS, 1); light(PM);
      G.uniformMatrix4fv(PM.u.u_m, false, M4); G.uniform1f(PM.u.u_k, CV.k); G.uniform1f(PM.u.u_d0, CAM.dist); G.uniform3fv(PM.u.u_lc, TH.lc); G.uniform1f(PM.u.u_ma, TH.ma * fade);
      G.drawArrays(G.POINTS, 0, NM);
    },
  };
})());

})();
