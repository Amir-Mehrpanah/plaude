#!/usr/bin/env python3
"""Build shareable copies of the decks.

usage: python3 bundle.py DECK_FOLDER [DECK_FOLDER ...] [--out dist] [--refresh]

For each deck folder this writes (into ./dist by default)
  dist/<deck>.html  one self-contained file that works offline from file://: every local script and stylesheet,
                    KaTeX (JS, CSS and its woff2 fonts) and the Google Fonts it uses are inlined. Voice control still
                    loads its speech recogniser and model from the internet (voice.js is left as it is).
  dist/<deck>.zip   the deck folder as it is, serve.py, a launcher that serves it on localhost (so the browser remembers
                    the microphone permission), the single-file copy and a short README.txt.

Everything is read from the source folders at run time. Downloads are cached in ~/.cache/deck-bundle/, so a re-run needs no
network; --refresh downloads them again. Python 3 standard library only.
"""
import argparse
import base64
import hashlib
import html
import os
import re
import sys
import time
import urllib.parse
import urllib.request
import zipfile

ROOT = os.getcwd()
CACHE = os.path.join(os.path.expanduser('~'), '.cache', 'deck-bundle')
DIST = os.path.join(ROOT, 'dist')
# a current desktop Chrome, so Google Fonts answers with woff2 files split into unicode-range subsets
UA = 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.0.0 Safari/537.36'
MIME = {'.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf', '.otf': 'font/otf', '.svg': 'image/svg+xml',
        '.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.gif': 'image/gif', '.webp': 'image/webp',
        '.css': 'text/css', '.js': 'text/javascript'}
# never shipped in the zip: OS and editor junk, secrets, and the 41 MB offline speech model (voice.js downloads it)
JUNK = re.compile(r'(^|/)(\.DS_Store|\._.*|Thumbs\.db|desktop\.ini|__pycache__|.*\.pyc|\.env.*|\.git.*|\.idea|\.vscode|'
                  r'.*\.swp|.*~|vosk.*)(/|$)')
REFRESH = False


def log(*a):
    print(*a, file=sys.stderr)


# ------------------------------------------------------------------ downloads (cached)
def fetch(url):
    """The bytes at url, from tools/.cache/ when there (a re-run works offline)."""
    name = re.sub(r'[^\w.-]', '_', os.path.basename(urllib.parse.urlparse(url).path) or 'index')[-60:]
    path = os.path.join(CACHE, hashlib.sha1(url.encode()).hexdigest()[:16] + '-' + name)
    if os.path.exists(path) and not REFRESH:
        with open(path, 'rb') as f:
            return f.read()
    log('  download', url)
    req = urllib.request.Request(url, headers={'User-Agent': UA, 'Accept': '*/*'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            data = r.read()
    except Exception as e:  # noqa: BLE001 — explain what is missing instead of a bare traceback
        sys.exit(f'error: could not download {url} ({e}).\nThe first run needs internet; later runs use tools/.cache/.')
    os.makedirs(CACHE, exist_ok=True)
    with open(path + '.part', 'wb') as f:
        f.write(data)
    os.replace(path + '.part', path)
    return data


def is_remote(ref):
    return re.match(r'(?i)^(https?:)?//', ref) is not None


def absolute(ref, base):
    """ref resolved against base (a URL or a local directory). Returns a URL or a local path."""
    if is_remote(base) or is_remote(ref):
        return urllib.parse.urljoin(base, ref if not ref.startswith('//') else 'https:' + ref)
    return os.path.normpath(os.path.join(base, urllib.parse.unquote(ref.split('#')[0].split('?')[0])))


def load(ref):
    """bytes of a URL or local file, or None when a local file is missing"""
    if is_remote(ref):
        return fetch(ref)
    if not os.path.isfile(ref):
        return None
    with open(ref, 'rb') as f:
        return f.read()


def data_url(ref, data):
    ext = os.path.splitext(urllib.parse.urlparse(ref).path if is_remote(ref) else ref)[1].lower()
    return f'data:{MIME.get(ext, "application/octet-stream")};base64,{base64.b64encode(data).decode("ascii")}'


def base_of(ref):
    return ref if is_remote(ref) else os.path.dirname(ref)


# ------------------------------------------------------------------ CSS
URL_RE = re.compile(r'''url\(\s*(['"]?)([^'")]+)\1\s*\)''')
FACE_RE = re.compile(r'@font-face\s*\{[^}]*\}')


def inline_css(css, base, what):
    """Inline the fonts and images a stylesheet references. In @font-face only the woff2 source is kept."""
    def face(m):
        block = m.group(0)
        src = re.search(r'\bsrc\s*:\s*([^;}]+)', block)
        if not src:
            return block
        items = re.findall(r'''url\(\s*(['"]?)([^'")]+)\1\s*\)(?:\s*format\(\s*['"]?([\w-]+)['"]?\s*\))?''', src.group(1))
        if not items:
            return block
        pick = next((i for i in items if i[2] == 'woff2' or i[1].split('?')[0].endswith('.woff2')), items[0])
        ref = absolute(pick[1], base)
        data = load(ref)
        if data is None:
            log(f'  warning: {what}: font {pick[1]} not found, left as a link')
            return block
        fmt = f' format("{pick[2]}")' if pick[2] else ''
        return block[:src.start(1)] + f'url({data_url(ref, data)}){fmt}' + block[src.end(1):]

    def other(m):
        ref = m.group(2).strip()
        if ref.startswith(('data:', '#')) or ref.lower().startswith('about:'):
            return m.group(0)
        full = absolute(ref, base)
        data = load(full)
        if data is None:
            log(f'  warning: {what}: {ref} not found, left as a link')
            return m.group(0)
        return f'url({data_url(full, data)})'

    css = FACE_RE.sub(face, css)
    return URL_RE.sub(other, css)


def parse_ranges(s):
    out = []
    for part in s.split(','):
        part = part.strip().upper().replace('U+', '')
        if not part:
            continue
        if '?' in part:
            out.append((int(part.replace('?', '0'), 16), int(part.replace('?', 'F'), 16)))
        elif '-' in part:
            a, b = part.split('-')
            out.append((int(a, 16), int(b, 16)))
        else:
            out.append((int(part, 16), int(part, 16)))
    return out


def google_fonts_css(url, used):
    """Google Fonts CSS with the woff2 files inlined. Of the per-script subsets, latin is always kept and the others
    only when the deck uses a character that only they cover. Blocks that share one file (variable fonts listed once
    per weight or subset) become a single @font-face, so each file is embedded once."""
    css = fetch(url).decode('utf-8')
    faces = []
    for m in re.finditer(r'(?:/\*\s*([\w-]+)\s*\*/\s*)?@font-face\s*\{([^}]*)\}', css):
        label, body = m.group(1) or '', m.group(2)
        d = dict((k.strip().lower(), v.strip()) for k, v in re.findall(r'([\w-]+)\s*:\s*([^;]+);?', body))
        src = URL_RE.search(d.get('src', ''))
        if not src:
            continue
        faces.append({'label': label, 'd': d, 'url': src.group(2), 'family': d.get('font-family', '').strip('\'"'),
                      'style': d.get('font-style', 'normal'), 'ranges': d.get('unicode-range', 'U+0-10FFFF')})
    files = {}                                      # one entry per (family, style, file)
    for f in faces:
        e = files.setdefault((f['family'], f['style'], f['url']), {'faces': [], 'labels': []})
        e['faces'].append(f)
        e['labels'].append(f['label'])
    kept = []
    for fam_style in dict.fromkeys(k[:2] for k in files):
        group = [(k, v) for k, v in files.items() if k[:2] == fam_style]
        rank = lambda kv: (0 if 'latin' in kv[1]['labels'] else 1 if 'latin-ext' in kv[1]['labels'] else 2)
        need = set(used)
        for k, v in sorted(group, key=rank):
            ranges = [r for f in v['faces'] for r in parse_ranges(f['ranges'])]
            covers = {c for c in need if any(a <= c <= b for a, b in ranges)}
            if 'latin' in v['labels'] or covers:
                need -= covers
                kept.append((k, v))
    out, report = [], []
    for (family, style, furl), v in kept:
        weights = [int(w) for f in v['faces'] for w in re.findall(r'\d+', f['d'].get('font-weight', '400'))]
        ranges = list(dict.fromkeys(r.strip() for f in v['faces'] for r in f['ranges'].split(',')))
        d = dict(v['faces'][0]['d'])
        d['font-weight'] = f'{min(weights)} {max(weights)}' if min(weights) != max(weights) else str(min(weights))
        data = fetch(furl)
        d['src'] = f"url({data_url(furl, data)}) format('woff2')"
        d['unicode-range'] = ', '.join(ranges)
        out.append(f'/* {family} {style} ({", ".join(dict.fromkeys(v["labels"]))}) */\n@font-face {{\n'
                   + ''.join(f'  {k}: {val};\n' for k, val in d.items()) + '}')
        report.append(f'{family} {style} {"/".join(dict.fromkeys(v["labels"]))} {len(data) // 1024} KB')
    log('  fonts: ' + '; '.join(report))
    return '\n'.join(out)


# ------------------------------------------------------------------ HTML
TAG_RE = re.compile(r'<!--.*?-->|<link\b[^>]*>|<script\b([^>]*)>(.*?)</script\s*>|<img\b[^>]*>', re.S | re.I)
ATTR_RE = re.compile(r'''([^\s=/>]+)(?:\s*=\s*("[^"]*"|'[^']*'|[^\s>]+))?''')
DROP = '\0drop\0'


def attrs_of(tag):
    inner = re.sub(r'^<\w+|/?>$', '', tag.split('>', 1)[0] + '>')
    out = {}
    for k, v in ATTR_RE.findall(inner):
        out[k.lower()] = html.unescape(v[1:-1] if v[:1] in '"\'' and v else v) if v else None
    return out


def script_tag(code, name, extra=''):
    """an inline <script>; </script> inside the code is escaped. Code that HTML would still misparse
    (an <!-- next to <script) goes in as a base64 data: URL instead."""
    code = re.sub(r'(?i)</script', r'<\\/script', code)
    if '<!--' in code and re.search(r'(?i)<script', code):
        return f'<script{extra} src="data:text/javascript;base64,{base64.b64encode(code.encode()).decode()}"></script>'
    return f'<script{extra}>/* {name} */\n{code}\n</script>'


def style_tag(css, name, media):
    css = re.sub(r'(?i)</style', r'<\\/style', css)
    m = f' media="{html.escape(media)}"' if media and media != 'all' else ''
    return f'<style{m}>/* {name} */\n{css}\n</style>'


def used_chars(deck):
    chars = set(range(0x20, 0x7f))
    for dp, dn, fn in os.walk(deck):
        for f in fn:
            if f.endswith(('.html', '.js', '.css')):
                with open(os.path.join(dp, f), encoding='utf-8', errors='ignore') as fh:
                    chars |= {ord(c) for c in fh.read()}
    return chars


def build_html(deck):
    index = os.path.join(deck, 'index.html')
    with open(index, encoding='utf-8') as f:
        src = f.read()
    used = used_chars(deck)
    deferred = []

    def short(ref):
        return ref if is_remote(ref) else os.path.relpath(ref, deck)

    def sub(m):
        tag = m.group(0)
        low = tag[:7].lower()
        if tag.startswith('<!--'):
            return tag
        if low.startswith('<img'):
            a = attrs_of(tag)
            ref = a.get('src')
            if not ref or ref.startswith('data:') or is_remote(ref):
                return tag
            data = load(absolute(ref, deck))
            if data is None:
                log(f'  warning: image {ref} not found')
                return tag
            return re.sub(r'''\bsrc\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)''', lambda _: f'src="{data_url(ref, data)}"', tag, count=1)
        if low.startswith('<link'):
            a = attrs_of(tag)
            rel = (a.get('rel') or '').lower().split()
            href = a.get('href')
            if 'preconnect' in rel or 'dns-prefetch' in rel:
                return DROP                                   # nothing to connect to: it is all in the file
            if 'stylesheet' not in rel or not href:
                return tag
            full = absolute(href, deck)
            if urllib.parse.urlparse(full).netloc == 'fonts.googleapis.com':
                return style_tag(google_fonts_css(full, used), 'Google Fonts', a.get('media'))
            data = load(full)
            if data is None:
                log(f'  warning: stylesheet {href} not found, left as a link')
                return tag
            return style_tag(inline_css(data.decode('utf-8'), base_of(full), short(full)), short(full), a.get('media'))
        a = attrs_of(tag)
        ref = a.get('src')
        if not ref:
            return tag                                        # an inline script: as it is
        full = absolute(ref, deck)
        data = load(full)
        if data is None:
            log(f'  warning: script {ref} not found, left as a link')
            return tag
        keep = ''.join(f' {k}' if v is None else f' {k}="{html.escape(v)}"' for k, v in a.items()
                       if k not in ('src', 'defer', 'async', 'integrity', 'crossorigin', 'referrerpolicy', 'charset'))
        el = script_tag(data.decode('utf-8'), short(full), keep)
        is_module = (a.get('type') or '').lower() == 'module'
        if 'defer' in a and not is_module and 'async' not in a:
            # a deferred script runs after the whole document is parsed, in order, before DOMContentLoaded:
            # the same as an inline script at the very end of <body>, after everything else
            deferred.append(el)
            return DROP
        return el                                             # a classic blocking (or module) script: in place

    out = TAG_RE.sub(sub, src)
    tail = '\n'.join(deferred) + '\n'
    m = list(re.finditer(r'(?i)</body\s*>', out))
    out = out[:m[-1].start()] + tail + out[m[-1].start():] if m else out + tail
    out = re.sub(r'(?m)^[ \t]*' + re.escape(DROP) + r'[ \t]*\r?\n', '', out).replace(DROP, '')
    out = re.sub(r'(?i)(<head[^>]*>)', r'\1\n<!-- standalone copy built by tools/bundle.py: fonts, KaTeX, scripts and '
                 r'styles are inline, so it works offline. Voice control loads its speech model from the internet. -->',
                 out, count=1)
    markup = re.sub(r'(?is)<(script|style)\b[^>]*>.*?</\1\s*>', '', out)
    left = [r for r in re.findall(r'''(?<![\w-])(?:src|href)\s*=\s*["']([^"'#][^"']*)["']''', markup)
            if not re.match(r'(?i)^(https?:|data:|mailto:|javascript:|blob:)', r)]
    if left:
        log('  warning: still relative (will not work from the single file): ' + ', '.join(sorted(set(left))))
    return out


# ------------------------------------------------------------------ zip
def readme(name, title, launcher, port, lucky):
    phrases = ['"next slide"', '"previous slide"', '"run it back" (undo the last jump)', '"dark mode please"',
               '"light mode please"', '"let\'s pause here"', '"let\'s continue"']
    if lucky:
        phrases.append('"I\'m feeling lucky"')
    lines = [title, '=' * len(title), '',
             f'Simplest: double-click {name}.html. It opens in your web browser and works',
             'offline: the fonts, equations and pictures are inside that one file.', '']
    if launcher:
        lines += [f'For voice control: double-click {launcher}. It shows the slides at',
                  f'http://localhost:{port}/, where the browser remembers the microphone permission',
                  '(opened as a file, it asks again every time). Close its Terminal window to stop.',
                  'It needs Python 3 (macOS offers to install it). If macOS refuses to open it,',
                  'click Open Anyway in System Settings > Privacy & Security.',
                  'On Windows or Linux, run this in this folder instead:',
                  f'    python3 serve.py {port} {name}',
                  f'and open http://localhost:{port}/', '']
    lines += ['Keys',
              '  ?              all keys',
              '  right / space  next',
              '  left           back',
              '  o              overview of all slides',
              '  n              speaker notes',
              '  p              presenter window (notes and timer)',
              '  t              light / dark theme',
              '  f              fullscreen',
              '  s              listen for finger snaps and spoken phrases',
              '  S              snap calibration panel', '',
              'Spoken phrases (after pressing s; say them on their own)']
    row = '  '
    for i, p in enumerate(phrases):
        piece = p + (', ' if i < len(phrases) - 1 else '')
        if len(row) + len(piece) > 78:
            lines.append(row.rstrip())
            row = '  '
        row += piece
    lines += [row.rstrip(), '',
              'Finger snaps work offline. Spoken phrases need internet: the speech model',
              '(about 40 MB) is downloaded when you first press s.', '']
    return '\n'.join(lines)


def adjust_launcher(text, name):
    """the deck's launcher runs ../serve.py from inside the deck folder; in the zip it sits next to serve.py and the
    deck folder, so it serves that folder instead"""
    new, n = re.subn(r'python3\s+\.\./serve\.py\s+(\d+)\s+\.(?=\s|$)', lambda m: f'python3 serve.py {m.group(1)} {name}', text)
    if n:
        return new
    port = re.search(r'localhost:(\d+)', text)
    port = port.group(1) if port else '8765'
    log('  warning: launcher format not recognised; writing a plain one')
    return ('#!/bin/sh\n# Serves the deck at http://localhost:%s and opens it. Close this window to stop.\n'
            'cd "$(dirname "$0")" || exit 1\nURL="http://localhost:%s/"\n'
            'if curl -s -o /dev/null "$URL"; then open "$URL"; exit 0; fi\n( sleep 1; open "$URL" ) &\n'
            'exec python3 serve.py %s %s\n' % (port, port, port, name))


def build_zip(deck, name, page, zpath):
    files = []                                                # (path in zip, bytes, mode, mtime)
    launcher, port = None, '8765'
    for dp, dn, fn in os.walk(deck):
        # never pack build output (the --out folder, or the deck's own dist/): each zip would hold the previous one
        dn[:] = sorted(d for d in dn if not JUNK.search(d + '/') and os.path.abspath(os.path.join(dp, d)) != DIST
                       and not (dp == deck and d == 'dist'))
        for f in sorted(fn):
            full = os.path.join(dp, f)
            rel = os.path.relpath(full, deck).replace(os.sep, '/')
            if JUNK.search(rel) or not os.path.isfile(full):
                continue
            with open(full, 'rb') as fh:
                data = fh.read()
            mt = os.path.getmtime(full)
            if rel.startswith('start-') and rel.endswith('.command') and '/' not in rel:
                launcher = rel                                # moved to the top of the zip, next to serve.py
                text = data.decode('utf-8')
                port = (re.search(r'localhost:(\d+)', text) or re.search(r'serve\.py\s+(\d+)', text) or [None, port])[1]
                files.append((f'{name}/{rel}', adjust_launcher(text, name).encode(), 0o755, mt))
                continue
            files.append((f'{name}/{name}/{rel}', data, 0o755 if os.access(full, os.X_OK) else 0o644, mt))
    serve = next(p for p in (os.path.join(deck, 'serve.py'), os.path.join(os.path.dirname(deck), 'serve.py'),
                             os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'deck-template', 'serve.py'))
                 if os.path.isfile(p))
    with open(serve, 'rb') as fh:
        files.append((f'{name}/serve.py', fh.read(), 0o755, os.path.getmtime(serve)))
    newest = max(f[3] for f in files)                        # generated files get the newest source time: reproducible
    with open(os.path.join(deck, 'index.html'), encoding='utf-8') as fh:
        t = re.search(r'(?is)<title>(.*?)</title>', fh.read())
    title = html.unescape(t.group(1).strip()) if t else name
    lucky = any('deck:lucky' in open(os.path.join(deck, f), encoding='utf-8', errors='ignore').read()
                for f in os.listdir(deck) if f.endswith('.js') and f not in ('snap.js', 'voice.js'))
    files.append((f'{name}/README.txt', readme(name, title, launcher, port, lucky).encode(), 0o644, newest))
    files.append((f'{name}/{name}.html', page.encode('utf-8'), 0o644, newest))
    tmp = zpath + '.part'
    with zipfile.ZipFile(tmp, 'w', zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for arc, data, mode, mt in sorted(files, key=lambda f: (f[0].count('/'), f[0])):
            zi = zipfile.ZipInfo(arc, time.localtime(max(mt, 315532800))[:6])
            zi.external_attr = (0o100000 | mode) << 16
            zi.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(zi, data, compresslevel=9)
    os.replace(tmp, zpath)


# ------------------------------------------------------------------ main
def main():
    global REFRESH, DIST
    ap = argparse.ArgumentParser(description='Build standalone, shareable copies of slide decks.')
    ap.add_argument('decks', nargs='+', help='deck folders (each with an index.html)')
    ap.add_argument('--out', default='dist', help='output folder (default: ./dist)')
    ap.add_argument('--refresh', action='store_true', help='download KaTeX and the fonts again instead of using the cache')
    args = ap.parse_args()
    REFRESH = args.refresh
    DIST = os.path.abspath(args.out)
    os.makedirs(DIST, exist_ok=True)
    made = []
    for d in args.decks:
        deck = os.path.abspath(d if os.path.isabs(d) or os.path.isdir(d) else os.path.join(ROOT, d))
        if not os.path.isfile(os.path.join(deck, 'index.html')):
            sys.exit(f'error: {d}: no index.html there')
        name = os.path.basename(deck.rstrip(os.sep))
        log(f'{name}:')
        page = build_html(deck)
        hpath = os.path.join(DIST, name + '.html')
        with open(hpath + '.part', 'w', encoding='utf-8') as f:
            f.write(page)
        os.replace(hpath + '.part', hpath)
        zpath = os.path.join(DIST, name + '.zip')
        build_zip(deck, name, page, zpath)
        made += [hpath, zpath]
    print()
    for p in made:
        print(f'{os.path.getsize(p) / 1e6:6.2f} MB  {os.path.relpath(p, ROOT)}')


if __name__ == '__main__':
    main()
