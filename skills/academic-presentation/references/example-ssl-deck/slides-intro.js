/* ==========================================================================
   slides-intro.js — §1 introduction and §7 taxonomy
   ========================================================================== */
(() => {
'use strict';
const { svg, label, path, trap, flow } = U;

/* ---------------------------------------------------------------- rep -- */
Deck.register('rep', (() => {
  const IX = 30, IY = 70, IS = 340;
  const E = { x0: 470, x1: 760, t0: 70, b0: 410, t1: 190, b1: 290 };
  const VX = 850, CH = 32, CG = 8, NC = 8, VY0 = 240 - (NC * (CH + CG) - CG) / 2;
  let P = [], cells = [];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      svg('image', { href: IMG.puffin, x: IX, y: IY, width: IS, height: IS, preserveAspectRatio: 'xMidYMid slice' }, g);
      const pg = svg('g', { cls: 'pixgrid' }, g);
      for (let i = 1; i < 18; i++) {
        const o = IX + i * IS / 18, q = IY + i * IS / 18;
        svg('line', { x1: o, y1: IY, x2: o, y2: IY + IS }, pg); svg('line', { x1: IX, y1: q, x2: IX + IS, y2: q }, pg);
      }
      svg('rect', { x: IX, y: IY, width: IS, height: IS, cls: 'frame' }, g);
      svg('path', { d: `M${E.x0},${E.t0} L${E.x1},${E.t1} L${E.x1},${E.b1} L${E.x0},${E.b0} Z`, cls: 'enc' }, g);
      label(fig, (E.x0 + E.x1) / 2 - 20, 240, 'f_\\theta', { tex: true, cls: 'huge' });
      label(fig, (E.x0 + E.x1) / 2, 462, 'encoder', { cls: 'mono' });
      label(fig, IX + IS / 2, 462, 'x\\in\\R^{H\\times W\\times C}', { tex: true });
      for (let j = 0; j < NC; j++) cells.push(svg('rect', { x: VX, y: VY0 + j * (CH + CG), width: 46, height: CH, rx: 6, cls: 'hm' }, g));
      label(fig, VX + 23, 462, 'y\\in\\R^{d}', { tex: true });
      const r = U.rng(5), dg = svg('g', {}, g);
      for (let i = 0; i < 90; i++) P.push({
        el: svg('circle', { r: 3.2, cls: 'f-ink3' }, dg), c: 'f-ink3',
        sx: IX + 20 + r() * (IS - 40), sy: IY + 20 + r() * (IS - 40),
        ey: E.t0 + 24 + r() * (E.b0 - E.t0 - 48), oy: E.t1 + 12 + r() * (E.b1 - E.t1 - 24),
        keep: r() < .28, cell: Math.floor(r() * NC), ph: r(), sp: .2 + r() * .05,
      });
    },
    frame(t) {
      const T = t / 1000;
      for (const p of P) {
        const u = (T * p.sp + p.ph) % 1; let x, y, a = 1, c;
        if (u < .3) { const k = U.ease(u / .3); x = U.lerp(p.sx, E.x0, k); y = U.lerp(p.sy, p.ey, k); a = U.smooth(0, .05, u); c = 'f-ink3'; }
        else if (u < .7) {
          const k = (u - .3) / .4; x = U.lerp(E.x0, E.x1, k); y = U.lerp(p.ey, p.oy, U.ease(k));
          c = p.keep ? 'f-acc' : 'f-neg'; if (!p.keep) { a = 1 - U.smooth(.36, .58, u); y += (u - .3) * 60; }
        } else if (!p.keep) { a = 0; x = E.x1; y = p.oy; c = 'f-neg'; }
        else { const k = U.ease((u - .7) / .3); x = U.lerp(E.x1, VX + 23, k); y = U.lerp(p.oy, VY0 + p.cell * (CH + CG) + CH / 2, k); a = 1 - U.smooth(.95, 1, u); c = 'f-acc'; }
        p.el.setAttribute('cx', x.toFixed(1)); p.el.setAttribute('cy', y.toFixed(1)); p.el.setAttribute('opacity', a.toFixed(2));
        if (c !== p.c) { p.c = c; p.el.setAttribute('class', c); }
      }
      cells.forEach((c, j) => { c.style.fill = U.heat(.62 * Math.sin(T * .7 + j * 1.3) + .3 * Math.sin(T * 1.13 + j * 2.1)); });
    },
  };
})());

/* ---------------------------------------------------------------- ssl -- */
Deck.register('ssl', (() => {
  let rot = 0, tagB, imB, lastT = null;
  const ya = 120, yb = 372;
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const lane = (y, step, tagText, tagNote, c) => {
        const G = svg('g', step ? { 'data-step': step } : {}, g);
        path(G, `M196,${y} L286,${y}`, 'edge', { arrow: true });
        trap(G, 370, y, 150, 116, 66);
        path(G, `M452,${y} L560,${y}`, 'edge', { arrow: true });
        const L = label(fig, 370, y, 'f_\\theta', { tex: true, cls: 'big', step });
        const th = U.thumb(fig, 110, y, 156, { square: true, step });
        const tag = U.html('div', { cls: 'tag', text: tagText }, fig);
        Object.assign(tag.style, { left: '660px', top: y + 'px', '--c': `var(${c})` });
        if (step) tag.dataset.step = step;
        label(fig, 660, y - 64, tagNote, { cls: 'mono', step });
        return { G, th, tag, L };
      };
      label(fig, 0, 18, 'supervised', { cls: 'mono l' });
      label(fig, 0, 270, 'self-supervised', { cls: 'mono l', step: 1 });
      const A = lane(ya, 0, '“puffin”', 'label from a human', '--ink-3');
      const B = lane(yb, 1, '0°', 'label from the data itself', '--acc');
      tagB = B.tag; imB = B.th.a;
      // human icon
      const hg = svg('g', {}, g);
      svg('circle', { cx: 790, cy: ya - 14, r: 12, cls: 'node' }, hg);
      svg('path', { d: `M768,${ya + 26} Q768,${ya + 4} 790,${ya + 4} Q812,${ya + 4} 812,${ya + 26} Z`, cls: 'node' }, hg);
      // derive-target arc
      const arc = svg('g', { 'data-step': 1 }, g);
      path(arc, `M110,${yb + 84} C110,${yb + 170} 660,${yb + 170} 660,${yb + 40}`, 'edge acc dash', { arrow: 'ah-acc' });
    },
    enter() { rot = 0; lastT = null; imB.style.transform = 'none'; tagB.textContent = '0°'; },
    frame(t) {
      if (lastT == null) lastT = t;
      if (t - lastT > 2000) {
        lastT = t; const opts = [90, 180, 270].map(d => (rot + d));
        rot = opts[Math.floor(Math.random() * 3)];
        imB.style.transform = `rotate(${rot}deg)`;
        tagB.classList.add('swap');
        setTimeout(() => { tagB.textContent = `${((rot % 360) + 360) % 360}°`; tagB.classList.remove('swap'); }, 450);
      }
    },
  };
})());

/* ------------------------------------------------------------ anatomy -- */
Deck.register('anatomy', (() => {
  const Y = [150, 420], flows = [], views = [];
  let encs = [], lastT = null, r = U.rng(31);
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      const G = k => svg('g', { 'data-step': k }, g);
      const g1 = G(1), g2 = G(2), g3 = G(3), g4 = G(4);
      [g3, g4].forEach(x => x.dataset.dim = 5);
      label(fig, 330, 34, 'view', { cls: 'mono', step: 1 });
      label(fig, 600, 34, 'represent', { cls: 'mono', step: 2 });
      label(fig, 890, 34, 'project', { cls: 'mono', step: 3, dim: 5 });
      label(fig, 1195, 34, 'loss', { cls: 'mono', step: 4, dim: 5 });
      U.thumb(fig, 80, 285, 116);
      label(fig, 80, 370, 'x', { tex: true });
      Y.forEach((y, j) => {
        const sup = `^{(${j + 1})}`;
        flows.push(flow(path(g1, `M142,285 C214,285 214,${y} 274,${y}`, 'edge', { arrow: true }), { n: 2 }));
        const vc = j ? 'pos' : 'v1';
        label(fig, 214, j ? 470 : 100, `t${sup}\\sim\\T`, { tex: true, step: 1, cls: 'c-' + vc });
        views.push(U.thumb(fig, 330, y, 100, { step: 1 }));
        flows.push(flow(path(g2, `M386,${y} L436,${y}`, 'edge', { arrow: true }), { n: 1 }));
        encs.push(trap(g2, 510, y, 140, 112, 64));
        label(fig, 510, y, 'f_\\theta', { tex: true, cls: 'big', step: 2 });
        flows.push(flow(path(g2, `M584,${y} L638,${y}`, 'edge', { arrow: true }), { n: 1 }));
        svg('circle', { cx: 672, cy: y, r: 31, cls: 'node ' + vc }, g2);
        label(fig, 672, y, `y${sup}`, { tex: true, step: 2, cls: 'c-' + vc });
        flows.push(flow(path(g3, `M706,${y} L758,${y}`, 'edge', { arrow: true }), { n: 1 }));
        trap(g3, 820, y, 110, 66, 44, 'enc acc');
        label(fig, 820, y, 'g_\\phi', { tex: true, step: 3, dim: 5 });
        flows.push(flow(path(g3, `M878,${y} L926,${y}`, 'edge', { arrow: true }), { n: 1 }));
        svg('circle', { cx: 960, cy: y, r: 31, cls: 'node ' + vc }, g3);
        label(fig, 960, y, `z${sup}`, { tex: true, step: 3, dim: 5, cls: 'c-' + vc });
        flows.push(flow(path(g4, j ? `M994,420 C1066,420 1060,300 1116,296` : `M994,150 C1066,150 1060,270 1116,274`, 'edge', { arrow: true }), { n: 2 }));
      });
      path(g2, 'M510,212 L510,358', 'edge dash line');
      label(fig, 510, 285, 'shared weights', { cls: 'mono pill', step: 2 });
      svg('rect', { x: 1120, y: 250, width: 150, height: 70, rx: 14, cls: 'lossbox' }, g4);
      label(fig, 1195, 285, '\\Lc', { tex: true, cls: 'big', step: 4, dim: 5 });
      // after training
      const g5 = G(5);
      path(g5, 'M672,454 L672,512', 'edge pos', { arrow: 'ah-pos' });
      const ds = U.html('div', { cls: 'abs chips', 'data-step': 5 }, fig);
      Object.assign(ds.style, { left: '672px', top: '528px', translate: '-50% 0' });
      ds.innerHTML = '<span class="chip ok">classification</span><span class="chip ok">detection</span><span class="chip ok">segmentation</span>';
      label(fig, 1040, 520, 'training only → discarded', { cls: 'mono c-rep', step: 5 });
    },
    step(s, n) { encs.forEach(e => e.classList.toggle('glow', n >= 5)); },
    frame(t) {
      flows.forEach(f => f.tick(t));
      if (lastT == null || t - lastT > 3200) { lastT = t; views.forEach(v => v.view(U.view(r, .9))); }
    },
  };
})());

/* ---------------------------------------------------------------- sim -- */
Deck.register('sim', (() => {
  const C = [310, 300], R = 200;
  let E = {}, cosEl, nseEl;
  const P = (a, L) => [C[0] + L * Math.cos(a), C[1] - L * Math.sin(a)];
  return {
    init(s) {
      const fig = s.querySelector('.fig'), g = fig.querySelector('svg');
      svg('circle', { cx: C[0], cy: C[1], r: R, cls: 'panel' }, g);
      svg('line', { x1: C[0] - R - 30, y1: C[1], x2: C[0] + R + 30, y2: C[1], cls: 'edge line thin' }, g);
      svg('line', { x1: C[0], y1: C[1] - R - 30, x2: C[0], y2: C[1] + R + 30, cls: 'edge line thin' }, g);
      E.arc = svg('path', { cls: 'edge thin' }, g);
      E.ext = svg('line', { cls: 'edge pos dash thin' }, g);
      E.chord = svg('line', { cls: 'edge rep', 'stroke-width': 4, 'data-step': 1 }, g);
      E.v = svg('line', { cls: 'edge v1', 'stroke-width': 3, 'marker-end': 'url(#ah-v1)' }, g);
      E.w = svg('line', { cls: 'edge pos', 'stroke-width': 3, 'marker-end': 'url(#ah-pos)' }, g);
      E.pv = svg('circle', { r: 7, cls: 'f-v1' }, g); E.pw = svg('circle', { r: 7, cls: 'f-pos' }, g);
      svg('circle', { cx: C[0], cy: C[1], r: 4, cls: 'f-ink3' }, g);
      E.lv = label(fig, 0, 0, 'v', { tex: true, cls: 'big c-v1' });
      E.lw = label(fig, 0, 0, 'w', { tex: true, cls: 'big c-pos' });
      E.lt = label(fig, 0, 0, '\\theta', { tex: true });
      label(fig, C[0], C[1] + R + 54, 'unit circle', { cls: 'mono' });
      cosEl = s.querySelector('#sim-cos'); nseEl = s.querySelector('#sim-nse');
    },
    frame(t) {
      const T = t / 1000, a1 = .2 + .22 * Math.sin(T * .41), th = 1.35 + 1.15 * Math.sin(T * .33), a2 = a1 + th;
      const set = (el, o) => { for (const k in o) el.setAttribute(k, o[k].toFixed ? o[k].toFixed(1) : o[k]); };
      const v = P(a1, R * 1.32), w = P(a2, R * .66), uv = P(a1, R), uw = P(a2, R);
      set(E.v, { x1: C[0], y1: C[1], x2: v[0], y2: v[1] }); set(E.w, { x1: C[0], y1: C[1], x2: w[0], y2: w[1] });
      set(E.ext, { x1: w[0], y1: w[1], x2: uw[0], y2: uw[1] });
      set(E.pv, { cx: uv[0], cy: uv[1] }); set(E.pw, { cx: uw[0], cy: uw[1] });
      set(E.chord, { x1: uv[0], y1: uv[1], x2: uw[0], y2: uw[1] });
      const ra = 58, A = P(a1, ra), B = P(a2, ra);
      E.arc.setAttribute('d', `M${A[0].toFixed(1)},${A[1].toFixed(1)} A${ra},${ra} 0 0 0 ${B[0].toFixed(1)},${B[1].toFixed(1)}`);
      const m = P((a1 + a2) / 2, 86); Object.assign(E.lt.style, { left: m[0] + 'px', top: m[1] + 'px' });
      const lv = P(a1, R * 1.32 + 28), lw = P(a2, R * .66 + 30);
      Object.assign(E.lv.style, { left: lv[0] + 'px', top: lv[1] + 'px' }); Object.assign(E.lw.style, { left: lw[0] + 'px', top: lw[1] + 'px' });
      const c = Math.cos(th); cosEl.textContent = (c >= 0 ? ' ' : '') + c.toFixed(2); nseEl.textContent = (2 - 2 * c).toFixed(2);
    },
  };
})());

/* ------------------------------------------------------------ taxonomy -- */
const CATS = [
  { k: 'pre', c: '--c-pre', name: 'Pretext task', x: 150, items: ['Autoencoder', 'RotNet', 'Jigsaw', 'MAE'] },
  { k: 'con', c: '--c-con', name: 'Contrastive', x: 445, items: ['SimCLR', 'MoCo / v2', 'CPC / v2', 'CMC', 'PIRL'] },
  { k: 'im', c: '--c-im', name: 'Information max.', x: 735, items: ['Barlow Twins', 'VICReg', 'WMSE', 'SimSiam'] },
  { k: 'ts', c: '--c-ts', name: 'Teacher–student', x: 1015, items: ['BYOL', 'DINO', 'EsViT'] },
  { k: 'clu', c: '--c-clu', name: 'Clustering', x: 1275, items: ['DeepCluster', 'SeLa', 'SwAV'] },
];

Deck.register('tax-tree', {
  init(s) {
    const g = s.querySelector('.fig svg');
    const tint = c => `fill:color-mix(in oklab, var(${c}) 11%, var(--card));stroke:var(${c});stroke-width:2`;
    const focus = svg('g', { 'data-step': 4 }, g);
    svg('rect', { x: 318, y: 118, width: 545, height: 392, rx: 22, cls: 'f-none s-ink3', 'stroke-width': 1.5, 'stroke-dasharray': '6 7' }, focus);
    svg('text', { x: 590, y: 494, text: 'TODAY', 'text-anchor': 'middle', cls: 'f-ink', 'letter-spacing': '3', 'font-weight': 600 }, focus);
    [[18, 264, 150], [887, 516, 1145]].forEach(([x, w, cx]) => {
      svg('rect', { x, y: 118, width: w, height: 392, rx: 22, cls: 'f-none s-line', 'stroke-width': 1.5, 'stroke-dasharray': '6 7' }, focus);
      svg('text', { x: cx, y: 494, text: 'NEXT TALK', 'text-anchor': 'middle', cls: 'f-ink3', 'letter-spacing': '3' }, focus);
    });
    svg('rect', { x: 554, y: 8, width: 300, height: 56, rx: 14, cls: 'node' }, g);
    svg('text', { x: 704, y: 37, text: 'Representation learning', cls: 't-root' }, g);
    const PY = i => 262 + i * 52;
    CATS.forEach((c, ci) => {
      const off = !['con', 'im'].includes(c.k), dim = off ? 4 : null, x = c.x;
      const eg = svg('g', { 'data-step': 1, 'data-dim': dim, cls: off ? 'soft' : null }, g);
      path(eg, `M704,64 C704,104 ${x},100 ${x},140`, 'edge thin', { draw: true });
      svg('rect', { x: x - 118, y: 140, width: 236, height: 60, rx: 14, style: tint(c.c) }, eg);
      svg('text', { x, y: 171, text: c.name, cls: 't-cat', style: `fill:var(${c.c})` }, eg);
      const last = PY(c.items.length - 1), tx = x - 118;
      const tg = svg('g', { 'data-step': 2, 'data-dim': dim, cls: off ? 'soft' : null }, g);
      path(tg, `M${x},200 V214 Q${x},222 ${x - 8},222 H${tx + 8} Q${tx},222 ${tx},230 V${last}` + c.items.map((_, i) => ` M${tx},${PY(i)} H${x - 98}`).join(''), 'edge thin', { draw: true });
      c.items.forEach((it, i) => {
        const skip = it === 'PIRL' || it === 'SimSiam';
        const pg = svg('g', { 'data-step': 2, 'data-dim': off || skip ? 4 : null, cls: off ? 'soft' : null, style: `transition-delay:${(ci * 5 + i) * 45}ms` }, g);
        svg('rect', { x: x - 98, y: PY(i) - 19, width: 196, height: 38, rx: 19, cls: 'node', 'stroke-width': 1.5 }, pg);
        svg('text', { x, y: PY(i) + 1, text: it, cls: 't-pill' }, pg);
      });
    });
    // multi-membership edges
    const cross = (d, c, dim) => { const cg = svg('g', { 'data-step': 3, 'data-dim': dim }, g); svg('path', { d, cls: 'edge dash', style: `stroke:var(${c})`, 'stroke-width': 2 }, cg); return cg; };
    cross(`M32,${PY(3)} V524 Q32,536 44,536 H433 Q445,536 445,524 V${PY(4) + 19}`, '--c-pre', 4);
    cross(`M617,${PY(2)} H545`, '--c-im'); cross(`M617,${PY(3)} H545`, '--c-im');
    [[445 + 82, PY(2), '--c-im'], [445 + 82, PY(3), '--c-im'], [445 + 82, PY(4), '--c-pre']].forEach(([x, y, c], i) => {
      svg('circle', { cx: x, cy: y, r: 5, style: `fill:var(${c})`, 'data-step': 3, 'data-dim': i === 2 ? 4 : null }, g);
    });
  },
});

/* five families: tiny looping mechanisms */
Deck.register('tax-fam', (() => {
  const A = {};
  return {
    init(s) {
      const sv = [...s.querySelectorAll('.fam-anim')];
      // 1 pretext: rotation
      {
        const g = sv[0], d = svg('defs', {}, g), cp = svg('clipPath', { id: 'fam-clip' }, d);
        svg('rect', { x: 30, y: 30, width: 110, height: 110, rx: 14 }, cp);
        const rg = svg('g', {}, g);
        svg('image', { href: IMG.puffin, x: 30, y: 30, width: 110, height: 110, 'clip-path': 'url(#fam-clip)', preserveAspectRatio: 'xMidYMid slice' }, rg);
        svg('path', { d: 'M152,85 L178,85', cls: 'edge', 'marker-end': 'url(#ah)' }, g);
        const tx = svg('text', { x: 212, y: 94, text: '0°', 'text-anchor': 'middle', style: 'font:600 30px var(--serif);fill:var(--c-pre)' }, g);
        A.pre = { rg, tx, a: U.tw(0), last: 0 };
      }
      // 2 infomax: decorrelating cloud
      {
        const g = sv[1], r = U.rng(2), pts = [];
        for (let i = 0; i < 70; i++) pts.push({ a: U.gauss(r), b: U.gauss(r), el: svg('circle', { r: 3, style: 'fill:var(--c-im);opacity:.8' }, g) });
        A.im = { pts, ell: svg('ellipse', { cx: 120, cy: 85, cls: 'f-none s-line', 'stroke-width': 1.5 }, g) };
      }
      // 3 teacher–student
      {
        const g = sv[2];
        const trail = svg('polyline', { cls: 'f-none', style: 'stroke:var(--c-ts);opacity:.35', 'stroke-width': 2 }, g);
        const link = svg('line', { cls: 'edge thin dash' }, g);
        const st = svg('circle', { r: 7, cls: 'f-acc' }, g), te = svg('circle', { r: 9, style: 'fill:var(--c-ts)' }, g);
        svg('circle', { cx: 50, cy: 160, r: 5, cls: 'f-acc' }, g); svg('text', { x: 60, y: 164, text: 'student' }, g);
        svg('circle', { cx: 140, cy: 160, r: 6, style: 'fill:var(--c-ts)' }, g); svg('text', { x: 150, y: 164, text: 'teacher' }, g);
        A.ts = { trail, link, st, te, s: [120, 70], t: [120, 70], goal: [120, 70], hist: [], last: 0 };
      }
      // 4 contrastive
      {
        const g = sv[3], lines = svg('g', {}, g), dots = svg('g', {}, g);
        const mk = (cls, r) => ({ el: svg('circle', { r, cls }, dots), ln: svg('line', { cls: 'edge thin' }, lines), a: 0, r0: 0, r: 0 });
        A.con = { anc: svg('circle', { cx: 120, cy: 80, r: 8, style: 'fill:var(--c-con)' }, dots), pos: mk('f-pos', 6), negs: Array.from({ length: 6 }, () => mk('f-neg', 5)), t0: null };
        A.con.pos.ln.classList.add('pos'); A.con.negs.forEach(n => n.ln.classList.add('rep', 'dash'));
      }
      // 5 clustering: k-means
      {
        const g = sv[4], r = U.rng(4), C = [[60, 55], [180, 60], [118, 125]], pts = [];
        for (let i = 0; i < 39; i++) { const c = C[i % 3]; pts.push({ x: c[0] + U.gauss(r) * 15, y: c[1] + U.gauss(r) * 13, el: svg('circle', { r: 4 }, g), k: -1 }); }
        const cent = [0, 1, 2].map(() => ({ x: U.tw(0), y: U.tw(0), el: svg('path', { d: 'M0,-9 L9,0 L0,9 L-9,0 Z', cls: 's-card', 'stroke-width': 2 }, g) }));
        A.clu = { pts, cent, it: 0, last: 0, r, cols: ['--c-clu', '--hl', '--acc'] };
      }
    },
    frame(t) {
      const T = t / 1000;
      { // pretext
        const p = A.pre;
        if (t - p.last > 2100) { p.last = t; const d = [90, 180, 270][Math.floor(Math.random() * 3)]; p.a.to(p.a.target + d, 900); setTimeout(() => { p.tx.textContent = `${((p.a.target % 360) + 360) % 360}°`; }, 450); }
        p.rg.setAttribute('transform', `rotate(${p.a.v.toFixed(2)} 85 85)`);
      }
      { // infomax
        const e = .5 - .5 * Math.cos(T * 2 * Math.PI / 5), ang = -.55, s1 = 1 + 1.3 * e, s2 = 1 / (1 + 1.2 * e), S = 17, ca = Math.cos(ang), sa = Math.sin(ang);
        for (const p of A.im.pts) { const u = p.a * s1 * S, v = p.b * s2 * S; p.el.setAttribute('cx', (120 + ca * u - sa * v).toFixed(1)); p.el.setAttribute('cy', (85 + sa * u + ca * v).toFixed(1)); }
        A.im.ell.setAttribute('rx', (2 * S * s1).toFixed(1)); A.im.ell.setAttribute('ry', (2 * S * s2).toFixed(1));
        A.im.ell.setAttribute('transform', `rotate(${(ang * 180 / Math.PI).toFixed(1)} 120 85)`);
      }
      { // teacher–student
        const q = A.ts;
        if (t - q.last > 650) { q.last = t; q.goal = [30 + Math.random() * 180, 20 + Math.random() * 110]; }
        q.s[0] += (q.goal[0] - q.s[0]) * .12; q.s[1] += (q.goal[1] - q.s[1]) * .12;
        q.t[0] += (q.s[0] - q.t[0]) * .025; q.t[1] += (q.s[1] - q.t[1]) * .025;
        q.hist.push(q.t.slice()); if (q.hist.length > 40) q.hist.shift();
        q.trail.setAttribute('points', q.hist.map(p => p.map(v => v.toFixed(1)).join(',')).join(' '));
        q.st.setAttribute('cx', q.s[0]); q.st.setAttribute('cy', q.s[1]); q.te.setAttribute('cx', q.t[0]); q.te.setAttribute('cy', q.t[1]);
        q.link.setAttribute('x1', q.s[0]); q.link.setAttribute('y1', q.s[1]); q.link.setAttribute('x2', q.t[0]); q.link.setAttribute('y2', q.t[1]);
      }
      { // contrastive
        const c = A.con, P = 3.6;
        if (c.t0 == null || T - c.t0 > P) {
          c.t0 = T; c.pos.a = Math.random() * 6.28; c.pos.r0 = 70; c.pos.r = 22;
          c.negs.forEach((n, i) => { n.a = i * 1.047 + Math.random() * .6; n.r0 = 26 + Math.random() * 16; n.r = 72 + Math.random() * 6; });
        }
        const u = U.ease(U.clamp((T - c.t0) / (P * .6))), fade = Math.min(U.smooth(0, .25, T - c.t0), 1 - U.smooth(P - .3, P, T - c.t0));
        const put = (n, cls) => {
          const rr = U.lerp(n.r0, n.r, u), x = 120 + rr * Math.cos(n.a), y = 80 + rr * Math.sin(n.a) * .85;
          n.el.setAttribute('cx', x.toFixed(1)); n.el.setAttribute('cy', y.toFixed(1)); n.el.setAttribute('opacity', fade.toFixed(2));
          n.ln.setAttribute('x1', 120); n.ln.setAttribute('y1', 80); n.ln.setAttribute('x2', x.toFixed(1)); n.ln.setAttribute('y2', y.toFixed(1)); n.ln.setAttribute('opacity', (fade * .5).toFixed(2));
        };
        put(c.pos); c.negs.forEach(n => put(n));
      }
      { // clustering
        const k = A.clu;
        if (t - k.last > 950) {
          k.last = t;
          if (k.it % 6 === 0) { k.cent.forEach(c => { c.x.to(20 + k.r() * 200, 700); c.y.to(15 + k.r() * 130, 700); }); k.pts.forEach(p => { p.k = -1; p.el.style.fill = 'var(--ink-3)'; }); }
          else {
            k.pts.forEach(p => { let b = 0, bd = 1e9; k.cent.forEach((c, j) => { const d = (p.x - c.x.target) ** 2 + (p.y - c.y.target) ** 2; if (d < bd) { bd = d; b = j; } }); p.k = b; p.el.style.fill = `var(${k.cols[b]})`; });
            k.cent.forEach((c, j) => { const m = k.pts.filter(p => p.k === j); if (m.length) { c.x.to(m.reduce((a, p) => a + p.x, 0) / m.length, 600); c.y.to(m.reduce((a, p) => a + p.y, 0) / m.length, 600); } });
          }
          k.it++;
        }
        k.pts.forEach(p => { p.el.setAttribute('cx', p.x.toFixed(1)); p.el.setAttribute('cy', p.y.toFixed(1)); });
        k.cent.forEach((c, j) => { c.el.setAttribute('transform', `translate(${c.x.v.toFixed(1)} ${c.y.v.toFixed(1)})`); c.el.style.fill = `var(${k.cols[j]})`; });
      }
    },
  };
})());

/* ------------------------------------------------------------ timeline -- */
Deck.register('timeline', {
  init(s) {
    const g = s.querySelector('.fig svg'), AY = 270;
    const X = y => (y < 2017 ? 50 + (y - 2016) * 200 : 300 + (y - 2017.8) * 245);
    const col = { pre: '--c-pre', im: '--c-im', ts: '--c-ts', con: '--c-con', clu: '--c-clu' };
    const items = [
      ['Jigsaw', 2016.25, 'pre', 1], ['RotNet', 2018.2, 'pre', -1], ['DeepCluster', 2018.55, 'clu', -2], ['CPC', 2018.55, 'con', 1],
      ['CPC v2', 2019.4, 'con', 1], ['CMC', 2019.45, 'con', -1], ['MoCo', 2019.87, 'con', 2], ['SeLa', 2019.88, 'clu', -1],
      ['PIRL', 2019.95, 'con', 1], ['SimCLR', 2020.12, 'con', 3], ['MoCo v2', 2020.2, 'con', -2], ['BYOL', 2020.45, 'ts', 1],
      ['SwAV', 2020.46, 'clu', -1], ['SimCLR v2', 2020.48, 'con', 2], ['WMSE', 2020.53, 'im', -3], ['SimSiam', 2020.88, 'im', 1],
      ['Barlow Twins', 2021.2, 'im', -1], ['DINO', 2021.32, 'ts', 2], ['VICReg', 2021.35, 'im', -2], ['EsViT', 2021.45, 'ts', 1],
      ['MAE', 2021.87, 'pre', -1],
    ];
    [[2016, 50], [2018, X(2018)], [2019, X(2019)], [2020, X(2020)], [2021, X(2021)], [2022, X(2022)]].forEach(([yr, x]) => {
      svg('line', { x1: x, y1: 100, x2: x, y2: 440, cls: 'edge line thin', 'stroke-dasharray': '2 6' }, g);
      svg('text', { x, y: 476, text: yr, 'text-anchor': 'middle', style: 'font:600 26px var(--serif);fill:var(--ink-3)' }, g);
    });
    svg('line', { x1: 24, y1: AY, x2: 176, y2: AY, cls: 'edge', 'stroke-width': 2.5 }, g);
    svg('line', { x1: 214, y1: AY, x2: 1392, y2: AY, cls: 'edge', 'stroke-width': 2.5 }, g);
    svg('path', { d: `M182,${AY + 10} L192,${AY - 10} M198,${AY + 10} L208,${AY - 10}`, cls: 'edge' }, g);
    const order = items.map((it, i) => [it[1], i]).sort((a, b) => a[0] - b[0]).map(p => p[1]);
    items.forEach((it, i) => {
      const [name, yr, c, lv] = it, x = X(yr), ly = AY - lv * 46, rank = order.indexOf(i);
      const off = !['im', 'con'].includes(c) || name === 'PIRL' || name === 'SimSiam' || name.includes('v2');
      const ig = svg('g', { 'data-step': 0, 'data-dim': off ? 1 : null, style: `transition-delay:${300 + rank * 85}ms` }, g);
      svg('line', { x1: x, y1: AY, x2: x, y2: ly + (lv > 0 ? 12 : -12), style: `stroke:var(${col[c]})`, 'stroke-width': 1.5, opacity: .6 }, ig);
      svg('circle', { cx: x, cy: AY, r: 7, style: `fill:var(${col[c]});stroke:var(--bg);stroke-width:2.5` }, ig);
      svg('text', { x, y: ly + (lv > 0 ? -2 : 6), text: name, 'text-anchor': 'middle', 'dominant-baseline': lv > 0 ? 'auto' : 'hanging', cls: 't-tl' }, ig);
    });
    CATS.forEach((c, i) => {
      const lg = svg('g', {}, g), x = 20 + i * 210;
      svg('circle', { cx: x, cy: 20, r: 6, style: `fill:var(${c.c})` }, lg);
      svg('text', { x: x + 14, y: 25, text: c.name.toUpperCase(), 'letter-spacing': '1.5' }, lg);
    });
  },
});
})();
