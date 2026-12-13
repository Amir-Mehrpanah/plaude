/* ==========================================================================
   deck.js — a small slide engine + animation helpers
   Keys: → / space / click / finger snap = next build, ← = back, shift+arrows = whole slide,
         o = overview, n = notes, p = presenter window, f = fullscreen,
         t = theme, b = blackout, r = replay slide, ? = help
   Slides are <section class="slide" id=... data-sec=... data-title=...>.
   Any element with data-step="k" appears at build k (data-until="m" hides it after m);
   data-dim="k" dims it from build k on. Per-slide JS registers with Deck.register(id, hooks).
   ========================================================================== */
(() => {
'use strict';
const W = 1600, H = 900, NS = 'http://www.w3.org/2000/svg';

const MACROS = {
  '\\R': '\\mathbb{R}', '\\E': '\\mathbb{E}', '\\T': '\\mathcal{T}', '\\Lc': '\\mathcal{L}',
  '\\cpos': '\\htmlClass{k-pos}{#1}', '\\cneg': '\\htmlClass{k-neg}{#1}', '\\cvone': '\\htmlClass{k-v1}{#1}',
  '\\cvtwo': '\\htmlClass{k-v2}{#1}', '\\crep': '\\htmlClass{k-rep}{#1}', '\\cacc': '\\htmlClass{k-acc}{#1}',
  '\\chl': '\\htmlClass{k-hl}{#1}', '\\cmute': '\\htmlClass{k-mute}{#1}',
  '\\cim': '\\htmlClass{k-im}{#1}', '\\ccon': '\\htmlClass{k-con}{#1}',
  '\\dnse': 'd_{\\mathrm{nse}}', '\\scos': 's_{\\cos}', '\\InfoNCE': '\\operatorname{InfoNCE}',
};

/* ---------------------------------------------------------------- helpers */
class Tween {
  constructor(v = 0) { this.a = this.b = v; this.t0 = -1e9; this.d = 1; this.fn = null; }
  at(now) { const p = Math.max(0, Math.min(1, (now - this.t0) / this.d)); return this.a + (this.b - this.a) * (this.fn || U.ease)(p); }
  get v() { return this.at(performance.now()); }
  to(b, d = 800, fn) { const now = performance.now(); this.a = this.at(now); this.b = b; this.t0 = now; this.d = Math.max(1, d); this.fn = fn || null; return this; }
  set(v) { this.a = this.b = v; this.t0 = -1e9; return this; }
  get target() { return this.b; }
}

const U = {
  W, H, NS,
  clamp: (x, a = 0, b = 1) => Math.max(a, Math.min(b, x)),
  lerp: (a, b, t) => a + (b - a) * t,
  ease: t => (t < .5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2),
  easeOut: t => 1 - Math.pow(1 - t, 3),
  smooth(a, b, x) { const t = U.clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); },
  wrap(a) { a = (a + Math.PI) % (2 * Math.PI); if (a < 0) a += 2 * Math.PI; return a - Math.PI; },
  rng(seed = 1) {
    let s = seed >>> 0;
    return () => { s = (s + 0x6D2B79F5) >>> 0; let t = s; t = Math.imul(t ^ (t >>> 15), t | 1); t ^= t + Math.imul(t ^ (t >>> 7), t | 61); return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  },
  gauss(r = Math.random) { let u = 0; while (!u) u = r(); return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * r()); },
  /* fast N(0,1) draws from a precomputed table */
  gt: (() => { const T = new Float32Array(1 << 16); for (let i = 0; i < T.length; i++) { let u = 0; while (!u) u = Math.random(); T[i] = Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * Math.random()); } return () => T[(Math.random() * 65536) | 0]; })(),
  softmax(xs) { const m = Math.max(...xs), e = xs.map(x => Math.exp(x - m)), s = e.reduce((a, b) => a + b, 0); return e.map(v => v / s); },
  tw: v => new Tween(v),

  svg(tag, attrs = {}, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) {
      const v = attrs[k]; if (v == null) continue;
      if (k === 'text') e.textContent = v; else if (k === 'cls') e.setAttribute('class', v); else e.setAttribute(k, v);
    }
    if (parent) parent.appendChild(e);
    return e;
  },
  html(tag, attrs = {}, parent) {
    const e = document.createElement(tag);
    for (const k in attrs) {
      const v = attrs[k]; if (v == null) continue;
      if (k === 'text') e.textContent = v; else if (k === 'html') e.innerHTML = v; else if (k === 'cls') e.className = v;
      else if (k === 'style' && typeof v === 'object') Object.assign(e.style, v); else e.setAttribute(k, v);
    }
    if (parent) parent.appendChild(e);
    return e;
  },
  tex(el, src, display = false) {
    el.dataset.src = src;
    if (window.katex) {
      try { katex.render(src, el, { displayMode: display, throwOnError: false, trust: true, strict: 'ignore', macros: MACROS }); }
      catch (e) { el.textContent = src; }
    } else el.textContent = src;
    el.classList.add('ready');
    return el;
  },
  /* absolutely positioned HTML label inside a .fig, centred on (x, y) */
  label(fig, x, y, content, o = {}) {
    const e = U.html('div', { cls: 'lbl ' + (o.cls || '') }, fig);
    e.style.left = x + 'px'; e.style.top = y + 'px';
    if (o.tex) { e.classList.add('tex'); U.tex(e, content, !!o.display); } else e.innerHTML = content;
    if (o.step != null) e.dataset.step = o.step;
    if (o.until != null) e.dataset.until = o.until;
    if (o.dim != null) e.dataset.dim = o.dim;
    if (o.style) Object.assign(e.style, o.style);
    return e;
  },
  /* round (or square) image thumbnail with two stacked <img> so views can cross-fade */
  thumb(fig, x, y, size, o = {}) {
    const d = U.html('div', { cls: 'thumb' + (o.square ? ' sq' : '') }, fig);
    Object.assign(d.style, { left: x + 'px', top: y + 'px', width: size + 'px', height: size + 'px' });
    const a = U.html('img', { src: IMG[o.img || 'puffin'], draggable: 'false', alt: '' }, d);
    const b = U.html('img', { src: IMG[o.img || 'puffin'], draggable: 'false', alt: '' }, d);
    b.style.opacity = 0;
    if (o.step != null) d.dataset.step = o.step;
    const th = { el: d, a, b, front: a,
      view(v) { // cross-fade to a new augmentation
        const back = th.front === a ? b : a;
        back.style.transition = 'none'; back.style.transform = v.transform; back.style.filter = v.filter;
        void back.offsetWidth; back.style.transition = '';
        back.style.opacity = 1; th.front.style.opacity = 0; th.front = back;
      },
      set(v) { th.front.style.transform = v.transform; th.front.style.filter = v.filter; } };
    return th;
  },
  /* emoji / image tile, positioned with tile.move(x, y) (centre) */
  tile(parent, item, size = 64, o = {}) {
    const t = U.html('div', { cls: 'tile' }, parent);
    t.style.width = t.style.height = size + 'px';
    const inner = U.html('div', { cls: 'in' }, t);
    if (item in IMG) U.html('img', { src: IMG[item], draggable: 'false', alt: '' }, inner);
    else { inner.textContent = item; inner.style.fontSize = Math.round(size * .56) + 'px'; t.style.setProperty('--h', o.hue ?? U.hue(item)); }
    const T = { el: t, inner, size, x: 0, y: 0,
      move(x, y) { T.x = x; T.y = y; t.style.transform = `translate(${(x - size / 2).toFixed(1)}px, ${(y - size / 2).toFixed(1)}px)`; return T; },
      view(v) { inner.style.transform = v.transform; inner.style.filter = v.filter; return T; },
      ring(c) { t.style.boxShadow = c ? `0 0 0 3px var(--card), 0 0 0 6px ${c}, var(--shadow)` : ''; return T; } };
    if (o.step != null) t.dataset.step = o.step;
    return T;
  },
  hue(s) { let h = 0; for (const ch of s) h = (h * 31 + ch.codePointAt(0)) % 360; return h; },
  /* random augmentation as CSS transform + filter */
  view(r = Math.random, k = 1) {
    const s = 1.05 + r() * .85 * k, fx = r() < .5 ? -1 : 1;
    const tx = (r() - .5) * 26 * k, ty = (r() - .5) * 26 * k;
    const hue = Math.round((r() - .5) * 140 * k), sat = (.55 + r() * 1.1).toFixed(2), bri = (.82 + r() * .38).toFixed(2);
    const gray = r() < .2 * k ? 1 : 0, blur = r() < .3 * k ? (.6 + r() * 1.6).toFixed(1) : 0;
    return { transform: `scale(${(s * fx).toFixed(3)}, ${s.toFixed(3)}) translate(${tx.toFixed(1)}%, ${ty.toFixed(1)}%)`,
             filter: `hue-rotate(${hue}deg) saturate(${sat}) brightness(${bri}) grayscale(${gray}) blur(${blur}px)` };
  },
  ident: { transform: 'none', filter: 'none' },
  /* colours */
  mix(a, b, p) { return `color-mix(in oklab, var(${a}) ${(U.clamp(p) * 100).toFixed(1)}%, var(${b}))`; },
  heat(v) { return v >= 0 ? U.mix('--hm-pos', '--hm-mid', Math.pow(U.clamp(v), .85)) : U.mix('--hm-neg', '--hm-mid', Math.pow(U.clamp(-v), .85)); },
  css(name) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); },
  PAL: ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl', '--c-pre', '--ink-3'],
  /* svg shapes */
  trap(parent, cx, cy, w, h1, h2, cls = 'enc') {
    const x0 = cx - w / 2, x1 = cx + w / 2;
    return U.svg('path', { d: `M${x0},${cy - h1 / 2} L${x1},${cy - h2 / 2} L${x1},${cy + h2 / 2} L${x0},${cy + h1 / 2} Z`, cls }, parent);
  },
  path(parent, d, cls = 'edge', o = {}) {
    const p = U.svg('path', { d, cls, 'marker-end': o.arrow ? `url(#${o.arrow === true ? 'ah' : o.arrow})` : null, pathLength: o.draw ? 1 : null }, parent);
    if (o.draw) p.classList.add('draw');
    return p;
  },
  /* moving dots along a path (append to same group so visibility follows) */
  flow(path, o = {}) {
    const n = o.n || 3, speed = o.speed || .3, r = o.r || 3.4, ph = o.phase || 0;
    const g = path.parentNode, dots = [];
    for (let i = 0; i < n; i++) dots.push(U.svg('circle', { r, cls: o.cls || 'flowdot' }, g));
    const K = 120, len = path.getTotalLength();
    const pts = Array.from({ length: K + 1 }, (_, k) => { const p = path.getPointAtLength(len * k / K); return [p.x, p.y]; });
    return { dots, tick(t) {
      for (let i = 0; i < n; i++) {
        const p = ((t / 1000) * speed + i / n + ph) % 1, f = p * K, k = Math.floor(f), a = pts[k], b = pts[Math.min(K, k + 1)], u = f - k;
        dots[i].setAttribute('cx', (a[0] + (b[0] - a[0]) * u).toFixed(1)); dots[i].setAttribute('cy', (a[1] + (b[1] - a[1]) * u).toFixed(1));
        dots[i].setAttribute('opacity', Math.sin(p * Math.PI).toFixed(2));
      }
    } };
  },
  /* heat-map grid; returns {cells, set(i,j,v)} */
  grid(parent, x, y, rows, cols, cell, gap = 2, o = {}) {
    const g = U.svg('g', { cls: o.cls }, parent), cells = [];
    for (let i = 0; i < rows; i++) {
      cells.push([]);
      for (let j = 0; j < cols; j++) cells[i].push(U.svg('rect', { x: x + j * (cell + gap), y: y + i * (cell + gap), width: cell, height: cell, rx: o.rx ?? Math.min(5, cell * .18), cls: 'hm' }, g));
    }
    return { g, cells, set(i, j, v) { cells[i][j].style.fill = U.heat(v); } };
  },
  /* whitening of 2-D point sets (ZCA): returns new array with mean 0, cov I */
  whiten2(P) {
    const n = P.length; let mx = 0, my = 0;
    for (const p of P) { mx += p[0]; my += p[1]; }
    mx /= n; my /= n;
    let a = 0, b = 0, c = 0;
    for (const p of P) { const dx = p[0] - mx, dy = p[1] - my; a += dx * dx; b += dx * dy; c += dy * dy; }
    a /= n - 1; b /= n - 1; c /= n - 1;
    const s = Math.sqrt(Math.max(1e-9, a * c - b * b)), t = Math.sqrt(a + c + 2 * s);
    const r00 = (a + s) / t, r01 = b / t, r11 = (c + s) / t, dd = r00 * r11 - r01 * r01;
    const i00 = r11 / dd, i01 = -r01 / dd, i11 = r00 / dd;
    return P.map(p => { const dx = p[0] - mx, dy = p[1] - my; return [i00 * dx + i01 * dy, i01 * dx + i11 * dy]; });
  },
  cov2(P) {
    const n = P.length; let mx = 0, my = 0;
    for (const p of P) { mx += p[0]; my += p[1]; }
    mx /= n; my /= n;
    let a = 0, b = 0, c = 0;
    for (const p of P) { const dx = p[0] - mx, dy = p[1] - my; a += dx * dx; b += dx * dy; c += dy * dy; }
    return [a / (n - 1), b / (n - 1), c / (n - 1), mx, my];
  },
  /* fire fn every `ms` while slide is live (call inside frame) */
  every(state, key, t, ms, fn) { if (state[key] == null) state[key] = t; if (t - state[key] >= ms) { state[key] = t; fn(); } },
};
window.U = U;

/* ------------------------------------------------- canvas backdrops (Field) */
class Field {
  constructor(cv) {
    this.cv = cv; this.ctx = cv.getContext('2d'); this.mode = cv.dataset.mode || 'drift';
    const b = (cv.dataset.box || '0 0 1600 900').trim().split(/[\s,]+/).map(Number);
    this.box = { x: b[0], y: b[1], w: b[2], h: b[3] };
    this.r = U.rng(+(cv.dataset.seed || 7)); this.hold = cv.dataset.hold === '1'; this.k = 0;
    (this['setup_' + this.mode] || this.setup_drift).call(this);
    Deck.canvases.add(this);
  }
  rx() { return this.box.x + this.r() * this.box.w; }
  ry() { return this.box.y + this.r() * this.box.h; }
  resize() {
    const k = Deck.scale * Math.min(2, window.devicePixelRatio || 1);
    if (Math.abs(k - this.k) < 1e-3) return;
    this.k = k; this.cv.width = Math.round(W * k); this.cv.height = Math.round(H * k);
  }
  pal() {
    if (this._tv !== Deck.themeV) {
      this._tv = Deck.themeV; const c = U.css;
      this.c = { ink3: c('--ink-3'), line: c('--line'), cats: ['--c-pre', '--c-im', '--c-ts', '--c-con', '--c-clu'].map(c),
                 pal: ['--v1', '--v2', '--pos', '--acc', '--rep', '--hl'].map(c), v1: c('--v1'), acc: c('--acc') };
    }
    return this.c;
  }
  frame(t, dt) {
    if (!this.k) this.resize();
    const g = this.ctx; g.setTransform(this.k, 0, 0, this.k, 0, 0); g.clearRect(0, 0, W, H);
    (this['draw_' + this.mode] || this.draw_drift).call(this, g, t, Math.min(dt, 50));
  }
  dot(g, x, y, r) { g.beginPath(); g.arc(x, y, r, 0, 6.2832); g.fill(); }

  /* scattered points that periodically self-organise into clusters */
  setup_cluster() {
    const { x, y, w, h } = this.box, r = this.r, K = 5;
    this.base = Array.from({ length: K }, (_, k) => -Math.PI / 2 + k * 2 * Math.PI / K + (r() - .5) * .5);
    this.pts = Array.from({ length: 175 }, (_, i) => ({ g: i % K, sx: x + r() * w, sy: y + r() * h, vx: (r() - .5) * .025, vy: (r() - .5) * .025,
      ox: U.gauss(r) * 30, oy: U.gauss(r) * 30, ph: r() * 6.28 }));
    this.groups = Array.from({ length: K }, (_, k) => this.pts.filter(p => p.g === k));
  }
  draw_cluster(g, t, dt) {
    const C = this.pal(), { x, y, w, h } = this.box, T = t / 1000;
    if (this.t0 == null) this.t0 = T;
    const cyc = (T - this.t0) % 15;
    const m = this.hold ? 1 : cyc < 3 ? 0 : cyc < 6.5 ? U.ease((cyc - 3) / 3.5) : cyc < 11.5 ? 1 : U.ease(1 - (cyc - 11.5) / 3.5);
    const rot = this.hold ? T * .04 : 0;
    const cen = this.base.map(a => ({ x: x + w / 2 + Math.cos(a + rot) * w * .31, y: y + h / 2 + Math.sin(a + rot) * h * .31 }));
    for (const p of this.pts) {
      p.sx += p.vx * dt; p.sy += p.vy * dt;
      if (p.sx < x || p.sx > x + w) p.vx *= -1; if (p.sy < y || p.sy > y + h) p.vy *= -1;
      const c = cen[p.g], e = U.ease(m);
      p.x = U.lerp(p.sx, c.x + p.ox + 4 * Math.sin(T * .8 + p.ph), e);
      p.y = U.lerp(p.sy, c.y + p.oy + 4 * Math.cos(T * .7 + p.ph), e);
    }
    if (m > .02) {
      g.lineWidth = 1;
      this.groups.forEach((G, k) => {
        g.strokeStyle = C.cats[k];
        for (let i = 0; i < G.length; i++) for (let j = i + 1; j < G.length; j++) {
          const a = G[i], b = G[j], d = Math.hypot(a.x - b.x, a.y - b.y);
          if (d < 52) { g.globalAlpha = m * .28 * (1 - d / 52); g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(b.x, b.y); g.stroke(); }
        }
      });
    }
    for (const p of this.pts) {
      if (m < .98) { g.globalAlpha = .5 * (1 - m); g.fillStyle = C.ink3; this.dot(g, p.x, p.y, 2.8); }
      if (m > .02) { g.globalAlpha = .9 * m; g.fillStyle = C.cats[p.g]; this.dot(g, p.x, p.y, 3.1); }
    }
    g.globalAlpha = 1;
  }

  /* an anisotropic gaussian that keeps getting whitened */
  setup_whiten() { this.pts = Array.from({ length: 280 }, (_, i) => ({ a: U.gauss(this.r), b: U.gauss(this.r), ph: this.r() * 6.28, s: i % 2 })); }
  draw_whiten(g, t) {
    const C = this.pal(), { x, y, w, h } = this.box, cx = x + w / 2, cy = y + h / 2, T = t / 1000;
    const e = .5 - .5 * Math.cos(T * 2 * Math.PI / 10), ang = -.6 + .3 * Math.sin(T / 7);
    const S = Math.min(w, h) * .16, s1 = 1 + 1.7 * e, s2 = 1 / (1 + 1.2 * e), ca = Math.cos(ang), sa = Math.sin(ang);
    g.strokeStyle = C.line; g.lineWidth = 1.5; g.globalAlpha = .9;
    for (const k of [1, 2]) { g.beginPath(); g.ellipse(cx, cy, k * S * s1, k * S * s2, ang, 0, 6.2832); g.stroke(); }
    g.globalAlpha = .5; g.beginPath(); g.moveTo(cx - ca * S * s1 * 2.6, cy - sa * S * s1 * 2.6); g.lineTo(cx + ca * S * s1 * 2.6, cy + sa * S * s1 * 2.6);
    g.moveTo(cx + sa * S * s2 * 2.6, cy - ca * S * s2 * 2.6); g.lineTo(cx - sa * S * s2 * 2.6, cy + ca * S * s2 * 2.6); g.stroke();
    for (const p of this.pts) {
      const u = (p.a + .06 * Math.sin(T * .9 + p.ph)) * s1 * S, v = (p.b + .06 * Math.cos(T * .8 + p.ph)) * s2 * S;
      g.globalAlpha = .75; g.fillStyle = p.s ? C.v1 : C.acc; this.dot(g, cx + ca * u - sa * v, cy + sa * u + ca * v, 2.7);
    }
    g.globalAlpha = 1;
  }

  /* pairs attract, everything repels — contrastive in a nutshell */
  setup_contrast() {
    this.pts = [];
    for (let i = 0; i < 30; i++) {
      const a = { x: this.rx(), y: this.ry(), vx: 0, vy: 0, c: i % 6 }, b = { x: a.x + (this.r() - .5) * 60, y: a.y + (this.r() - .5) * 60, vx: 0, vy: 0, c: i % 6 };
      a.m = b; b.m = a; this.pts.push(a, b);
    }
  }
  draw_contrast(g, t, dt) {
    const C = this.pal(), P = this.pts, { x, y, w, h } = this.box, s = dt / 16.7;
    for (const p of P) { p.fx = (p.m.x - p.x) * .0016; p.fy = (p.m.y - p.y) * .0016; }
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) {
      const a = P[i], b = P[j]; if (a.m === b) continue;
      const dx = a.x - b.x, dy = a.y - b.y, d2 = dx * dx + dy * dy + 900; if (d2 > 50000) continue;
      const f = 7 / d2; a.fx += dx * f; a.fy += dy * f; b.fx -= dx * f; b.fy -= dy * f;
    }
    for (const p of P) {
      p.fx += (Math.max(0, x + 30 - p.x) - Math.max(0, p.x - (x + w - 30))) * .004;
      p.fy += (Math.max(0, y + 30 - p.y) - Math.max(0, p.y - (y + h - 30))) * .004;
      p.vx = (p.vx + p.fx * s) * Math.pow(.92, s); p.vy = (p.vy + p.fy * s) * Math.pow(.92, s);
      p.x += p.vx * s; p.y += p.vy * s;
    }
    if (this.kick == null) this.kick = t;
    if (t - this.kick > 650) { this.kick = t; const p = P[Math.floor(this.r() * P.length)]; p.x = this.rx(); p.y = this.ry(); p.vx = p.vy = 0; }
    g.lineWidth = 1.5;
    for (let i = 0; i < P.length; i += 2) {
      const a = P[i], b = a.m, d = Math.hypot(a.x - b.x, a.y - b.y);
      g.strokeStyle = C.pal[a.c]; g.globalAlpha = .18 + .3 * Math.min(1, d / 200);
      g.beginPath(); g.moveTo(a.x, a.y); g.lineTo(b.x, b.y); g.stroke();
    }
    for (const p of P) { g.globalAlpha = .85; g.fillStyle = C.pal[p.c]; this.dot(g, p.x, p.y, 3.6); }
    g.globalAlpha = 1;
  }

  /* slow constellation */
  setup_drift() { this.pts = Array.from({ length: 70 }, () => ({ x: this.rx(), y: this.ry(), vx: (this.r() - .5) * .03, vy: (this.r() - .5) * .03 })); }
  draw_drift(g, t, dt) {
    const C = this.pal(), { x, y, w, h } = this.box, P = this.pts;
    for (const p of P) { p.x += p.vx * dt; p.y += p.vy * dt; if (p.x < x || p.x > x + w) p.vx *= -1; if (p.y < y || p.y > y + h) p.vy *= -1; }
    g.strokeStyle = C.ink3; g.lineWidth = 1;
    for (let i = 0; i < P.length; i++) for (let j = i + 1; j < P.length; j++) {
      const d = Math.hypot(P[i].x - P[j].x, P[i].y - P[j].y);
      if (d < 150) { g.globalAlpha = .22 * (1 - d / 150); g.beginPath(); g.moveTo(P[i].x, P[i].y); g.lineTo(P[j].x, P[j].y); g.stroke(); }
    }
    g.fillStyle = C.ink3; g.globalAlpha = .5;
    for (const p of P) this.dot(g, p.x, p.y, 2.3);
    g.globalAlpha = 1;
  }
}

/* ------------------------------------------------------------------ engine */
const SECTIONS = window.DECK_SECTIONS || {   // a deck can set its own sections in index.html
  intro: { label: '§1 · Introduction', color: '--acc' },
  tax: { label: '§7 · Taxonomy', color: '--c-pre' },
  im: { label: '§3 · Information maximization', color: '--c-im' },
  con: { label: '§5 · Contrastive methods', color: '--c-con' },
};

const Deck = window.Deck = {
  W, H, hooks: {}, canvases: new Set(), slides: [], live: new Set(),
  scale: 1, themeV: 0, idx: -1, step: 0, t0: null,
  register(id, h) { this.hooks[id] = h; },
};

const $ = s => document.querySelector(s);
let menuEl, notesEl, helpEl, chromeEl, presenter = null;

function stepsOf(s) {
  return Math.max(+s.dataset.steps || 0, 0, ...[...s.querySelectorAll('[data-step]')].map(e => +e.dataset.step || 0));
}

function renderTex(root) {
  root.querySelectorAll('.eq, .tex').forEach(el => {
    if (el.classList.contains('ready')) return;
    U.tex(el, el.dataset.src ?? el.textContent.trim(), el.classList.contains('eq'));
  });
}

function init() {
  const stage = Deck.stage = $('#stage');
  Deck.slides = [...stage.querySelectorAll(':scope > .slide')];
  document.querySelectorAll('img[data-img]').forEach(img => { img.src = (window.IMG || {})[img.dataset.img] || ''; img.draggable = false; });
  renderTex(document);
  Deck.slides.forEach((s, i) => {
    s.dataset.i = i;
    const sec = SECTIONS[s.dataset.sec];
    if (sec && !s.classList.contains('discussion')) s.style.setProperty('--sec', `var(${sec.color})`);
    if (!s.classList.contains('bare') && !s.querySelector('.kicker')) s.prepend(U.html('div', { cls: 'kicker', text: s.dataset.kicker || sec?.label || '' }));
    s.querySelectorAll('.stagger').forEach(g => [...g.children].forEach((c, j) => c.style.setProperty('--i', j)));
    s._steps = stepsOf(s);
    s._fields = [...s.querySelectorAll('canvas.field')].map(c => new Field(c));
  });
  buildChrome(); buildOverlays();
  layout(); addEventListener('resize', layout);
  bindInput();
  const [i, n] = parseHash();
  go(i, n, true);
  addEventListener('hashchange', () => { const [a, b] = parseHash(); if (a !== Deck.idx || b !== Deck.step) via('address bar', () => go(a, b)); });
  requestAnimationFrame(loop);
  setTimeout(preinit, 1200);
  document.body.classList.add('show-hint'); setTimeout(() => document.body.classList.remove('show-hint'), 4000);
}

function layout() {
  const nh = document.body.classList.contains('notes-open') ? Math.round(innerHeight * .28) : 0;
  const vw = innerWidth, vh = innerHeight - nh, s = Math.min(vw / W, vh / H);
  Deck.scale = s;
  Deck.view = { s, tx: (vw - W * s) / 2, ty: (vh - H * s) / 2, vw, vh: innerHeight };   // the window, for slides that bleed past the stage
  Deck.stage.style.transform = `translate(${((vw - W * s) / 2).toFixed(1)}px, ${((vh - H * s) / 2).toFixed(1)}px) scale(${s})`;
  for (const c of Deck.canvases) c.resize();
}

function applySteps(s, n) {
  s.dataset.cur = n;
  s.querySelectorAll('[data-step]').forEach(e => {
    const a = +e.dataset.step, b = e.dataset.until != null ? +e.dataset.until : Infinity;
    e.classList.toggle('shown', n >= a && n <= b);
  });
  s.querySelectorAll('[data-dim]').forEach(e => e.classList.toggle('dimmed', n >= +e.dataset.dim));
}

function initSlide(s) {
  const h = Deck.hooks[s.id];
  if (!h || s._inited) return;
  s._inited = true;
  try { h.init?.(s); } catch (e) { console.error(s.id, e); }
  s._steps = stepsOf(s);
}

/* build every slide's figures during idle time so entering a slide never stalls */
function preinit() {
  const todo = Deck.slides.filter(s => !s._inited && Deck.hooks[s.id]);
  const idle = window.requestIdleCallback || (f => setTimeout(f, 30));
  const nextOne = () => { const s = todo.shift(); if (!s) return; initSlide(s); idle(nextOne); };
  idle(nextOne);
}

/* every slide change remembers what caused it: listed in the snap panel (S) and the console */
Deck.moves = [];
Deck.back = [];                      // where each slide change came from, for "run it back"
let cause = null;
function via(c, fn) { const o = cause; cause = c; try { fn(); } finally { cause = o; } }

function go(i, n = 0, instant = false) {
  i = U.clamp(i | 0, 0, Deck.slides.length - 1);
  const prev = Deck.slides[Deck.idx], next = Deck.slides[i];
  if (prev && prev !== next) {
    if (cause !== 'run it back') { Deck.back.push({ idx: Deck.idx, step: Deck.step }); if (Deck.back.length > 40) Deck.back.shift(); }
    const m = { t: new Date(), from: Deck.idx, to: i, cause: cause || 'other' };
    Deck.moves.unshift(m); Deck.moves.length = Math.min(Deck.moves.length, 12);
    console.info(`slide ${m.from + 1} → ${m.to + 1} by ${m.cause}`);
  }
  if (Deck.t0 == null && !instant) Deck.t0 = performance.now();
  if (prev !== next) {
    const fwd = i > Deck.idx;
    if (prev) {
      prev.classList.remove('active'); prev.classList.toggle('past', fwd);
      Deck.hooks[prev.id]?.leave?.(prev);
      setTimeout(() => {
        if (Deck.slides[Deck.idx] === prev) return;
        Deck.live.delete(prev);
        prev.querySelectorAll('[data-step].shown').forEach(e => e.classList.remove('shown'));
      }, 1000);
    }
    next.classList.add('notrans'); next.classList.toggle('past', !fwd && !!prev); void next.offsetWidth; next.classList.remove('notrans');
    if (instant) next.classList.add('notrans');
    next.classList.remove('past'); next.classList.add('active');
    if (instant) requestAnimationFrame(() => requestAnimationFrame(() => next.classList.remove('notrans')));
    Deck.idx = i; Deck.live.add(next);
    const h = Deck.hooks[next.id];
    initSlide(next);
    Deck.step = U.clamp(n | 0, 0, next._steps);
    applySteps(next, Deck.step);
    try { h?.enter?.(next, Deck.step); h?.step?.(next, Deck.step, -1); } catch (e) { console.error(next.id, e); }
    Deck.stage.classList.toggle('nochrome', next.dataset.chrome === 'off');
    Deck.stage.classList.toggle('bleed', next.dataset.bleed != null);
    manual = false; schedule(Deck.step === 0);
  } else {
    const old = Deck.step; Deck.step = U.clamp(n | 0, 0, next._steps);
    if (old === Deck.step) return;
    if (Deck.step < old) manual = true;
    schedule(!manual && Deck.step > old);
    applySteps(next, Deck.step);
    try { Deck.hooks[next.id]?.step?.(next, Deck.step, old); } catch (e) { console.error(next.id, e); }
  }
  updateChrome();
}

/* builds play by themselves: data-auto="d1 d2 …" is the wait in seconds before each build (one number: every build).
   Any step forward restarts the clock from there; stepping back hands control to the presenter for this visit. */
let autoOn = true, autoAt = null, autoD = 0, manual = false;
try { autoOn = localStorage.getItem('deck-auto') !== '0'; } catch (e) { /* storage unavailable */ }
function autoDelay(s, k) {
  const a = (s.dataset.auto || '').trim().split(/[\s,]+/).filter(Boolean).map(Number);
  return a.length ? a[Math.min(k - 1, a.length - 1)] : 4;
}
function schedule(on) {
  const s = Deck.slides[Deck.idx];
  autoD = on && autoOn && Deck.step < s._steps ? autoDelay(s, Deck.step + 1) : 0;
  autoAt = autoD ? performance.now() + autoD * 1000 : null;
}
function toggleAuto() {
  autoOn = !autoOn;
  try { localStorage.setItem('deck-auto', autoOn ? '1' : '0'); } catch (e) { /* storage unavailable */ }
  schedule(autoOn); updateChrome(); toast(autoOn ? 'Builds play by themselves' : 'Builds wait for you');
}
let toastEl = null, toastT = 0;
function toast(msg, ms = 1800) {
  toastEl.textContent = msg; toastEl.classList.add('on');
  clearTimeout(toastT); toastT = setTimeout(() => toastEl.classList.remove('on'), ms);
}

/* emergency undo: back to the slide (and build) you were on before the last slide change; say it again to keep going back */
function runBack() {
  const b = Deck.back.pop();
  via('run it back', () => (b ? go(b.idx, b.step) : Deck.idx > 0 && go(Deck.idx - 1, Deck.slides[Deck.idx - 1]._steps)));
}

function next() {
  const s = Deck.slides[Deck.idx];
  if (Deck.step < s._steps) go(Deck.idx, Deck.step + 1);
  else if (Deck.idx < Deck.slides.length - 1) go(Deck.idx + 1, 0);
  else s.dispatchEvent(new CustomEvent('deck:end'));       // "next" on the very last build: the last slide may react
}
function prev() { if (Deck.step > 0) go(Deck.idx, Deck.step - 1); else if (Deck.idx > 0) go(Deck.idx - 1, Deck.slides[Deck.idx - 1]._steps); }
function replay() {
  const s = Deck.slides[Deck.idx], h = Deck.hooks[s.id];
  s.querySelectorAll('[data-step].shown').forEach(e => e.classList.remove('shown'));
  Deck.step = 0; void s.offsetWidth; applySteps(s, 0);
  try { h?.enter?.(s, 0); h?.step?.(s, 0, -1); } catch (e) { console.error(e); }
  manual = false; schedule(true); updateChrome();
}
// the deck (or its presenter window) is the window in front: snaps and phrases only count then
const focused = () => document.hasFocus() || !!(presenter && !presenter.closed && presenter.document.hasFocus());
Object.assign(Deck, { go, next, prev, replay, toast, setTheme, via, runBack, focused });

let lastT = 0;
function loop(t) {
  const dt = Math.min(64, t - (lastT || t)); lastT = t; Deck.now = t;
  if (autoAt != null && t >= autoAt) {
    if (document.querySelector('.overlay.open') || document.body.classList.contains('black')) autoAt = t + 500;
    else {                                       // builds only: the timer never leaves the slide; moving on is the presenter's call
      autoAt = null;
      if (Deck.step < Deck.slides[Deck.idx]._steps) { Deck.lastAuto = t; via('auto build', () => go(Deck.idx, Deck.step + 1)); }
    }
  }
  for (const s of Deck.live) {
    const h = Deck.hooks[s.id];
    if (h?.frame && s._inited) { try { h.frame(t, dt, s); } catch (e) { if (!h._err) { h._err = 1; console.error(s.id, e); } } }
    for (const f of s._fields) f.frame(t, dt);
  }
  if (presenter && !presenter.closed && t - (Deck._pt || 0) > 1000) { Deck._pt = t; updatePresenter(); }
  requestAnimationFrame(loop);
}

/* ------------------------------------------------------------- chrome / ui */
function titleOf(s) { return s.dataset.title || s.querySelector('h1, h2')?.textContent.trim() || s.id; }

function buildChrome() {
  chromeEl = U.html('div', { id: 'chrome' }, Deck.stage);
  const prog = U.html('div', { id: 'progress' }, chromeEl);
  Deck.groups = [];
  Deck.slides.forEach((s, i) => {
    const sec = s.dataset.sec || 'intro', last = Deck.groups[Deck.groups.length - 1];
    if (!last || last.sec !== sec) Deck.groups.push({ sec, from: i, n: 1 }); else last.n++;
  });
  Deck.groups.forEach(g => {
    g.el = U.html('div', { cls: 'seg' }, prog); g.el.style.setProperty('--n', g.n);
    g.el.style.setProperty('--c', `var(${SECTIONS[g.sec]?.color || '--ink-3'})`);
    U.html('i', {}, g.el);
  });
  const c = U.html('div', { id: 'counter', title: 'Overview (o)' }, chromeEl);
  Deck.dots = U.html('div', { id: 'stepdots' }, c);
  Deck.count = U.html('span', {}, c);
  c.addEventListener('click', e => { e.stopPropagation(); toggle('menu'); });
}

function updateChrome() {
  const i = Deck.idx, s = Deck.slides[i];
  Deck.groups.forEach(g => g.el.style.setProperty('--p', i >= g.from + g.n ? 1 : i < g.from ? 0 : (i - g.from + 1) / g.n));
  Deck.count.textContent = `${String(i + 1).padStart(2, '0')} / ${Deck.slides.length}`;
  Deck.dots.innerHTML = '';
  if (s._steps > 0) for (let k = 1; k <= s._steps; k++) {
    const b = U.html('b', { cls: k <= Deck.step ? 'on' : '' }, Deck.dots);
    if (k === Deck.step + 1 && autoAt != null) { b.classList.add('pending'); b.style.setProperty('--d', ((autoAt - performance.now()) / 1000).toFixed(2) + 's'); }
  }
  history.replaceState(null, '', `#${i + 1}${Deck.step ? '.' + Deck.step : ''}`);
  notesEl.querySelector('.inner').innerHTML = notesHTML(i);
  menuEl.querySelectorAll('button').forEach(b => b.classList.toggle('cur', +b.dataset.i === i));
  updatePresenter();
}

function notesHTML(i) {
  const s = Deck.slides[i], nx = Deck.slides[i + 1];
  const n = s.querySelector('aside.notes');
  return `<div class="meta"><span>${i + 1}/${Deck.slides.length} · ${titleOf(s)}</span><span>build ${Deck.step}/${s._steps}</span>${nx ? `<span>next: ${titleOf(nx)}</span>` : ''}</div>` + (n ? n.innerHTML : '<p class="muted">No notes.</p>');
}

function buildOverlays() {
  menuEl = U.html('div', { id: 'menu', cls: 'overlay' }, document.body);
  const top = U.html('div', { cls: 'top' }, menuEl);
  U.html('h2', { text: 'Overview' }, top);
  U.html('span', { cls: 'hint', text: 'click a slide · esc to close' }, top);
  Deck.groups.forEach(g => {
    U.html('h3', { text: SECTIONS[g.sec]?.label || g.sec }, menuEl);
    const grid = U.html('div', { cls: 'grid' }, menuEl);
    for (let i = g.from; i < g.from + g.n; i++) {
      const b = U.html('button', { 'data-i': i }, grid);
      U.html('span', { cls: 'n', text: String(i + 1).padStart(2, '0') }, b);
      U.html('span', { text: titleOf(Deck.slides[i]) }, b);
      b.addEventListener('click', e => { e.stopPropagation(); toggle('menu', false); via('overview', () => go(i, 0)); });
    }
  });
  notesEl = U.html('div', { id: 'notes' }, document.body);
  U.html('div', { cls: 'inner' }, notesEl);
  helpEl = U.html('div', { id: 'help', cls: 'overlay' }, document.body);
  helpEl.innerHTML = `<div class="box"><h3 style="margin-top:0">Keys</h3><table>
    <tr><td><kbd>→</kbd> <kbd>space</kbd> <kbd>click</kbd> <span class="snapk">snap</span></td><td>next build / slide</td></tr>
    <tr><td><kbd>←</kbd></td><td>back</td></tr>
    <tr><td><kbd>shift</kbd>+<kbd>←/→</kbd></td><td>previous / next slide</td></tr>
    <tr><td><kbd>o</kbd></td><td>overview</td></tr>
    <tr><td><kbd>n</kbd></td><td>speaker notes (drawer)</td></tr>
    <tr><td><kbd>p</kbd></td><td>presenter window (notes, timer)</td></tr>
    <tr><td><kbd>f</kbd></td><td>fullscreen</td></tr>
    <tr><td><kbd>t</kbd></td><td>light / dark theme</td></tr>
    <tr><td><kbd>b</kbd></td><td>blackout</td></tr>
    <tr><td><kbd>r</kbd></td><td>replay current slide</td></tr>
    <tr><td><kbd>a</kbd></td><td>builds play by themselves / wait</td></tr>
    <tr><td><kbd>s</kbd></td><td>listen for finger snaps and the words “next slide”, “run it back” (undo the last slide change), “dark mode please”, “light mode please”, “let’s pause here” / “let’s continue” (microphone)</td></tr>
    <tr><td><kbd>S</kbd></td><td>snap calibration</td></tr>
    <tr><td><kbd>?</kbd></td><td>this help</td></tr></table></div>`;
  helpEl.addEventListener('click', () => toggle('help', false));
  U.html('div', { id: 'black' }, document.body).addEventListener('click', () => document.body.classList.remove('black'));
  U.html('div', { id: 'hint', text: 'press ? for keys' }, document.body);
  toastEl = U.html('div', { id: 'toast' }, document.body);
}

function toggle(which, force) {
  const el = which === 'menu' ? menuEl : helpEl;
  const open = force ?? !el.classList.contains('open');
  el.classList.toggle('open', open);
  if (open && which === 'menu') menuEl.querySelector('button.cur')?.scrollIntoView({ block: 'center' });
}

function toggleNotes() { document.body.classList.toggle('notes-open'); layout(); }
function setTheme(t) {
  const r = document.documentElement;
  if (r.dataset.theme === t) return;
  r.dataset.theme = t;
  try { localStorage.setItem('deck-theme', t); } catch (e) { /* storage unavailable */ }
  Deck.themeV++;
}
function toggleTheme() {
  const cur = document.documentElement.dataset.theme || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light');
  setTheme(cur === 'dark' ? 'light' : 'dark');
}
function toggleFull() { if (!document.fullscreenElement) document.documentElement.requestFullscreen?.(); else document.exitFullscreen?.(); }

function onKey(e) {
  if (e.target?.closest?.('input, textarea, select')) return;
  if (e.metaKey || e.ctrlKey || e.altKey) return;
  const k = e.key;
  if (menuEl.classList.contains('open') || helpEl.classList.contains('open')) {
    if (k === 'Escape' || k === 'o' || k === '?') { toggle('menu', false); toggle('help', false); e.preventDefault(); }
    return;
  }
  const K = 'key ' + (k === ' ' ? 'space' : k);
  if (['ArrowRight', 'ArrowDown', ' ', 'PageDown', 'Enter'].includes(k)) { e.preventDefault(); via(K, () => (e.shiftKey && k !== ' ' ? go(Deck.idx + 1, 0) : next())); }
  else if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(k)) { e.preventDefault(); via(K, () => (e.shiftKey ? go(Deck.idx - 1, 0) : prev())); }
  else if (k === 'Home') via(K, () => go(0, 0));
  else if (k === 'End') via(K, () => go(Deck.slides.length - 1, 0));
  else if (k === 'o' || k === 'm') toggle('menu');
  else if (k === '?' || k === 'h') toggle('help');
  else if (k === 'n') toggleNotes();
  else if (k === 'p') openPresenter();
  else if (k === 'f') toggleFull();
  else if (k === 't') toggleTheme();
  else if (k === 'b' || k === '.') document.body.classList.toggle('black');
  else if (k === 'r') replay();
  else if (k === 'a') toggleAuto();
  else if (k === 's') Deck.snap?.toggle();
  else if (k === 'S') Deck.snap?.panel();
}

function bindInput() {
  addEventListener('keydown', onKey);
  let focusAt = -1e9;
  addEventListener('focus', () => { focusAt = performance.now(); });
  Deck.stage.addEventListener('click', e => {
    if (e.target.closest('a, button, input, label, select, .no-advance')) return;
    if (Deck.snap?.state === 'on') return;                 // presenting by snap and voice: a click (trackpad, focusing) is never a command
    if (performance.now() - focusAt < 500) return;         // the click that brought the window back
    via('click', next);
  });
  let tx = null, ty = null;
  addEventListener('touchstart', e => { tx = e.touches[0].clientX; ty = e.touches[0].clientY; }, { passive: true });
  addEventListener('touchend', e => {
    if (tx == null) return;
    const dx = e.changedTouches[0].clientX - tx, dy = e.changedTouches[0].clientY - ty;
    if (Math.abs(dx) > 50 && Math.abs(dx) > Math.abs(dy)) via('swipe', dx < 0 ? next : prev);
    tx = null;
  }, { passive: true });
}

function parseHash() {
  const m = location.hash.match(/^#(\d+)(?:\.(\d+))?/);
  return m ? [+m[1] - 1, +(m[2] || 0)] : [0, 0];
}

/* -------------------------------------------------------- presenter window */
function openPresenter() {
  if (presenter && !presenter.closed) { presenter.focus(); return; }
  presenter = window.open('', 'deck-presenter', 'width=980,height=680');
  if (!presenter) return;
  const d = presenter.document;
  d.open();
  d.write(`<!doctype html><html><head><meta charset="utf-8"><title>Presenter</title><style>
    body{margin:0;font:17px/1.55 system-ui,-apple-system,sans-serif;background:#16181d;color:#e9e7e2;padding:22px 30px}
    .top{display:flex;justify-content:space-between;align-items:baseline;gap:20px;border-bottom:1px solid #2d3139;padding-bottom:12px}
    .t{font:30px/1.2 Georgia,serif}.m{font:13px ui-monospace,Menlo,monospace;color:#8b909a}
    .clock{font:600 34px ui-monospace,Menlo,monospace;color:#f2c14e}
    .notes{margin-top:14px;font-size:19px}.notes ul{padding-left:1.2em}.next{margin-top:18px;color:#8b909a;font:14px ui-monospace,Menlo,monospace}
    .dots{display:flex;gap:6px;margin-top:8px}.dots b{width:9px;height:9px;border-radius:50%;background:#2d3139}.dots b.on{background:#9aa0aa}
    button{background:#23262d;color:#ddd;border:1px solid #333842;border-radius:8px;padding:6px 12px;font:13px ui-monospace,Menlo,monospace;cursor:pointer}
  </style></head><body><div class="top"><div><div class="m" id="idx"></div><div class="t" id="title"></div><div class="dots" id="dots"></div></div>
  <div style="text-align:right"><div class="clock" id="clock">00:00</div><button id="reset">reset timer</button></div></div>
  <div class="notes" id="notes"></div><div class="next" id="next"></div></body></html>`);
  d.close();
  presenter.addEventListener('keydown', onKey);
  d.getElementById('reset').addEventListener('click', () => { Deck.t0 = performance.now(); updatePresenter(); });
  updatePresenter();
}

function updatePresenter() {
  if (!presenter || presenter.closed) return;
  const d = presenter.document, i = Deck.idx, s = Deck.slides[i], nx = Deck.slides[i + 1];
  if (!d.getElementById('title')) return;
  d.getElementById('idx').textContent = `${i + 1} / ${Deck.slides.length} · build ${Deck.step}/${s._steps}`;
  d.getElementById('title').textContent = titleOf(s);
  d.getElementById('dots').innerHTML = Array.from({ length: s._steps }, (_, k) => `<b class="${k < Deck.step ? 'on' : ''}"></b>`).join('');
  d.getElementById('notes').innerHTML = s.querySelector('aside.notes')?.innerHTML || '<p style="color:#777">No notes.</p>';
  d.getElementById('next').textContent = nx ? `next → ${titleOf(nx)}` : 'last slide';
  const sec = Deck.t0 == null ? 0 : Math.floor((performance.now() - Deck.t0) / 1000);
  d.getElementById('clock').textContent = `${String(Math.floor(sec / 60)).padStart(2, '0')}:${String(sec % 60).padStart(2, '0')}`;
}

try { const th = localStorage.getItem('deck-theme'); if (th) document.documentElement.dataset.theme = th; } catch (e) { /* storage unavailable */ }
document.addEventListener('DOMContentLoaded', init);
})();
