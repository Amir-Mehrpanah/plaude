// Syntax colours for one line of code, as Claude Code 2.1.354 gives them in a diff
// (captures of 2026-12-22, one file per language). It colours each line by itself, so a
// comment or string that goes on over several lines is only coloured on its first.
// colours(line, file name) -> [[text, scope or null]], scopes being the keys of SCOPE.
export const SCOPE = { K: 204, S: 81, Q: 186, N: 141, F: 148, C: 246, P: 208 };
// On an added line's green some are lighter.
export const SCOPE_ADDED = { ...SCOPE, K: 218, N: 189, C: 251, P: 223 };

const set = s => new Set(s.split(' '));
const re = s => new RegExp(s.source, s.flags.includes('y') ? s.flags : s.flags + 'y');
// Declaring words have a colour of their own, in every language but C.
const STORAGE = set('const let var function class type interface enum namespace struct func fn impl trait def');
const NUM = /(?<![\w$])(?:0[xX][\da-fA-F_]+|0[bB][01_]+|0[oO][0-7_]+|(?:\d[\d_]*\.?[\d_]*|\.\d[\d_]*)(?:[eE][+-]?\d+)?)(?:[a-zA-Z]\w*)?/;
const DQ = /"(?:\\.|[^"\\])*(?:"|$)/, SQ = /'(?:\\.|[^'\\])*(?:'|$)/, BQ = /`(?:\\.|[^`\\])*(?:`|$)/;
const SLASH = /\/\/.*|\/\*.*?(?:\*\/|$)/, HASH = /#.*/;

// The end of the bracket opened at `i`, or -1.
function closing(s, i) {
  for (let d = 0, k = i; k < s.length; k++) {
    if ('([{'.includes(s[k])) d++;
    else if (')]}'.includes(s[k]) && !--d) return k;
  }
  return -1;
}
// A string whose `${…}` or `{…}` is code again.
const holes = open => (m, x) => {
  const s = m[0]; let from = 0;
  for (let i = 0; i < s.length; i++) {
    if (s[i] === '\\') { i++; continue; }
    if (open === '{' && s.startsWith('{{', i)) { i++; continue; }
    if (!s.startsWith(open, i)) continue;
    const b = i + open.length - 1, end = open === '{' ? s.indexOf('}', i) : closing(s, b);
    if (end < 0) break;
    x.put(s.slice(from, i), 'Q'); x.put(s.slice(i, b + 1), null);
    if (open === '{') x.put(s.slice(b + 1, end), null); else x.code(s.slice(b + 1, end));
    x.put('}', null);
    from = i = end + 1; i--;
  }
  x.put(s.slice(from), 'Q');
};
// "(…)" right after a name being declared: the parameters. `all`: brackets included.
const params = all => (x, s, i) => {
  const end = s[i] === '(' ? closing(s, i) : -1;
  if (end < 0) return i;
  x.put('(', all ? 'P' : null); x.code(s.slice(i + 1, end), 'P'); x.put(')', all ? 'P' : null);
  return end + 1;
};
// A word declared after a keyword: "def f", "class A".
const named = (m, x) => { x.word(m[1]); x.put(m[2], null); x.put(m[3], 'F'); };

const JS_K = set('as async await break case catch continue debugger default delete do else export extends finally for from get if import in instanceof new of return set static switch throw try typeof while with yield satisfies');
const JS_VOID = /void(?![\w$])(?!\s*[>,;)=|{&\]]|\s*$)/; // the operator, not the type
const TS_K = set('abstract declare implements keyof override private protected public readonly infer is asserts');
const JS_F = set('Infinity NaN JSON Intl eval isFinite isNaN parseFloat parseInt decodeURI decodeURIComponent encodeURI encodeURIComponent escape unescape setTimeout setInterval clearTimeout clearInterval require BigInt64Array URIError RegExp WeakMap WeakSet DataView ArrayBuffer');
const JS_TYPES = set('any void number boolean string object never symbol bigint unknown');
const js = ts => ({
  K: ts ? new Set([...JS_K, ...TS_K]) : JS_K, F: ts ? new Set([...JS_F, ...JS_TYPES]) : JS_F, N: set('true false null undefined'),
  plain: set('this super console module exports window document global'),
  rules: [
    [SLASH, 'C'], [DQ, 'Q'], [SQ, 'Q'], [BQ, holes('${')], [JS_VOID, 'K'],
    [/(?=\/)(?<=(?:^|[=(,:[!&|?{};]|\breturn)\s*)\/(?![/*])(?:\\.|\[(?:\\.|[^\]\\])*\]|[^/\\[])+\/[a-z]*/, 'Q'],
    ...(ts ? [[/@[\w$]+/, 'C']] : []),
    [/(function)(\s*\*?\s*)([\w$]+)(?=\s*\()/, named, params(false)],
    [/(class|namespace)(\s+)([\w$]+)/, named],
    [/(?=extends\s)(?<=class\s[^{]*)(extends)(\s+)([\w$]+)/, named],
    [/(const|let|var)(\s+)([\w$]+)(?=\s*(?::[^=]+)?=\s*(?:async\s*)?(?:function\b|\([^()]*\)\s*(?::[^=]+)?=>))/, named],
    [/(?=\([^()]*\)\s*=>)(?<==\s*(?:async\s*)?)/, () => {}, params(false)],
    [/(?<![\w$.])(?!(?:if|for|while|switch|catch|with|function|return|super|await|new)\b)([\w$]+)(?=\((?:[^()]|\([^()]*\))*\)\s*(?::[^{=;]+)?\{)/, 'F', params(false)],
    [/[\w$]+(?=\??:(?!:))/, (m, x, s, i) => x.put(m[0], ts || /[{,(]\s*$|^\s*$/.test(s.slice(0, i)) ? 'F' : null)],
    [NUM, 'N'],
    [/(?<![\w$])[A-Z][a-z]+(?:[A-Z][a-z]*|\d+)*(?![\w$])/, 'F'],
    [/[\w$]+(?=\s*\()/, (m, x) => (x.known(m[0]) ? x.word(m[0]) : x.put(m[0], 'F'))],
  ],
});
const c = (more = '') => ({
  K: set('if else for while do switch case default break continue return goto sizeof new delete using namespace template typename public private protected virtual override final try catch throw operator this friend constexpr noexcept' + more),
  F: set('auto bool char const double extern float inline int long register short signed static std string unsigned vector void volatile wchar_t size_t int8_t int16_t int32_t int64_t uint8_t uint16_t uint32_t uint64_t printf fprintf sprintf snprintf scanf malloc calloc realloc free memcpy memset strlen strcmp strcpy exit abort puts putchar cout cin cerr endl'),
  N: set('NULL true false nullptr'), S: set('struct class enum union typedef'),
  rules: [
    [/^(\s*#\s*)(\w+)(.*)/, (m, x) => {
      x.put(m[1], 'C'); x.put(m[2], 'K');
      const p = /^(\s*)(<[^>]*>|"[^"]*")(.*)/.exec(m[3]);
      if (p) { x.put(p[1], 'C'); x.put(p[2], 'Q'); x.put(p[3], 'C'); } else x.put(m[3], 'C');
    }],
    [SLASH, 'C'], [DQ, 'Q'], [SQ, 'Q'], [NUM, 'N'], [/(struct|class|enum)(\s+)(\w+)/, named],
    [/(?=\w+\()(?<=^[\w:<>*&\s]*[\w>*&]\s+[*&]*)(?!(?:if|for|while|switch|return|sizeof)\b)\w+(?=\([^()]*\)\s*(?:const\s*)?(?:\{|;|$))/, 'F', params(true)],
  ],
});

const LANG = {
  py: {
    K: set('and as assert async await break continue del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield'),
    F: set('abs all any ascii bin bool breakpoint bytearray bytes callable chr classmethod compile complex delattr dict dir divmod enumerate eval exec filter float format frozenset getattr globals hasattr hash help hex id input int isinstance issubclass iter len list locals map max memoryview min next object oct open ord pow print property range repr reversed round set setattr slice sorted staticmethod str sum super tuple type vars zip'),
    N: set('None True False Ellipsis NotImplemented __debug__'), plain: set('type'),
    rules: [
      [HASH, 'C'],
      [/(?:[rRbBuU]?[fF][rR]?)(?:"""[^]*?(?:"""|$)|'''[^]*?(?:'''|$)|"(?:\\.|[^"\\])*(?:"|$)|'(?:\\.|[^'\\])*(?:'|$))/, holes('{')],
      [/(?:[rRbBuU]{1,2})?(?:"""[^]*?(?:"""|$)|'''[^]*?(?:'''|$)|"(?:\\.|[^"\\])*(?:"|$)|'(?:\\.|[^'\\])*(?:'|$))/, 'Q'],
      [/^(\s*)(@[\w.]+)(.*)/, (m, x) => { x.put(m[1], null); x.put(m[2], 'C'); x.code(m[3], 'C'); }],
      [/(def)(\s+)(\w+)/, named, params(false)],
      [/(class)(\s+)(\w+)(?:(\s*\()([\w.]+)(?=\)))?/, (m, x) => { named(m, x); if (m[4]) { x.put(m[4], null); x.put(m[5], 'F'); } }],
      [/(?<=^\s*|:\s*)(?:match|case)(?=\s[^=]*:)/, 'K'], [/(?<=\.)\w+/, null], [NUM, 'N'],
    ],
  },
  js: js(false), ts: js(true),
  json: { K: set('true false null'), rules: [[/"(?:\\.|[^"\\])*"(?=\s*:)/, 'F'], [DQ, 'Q'], [SLASH, 'C'], [/-?\d[\d.]*(?:[eE][+-]?\d+)?/, 'N']] },
  sh: {
    K: set('if then else elif fi for while until in do done case esac function select'), N: set('true false'),
    F: set('alias autoload basename bg bind break builtin caller cat cd chgrp chmod chown command compgen complete continue cp cut date dd declare df dir dirname du echo enable env eval exec exit export expr fg getopts hash head help history id jobs join kill let link ln local logout ls mapfile md5sum mkdir mkfifo mktemp mv nice nohup nproc paste popd printenv printf pushd pwd read readarray readlink readonly realpath return rm rmdir seq set sha1sum sha256sum shift shopt shuf sleep sort source split stat stty sudo suspend sync tac tail tee test time timeout times touch tr trap truncate tty type typeset ulimit umask unalias uname uniq unlink unset uptime users wait wc who whoami yes'),
    rules: [
      [/(?<=^|\s)#.*/, 'C'],
      [/"(?:\\.|[^"\\])*(?:"|$)/, (m, x) => { for (const p of m[0].split(/(\$\{[^}]*\}|\$\w+|\$[@#?*$!-])/)) x.put(p, p[0] === '$' && p.length > 1 ? null : 'Q'); }],
      [SQ, 'Q'], [/\$\{[^}]*\}|\$\w+/, null], [/[\w-]+(?=\(\)\s*\{)/, 'F'], [/[\w]*[-./=][\w./=-]*|--?[\w-]+/, (m, x) => { const w = /^\w+(?==)/.exec(m[0]); x.put(m[0], null, w); }],
    ],
  },
  css: { rules: [[/\/\*.*?(?:\*\/|$)/, 'C'], [DQ, 'Q'], [SQ, 'Q'], [/@[\w-]+/, 'K'], [/!important/, 'C'], [/[\w-]+(?=\s*:\s)/, 'F'], [/[\w-]+(?=\()/, 'F'],
    [/(?<=:[^{;]*)#[\da-fA-F]{3,8}\b/, 'N'], [/(?<![\w-])-?(?:\d+\.?\d*|\.\d+)(?:%|[a-z]+)?/, 'N'], [/[.#]?[\w-]+/, null]] },
  go: {
    K: set('break case chan continue default defer else fallthrough for go goto if import map package range return select switch'),
    F: set('bool byte complex64 complex128 error float32 float64 int int8 int16 int32 int64 rune string uint uint8 uint16 uint32 uint64 uintptr any append cap clear close complex copy delete imag len make max min new panic print println real recover'),
    N: set('true false iota nil'),
    rules: [[SLASH, 'C'], [DQ, 'Q'], [SQ, 'Q'], [/`[^`]*(?:`|$)/, 'Q'], [/(func)(\s+)(\w+)/, named, params(true)],
      [/(func)(\s+)(\([^)]*\))/, (m, x) => { x.word(m[1]); x.put(m[2], null); x.put(m[3], 'P'); }], [/(?<=\w\.)\w+/, null], [NUM, 'N']],
  },
  rs: {
    K: set('abstract as async await break continue crate do dyn else extern final for if in loop macro match mod move mut override pub ref return self Self super try union unsafe use virtual where while yield static'),
    F: set('i8 i16 i32 i64 i128 isize u8 u16 u32 u64 u128 usize f32 f64 str char bool Box Option Result String Vec Some Ok Err Copy Send Sized Sync Drop Fn FnMut FnOnce ToOwned Clone Debug PartialEq PartialOrd Eq Ord AsRef AsMut Into From Default Iterator Extend IntoIterator DoubleEndedIterator ExactSizeIterator SliceConcatExt ToString'),
    N: set('true false None'),
    rules: [[SLASH, 'C'], [/#!?\[[^\]]*\]/, 'C'], [/b?r?"(?:\\.|[^"\\])*(?:"|$)/, 'Q'], [/b?'(?:\\.[^']*|[^'\\])'/, 'Q'], [/'[a-z_]\w*/, 'N'], [/(fn|struct|enum|trait|type)(\s+)(\w+)/, named],
      [/\w+!(?=\s*[([{])/, 'F'], [/(?<=\.)\w+(?=\()/, 'F'], [NUM, 'N']],
  },
  c: c(), java: {
    K: set('abstract assert break case catch continue default do else enum extends final finally for if implements import instanceof native new package private protected public return static strictfp switch synchronized throw throws transient try var void volatile while record sealed permits yield'),
    F: set('boolean byte char double float int long short super this'), N: set('true false null'),
    rules: [[SLASH, 'C'], [DQ, 'Q'], [SQ, 'Q'], [/@\w+/, 'C'], [/(class|interface|extends|implements|new|enum)(\s+)(\w+)/, named],
      [/(?=\w+\()(?<=[\w>\]]\s+)(?<!\b(?:new|return|else|throw)\s+)\w+(?=\([^()]*\)\s*(?:throws[^{]*)?\{)/, 'F', params(true)], [/(?<=[\w>\]]\s+\w+\s*)=(?!=)/, 'K'], [NUM, 'N']],
  },
  yaml: { rules: [[/(?<=^|\s)#.*/, 'C'], [/(?<=^\s*(?:-\s+)*)[\w./][\w.\-/ ]*:(?=\s|$)/, 'F'], [DQ, 'Q'], [SQ, 'Q'], [/(?<=\s)(?:true|false|null|yes|no|on|off|-?\d+(?:\.\d+)?)(?=\s*(?:#|$))/, 'N'], [/(?<=[:-]\s+(?:\S+\s+)*)[^\s\-[\]{},|>][^\s,\]}]*/, 'Q']] },
  toml: { N: set('true false'), rules: [[HASH, 'C'], [/^\s*\[.*?\]+/, null], [/[\w.-]+(?=\s*=)/, 'F'], [DQ, 'Q'], [SQ, 'Q'], [NUM, 'N']] },
  sql: { rules: [[/--.*|\/\*.*?(?:\*\/|$)/, 'C'], [SQ, 'Q'], [/\b(?:count|sum|avg|min|max|coalesce|lower|upper|length|now|cast|abs|round|row_number|rank)(?=\s*\()/i, 'F'], [NUM, 'N'], [/[=<>*+/%-]+/, 'K'],
    [/\b(?:add|all|alter|and|as|asc|begin|between|by|case|check|commit|constraint|create|cross|default|delete|desc|distinct|drop|else|end|exists|foreign|from|full|group|having|if|in|index|inner|insert|into|is|join|key|left|like|limit|not|null|offset|on|or|order|outer|primary|references|returning|right|rollback|select|set|table|then|union|unique|update|using|values|view|when|where|with)\b/i, 'K']] },
  html: { rules: [[/<!--.*?(?:-->|$)/, 'C'], [/(<!)(\w+)(\s*)(\w*)([^>]*>)/, (m, x) => { x.put(m[1] + m[2] + m[3], 'C'); x.put(m[4], 'K'); x.put(m[5], 'C'); }],
    [/(<(script|style)\b[^>]*>)(.*?)(<\/\2>|$)/i, (m, x) => { x.put(m[1], null); x.code(m[3], null, m[2].toLowerCase() === 'style' ? 'css' : 'js'); x.put(m[4], null); }],
    [/&(?:#?\w+);/, 'N'],
    [/<\/?[\w:-]+(?:"[^"]*"|'[^']*'|[^>"'])*>?/, (m, x) => { for (const p of m[0].matchAll(/^<\/?[\w:-]+|([\w:@.-]+)(?:(\s*=\s*)("[^"]*"|'[^']*'|[^\s>"']+))?|[^]/g)) if (p[1]) { x.put(p[1], 'F'); x.put(p[2] || '', null); x.put(p[3] || '', 'Q'); } else x.put(p[0], null); }]] },
  docker: { rules: [[/^\s*#.*/, 'C'], [/^(\s*)(RUN|CMD|ENTRYPOINT)\b(.*)/i, (m, x) => { x.put(m[1], null); x.put(m[2], 'K'); x.code(m[3], null, 'sh'); }], [/^\s*[A-Z]+\b/, 'K'], [DQ, 'Q'], [/\d+(?:\.\d+)*/, 'N']] },
  md: { rules: [[/(\[)([^\]]+)(?=\]\()/, (m, x) => { x.put('[', null); x.put(m[2], 'Q'); }]] },
};
for (const l of Object.values(LANG)) {
  l.rules = l.rules.map(([r, ...rest]) => [re(r), ...rest]);
  l.words = new Map(); // word -> its scope; of two lists the later one here counts
  for (const [sc, words] of [['S', l.K ? STORAGE : []], ['F', l.F], ['N', l.N], ['K', l.K], ['S', l.S], [null, l.plain]]) for (const w of words || []) l.words.set(w, sc);
}
const WORD = /[\p{L}_$][\p{L}\d_$]*|[^]/uy, BLANK = /\s+/y;
const EXT = { py: 'py', pyi: 'py', js: 'js', mjs: 'js', cjs: 'js', jsx: 'js', ts: 'ts', tsx: 'ts', mts: 'ts', cts: 'ts', json: 'json', sh: 'sh', bash: 'sh', zsh: 'sh', css: 'css', scss: 'css', less: 'css',
  go: 'go', rs: 'rs', c: 'c', h: 'c', cc: 'c', cpp: 'c', cxx: 'c', hpp: 'c', java: 'java', yaml: 'yaml', yml: 'yaml', toml: 'toml', ini: 'toml', sql: 'sql', html: 'html', htm: 'html', xml: 'html', svg: 'html', vue: 'html', md: 'md', markdown: 'md' };

export function language(file) {
  const base = String(file).split('/').pop();
  return /^Dockerfile\b/i.test(base) ? 'docker' : EXT[/\.([^.]+)$/.exec(base)?.[1]?.toLowerCase()] || null;
}

const LONG = 2000; // a longer line (minified code) stays plain: it would take too long
export function colours(line, file) {
  const lang = language(file);
  if (!lang || line.length > LONG) return [[line, null]];
  const out = [];
  const put = (t, sc) => { if (!t) return; if (out.length && out.at(-1)[1] === sc) out.at(-1)[0] += t; else out.push([t, sc]); };
  run(line, LANG[lang], null, put);
  return out;
}
function run(s, l, base, out) {
  const scope = w => l.words.get(w) ?? null;
  const x = {
    known: w => l.words.has(w), put: (t, sc) => out(t, sc ?? base), word: w => out(w, scope(w) ?? base),
    code: (t, b = null, other) => run(t, other ? LANG[other] : l, b ?? base, out),
  };
  let i = 0;
  scan: while (i < s.length) {
    BLANK.lastIndex = i;
    const gap = i && BLANK.exec(s); // no rule starts with blanks inside a line
    if (gap) { x.put(gap[0], null); i += gap[0].length; continue; }
    for (const [r, sc, then] of l.rules) {
      r.lastIndex = i;
      const m = r.exec(s);
      if (!m || (!m[0] && !then)) continue;
      if (/^\w/.test(m[0]) && i && /\w/.test(s[i - 1])) continue;
      if (typeof sc === 'function') sc(m, x, s, i); else x.put(m[0], sc);
      const at = i + m[0].length;
      i = then ? then(x, s, at) : at;
      if (i > at || m[0]) continue scan;
    }
    WORD.lastIndex = i;
    const t = WORD.exec(s)[0];
    x.word(t); i += t.length;
  }
}
