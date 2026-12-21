// Raw terminal input -> key events. Handles CSI/SS3 sequences, kitty/xterm
// modified Enter (CSI 13;2u, CSI 27;2;13~), Alt-prefix, bracketed paste, and SGR
// mouse reports (CSI < b;x;y M/m) as { name: 'mouse', mouse: { b, x, y, up } }.
const CSI = { A: 'up', B: 'down', C: 'right', D: 'left', H: 'home', F: 'end', Z: 'tab' };
const TILDE = { 1: 'home', 2: 'insert', 3: 'delete', 4: 'end', 5: 'pageup', 6: 'pagedown', 7: 'home', 8: 'end' };
export function parseKeys(buf, state = { paste: null }) {
  const out = []; let s = buf;
  while (s.length) {
    if (state.paste !== null) {
      const e = s.indexOf('\x1b[201~');
      if (e < 0) { state.paste += s; break; }
      state.paste += s.slice(0, e); out.push({ paste: state.paste }); state.paste = null; s = s.slice(e + 6); continue;
    }
    if (s.startsWith('\x1b[200~')) { state.paste = ''; s = s.slice(6); continue; }
    let m;
    if ((m = /^\x1b\[<(\d+);(\d+);(\d+)([Mm])/.exec(s))) {
      out.push({ name: 'mouse', mouse: { b: +m[1], x: +m[2], y: +m[3], up: m[4] === 'm' } });
      s = s.slice(m[0].length); continue;
    }
    if ((m = /^\x1b\[(\d+);(\d+)u/.exec(s)) || (m = /^\x1b\[27;(\d+);(\d+)~/.exec(s))) {
      let code, mod;
      if (m[0].endsWith('u')) { code = +m[1]; mod = +m[2]; } else { mod = +m[1]; code = +m[2]; }
      const bits = mod - 1;
      const name = code === 13 ? 'return' : code === 9 ? 'tab' : code === 27 ? 'escape' : code === 127 ? 'backspace' : String.fromCharCode(code);
      out.push({ name, seq: name.length === 1 ? name : '', shift: !!(bits & 1), meta: !!(bits & 2), ctrl: !!(bits & 4) });
      s = s.slice(m[0].length); continue;
    }
    if ((m = /^\x1b\[(?:1;(\d+))?([A-DHFZ])/.exec(s))) {
      const mod = m[1] ? +m[1] - 1 : 0;
      out.push({ name: CSI[m[2]], shift: m[2] === 'Z' || !!(mod & 1), meta: !!(mod & 2), ctrl: !!(mod & 4), seq: m[0] });
      s = s.slice(m[0].length); continue;
    }
    if ((m = /^\x1b\[(\d+)(?:;(\d+))?~/.exec(s))) { out.push({ name: TILDE[m[1]] || 'unknown', seq: m[0] }); s = s.slice(m[0].length); continue; }
    if ((m = /^\x1bO([A-DHF])/.exec(s))) { out.push({ name: CSI[m[1]], seq: m[0] }); s = s.slice(3); continue; }
    if ((m = /^\x1b\[[IO]/.exec(s))) { s = s.slice(3); continue; } // focus events
    if (s[0] === '\x1b' && s.length > 1 && s[1] !== '\x1b' && s[1] !== '[') {
      const k = one(s[1]); k.meta = true; out.push(k); s = s.slice(2); continue;
    }
    if (s[0] === '\x1b') { out.push({ name: 'escape', seq: '\x1b' }); s = s.slice(1); continue; }
    const ch = String.fromCodePoint(s.codePointAt(0));
    out.push(one(ch)); s = s.slice(ch.length);
  }
  return out;
}
function one(ch) {
  const c = ch.charCodeAt(0);
  if (ch === '\r') return { name: 'return', seq: ch };
  if (ch === '\n') return { name: 'j', ctrl: true, seq: ch };
  if (ch === '\t') return { name: 'tab', seq: ch };
  if (ch === '\x7f' || ch === '\b') return { name: 'backspace', seq: ch };
  if (c < 32) return { name: String.fromCharCode(c + 96), ctrl: true, seq: ch };
  return { name: ch.toLowerCase(), seq: ch, shift: ch !== ch.toLowerCase() };
}
