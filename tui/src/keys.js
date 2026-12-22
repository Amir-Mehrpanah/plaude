// Raw terminal input -> key events. Handles CSI/SS3 sequences, kitty/xterm
// modified Enter (CSI 13;2u, CSI 27;2;13~), Alt-prefix, bracketed paste, and SGR
// mouse reports (CSI < b;x;y M/m) as { name: 'mouse', mouse: { b, x, y, up } }.
const CSI = { A: 'up', B: 'down', C: 'right', D: 'left', H: 'home', F: 'end', Z: 'tab' };
const TILDE = { 1: 'home', 2: 'insert', 3: 'delete', 4: 'end', 5: 'pageup', 6: 'pagedown', 7: 'home', 8: 'end' };
//
// A sequence can arrive split across two reads (a wheel burst: `\x1b[<0;4;` then
// `27M`). With a `state` kept across calls, an unfinished escape sequence at the end
// of `buf` is held in state.pend and finished by the next read; the caller runs
// flushKeys(state) after ESC_WAIT ms without input, so a lone Escape keypress still
// arrives. Without a `state` nothing is held.
export const ESC_WAIT = 40;
const PASTE_END = '\x1b[201~';
// An escape sequence cut short: ESC, ESC O, or ESC [ with parameter/intermediate
// bytes and no final byte yet.
const UNFINISHED = /^\x1b(?:O|\[[\x30-\x3f]*[\x20-\x2f]*)?$/;
export function parseKeys(buf, state) {
  const own = !state; if (own) state = { paste: null };
  const out = []; let s = (state.pend || '') + buf; state.pend = '';
  while (s.length) {
    if (state.paste !== null) {
      const e = s.indexOf(PASTE_END);
      if (e < 0) {
        // keep a split end marker (`\x1b[20` + `1~`) for the next read
        let k = Math.min(s.length, PASTE_END.length - 1);
        while (k && !PASTE_END.startsWith(s.slice(-k))) k--;
        state.paste += s.slice(0, s.length - k); state.pend = s.slice(s.length - k); break;
      }
      state.paste += s.slice(0, e); out.push({ paste: state.paste }); state.paste = null; s = s.slice(e + 6); continue;
    }
    if (s.startsWith('\x1b[200~')) { state.paste = ''; s = s.slice(6); continue; }
    if (!own && UNFINISHED.test(s)) { state.pend = s; break; }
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
    if ((m = /^\x1b\[(\d+)(?:;(\d+))?~/.exec(s))) {
      const mod = m[2] ? +m[2] - 1 : 0;
      out.push({ name: TILDE[m[1]] || 'unknown', shift: !!(mod & 1), meta: !!(mod & 2), ctrl: !!(mod & 4), seq: m[0] });
      s = s.slice(m[0].length); continue;
    }
    if ((m = /^\x1bO([A-DHF])/.exec(s))) { out.push({ name: CSI[m[1]], seq: m[0] }); s = s.slice(3); continue; }
    if ((m = /^\x1b\[[IO]/.exec(s))) { s = s.slice(3); continue; } // focus events
    if (s[0] === '\x1b' && s.length > 1 && s[1] !== '\x1b' && s[1] !== '[') {
      const k = one(s[1]); k.meta = true; out.push(k); s = s.slice(2); continue;
    }
    if (s[0] === '\x1b') { out.push({ name: 'escape', seq: '\x1b' }); s = s.slice(1); continue; }
    const ch = String.fromCodePoint(s.codePointAt(0));
    // `burst`: read together with other characters, so it is text and answers no prompt:
    // { text } of them all.
    const k = one(ch), last = out.at(-1); s = s.slice(ch.length);
    if (ch >= ' ' && ch !== '\x7f') { k.plain = true; if (last?.plain) { k.burst = last.burst ||= { text: last.seq }; k.burst.text += ch; } }
    out.push(k);
  }
  return out;
}
// What a held sequence means once no more input came: ESC is Escape, ESC O and
// ESC [ are Alt+O and Alt+[, and a longer cut CSI sequence (half a mouse report)
// is dropped rather than typed. An unfinished paste stays open.
export function flushKeys(state) {
  if (!state?.pend || state.paste !== null) return [];
  const s = state.pend; state.pend = '';
  if (s === '\x1b') return [{ name: 'escape', seq: s }];
  if (s.length === 2) { const k = one(s[1]); k.meta = true; return [k]; }
  return [];
}
function one(ch) {
  const c = ch.charCodeAt(0);
  if (ch === '\r') return { name: 'return', seq: ch };
  if (ch === '\n') return { name: 'j', ctrl: true, seq: ch };
  if (ch === '\t') return { name: 'tab', seq: ch };
  if (ch === '\x7f' || ch === '\b') return { name: 'backspace', seq: ch };
  if (c === 31) return { name: '_', ctrl: true, seq: ch };
  if (c < 32) return { name: String.fromCharCode(c + 96), ctrl: true, seq: ch };
  return { name: ch.toLowerCase(), seq: ch, shift: ch !== ch.toLowerCase() };
}
