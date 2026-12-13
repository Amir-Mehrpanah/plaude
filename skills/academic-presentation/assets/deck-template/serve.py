#!/usr/bin/env python3
"""Serve a deck folder on localhost with browser caching turned off, so a reload always shows the latest files.
Also relays spoken requests addressed to Claude ("Claude, go to the slide about temperature") to the Anthropic API,
which answers with one deck action. The API key stays here; the browser never sees it.

usage: python3 serve.py PORT [FOLDER]

Claude control is on when an API key is found: the ANTHROPIC_API_KEY environment variable, or a line
ANTHROPIC_API_KEY=... in a .env file next to this script or in FOLDER. Optional: CLAUDE_MODEL (default
claude-haiku-5-5, chosen for speed). CLAUDE_MOCK=1 answers with a local keyword match instead (for testing).
"""
import functools
import http.server
import json
import os
import re
import sys
import urllib.request

port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
root = sys.argv[2] if len(sys.argv) > 2 else '.'


def find_key():
    if os.environ.get('ANTHROPIC_API_KEY'):
        return os.environ['ANTHROPIC_API_KEY'].strip()
    for d in (os.path.dirname(os.path.abspath(__file__)), os.path.abspath(root)):
        p = os.path.join(d, '.env')
        if os.path.exists(p):
            for line in open(p):
                m = re.match(r'\s*ANTHROPIC_API_KEY\s*=\s*"?([^"\s]+)', line)
                if m:
                    return m.group(1)
    return None


KEY = find_key()
MODEL = os.environ.get('CLAUDE_MODEL', 'claude-haiku-5-5')
MOCK = os.environ.get('CLAUDE_MOCK') == '1'

TOOLS = [
    {'name': 'go_to_slide', 'description': 'Show a slide. Use the slide number from the list.',
     'input_schema': {'type': 'object', 'properties': {
         'slide': {'type': 'integer', 'description': 'slide number, 1-based'},
         'build': {'type': 'string', 'enum': ['first', 'last'], 'description': 'start of the slide (default) or with all builds shown'}},
         'required': ['slide']}},
    {'name': 'step', 'description': 'Move one build or one slide forward or back.',
     'input_schema': {'type': 'object', 'properties': {
         'direction': {'type': 'string', 'enum': ['next', 'previous']},
         'unit': {'type': 'string', 'enum': ['build', 'slide']}}, 'required': ['direction', 'unit']}},
    {'name': 'set_theme', 'description': 'Switch between the light and the dark theme.',
     'input_schema': {'type': 'object', 'properties': {'theme': {'type': 'string', 'enum': ['light', 'dark']}}, 'required': ['theme']}},
    {'name': 'replay_slide', 'description': 'Restart the current slide and its animations from the beginning.',
     'input_schema': {'type': 'object', 'properties': {}}},
    {'name': 'do_nothing', 'description': 'The words are not a request to control the slides, or the request is unclear.',
     'input_schema': {'type': 'object', 'properties': {'reason': {'type': 'string'}}, 'required': ['reason']}},
]

SYSTEM = ('You control a slide deck during a live talk. The presenter addressed you by name; their words come from '
          'speech recognition, so expect misheard words (e.g. "cloud" for "Claude", "info NCE" for "InfoNCE"). '
          'Map the request to exactly one tool call, using the slide list to resolve descriptions such as '
          '"the slide about temperature" or "the one with the queue". If the words are not a request to control '
          'the deck, or you are unsure which slide is meant, call do_nothing. Never guess wildly.')


def describe(req):
    lines = []
    for s in req.get('slides', []):
        t = f"{s.get('n')}. {s.get('title', '')}"
        if s.get('section'):
            t += f" [{s['section']}]"
        if s.get('notes'):
            t += f" — {s['notes'][:160]}"
        lines.append(t)
    cur = req.get('current', {})
    return ('Slides:\n' + '\n'.join(lines) +
            f"\n\nNow showing slide {cur.get('n')} ({cur.get('title', '')}), build {cur.get('step', 0)} of {cur.get('steps', 0)}. "
            f"Theme: {req.get('theme', 'light')}.\n\nThe presenter said: \"{req.get('utterance', '')}\"")


def mock(req):
    u = req.get('utterance', '').lower()
    if 'dark' in u or 'light' in u:
        return {'action': 'set_theme', 'input': {'theme': 'dark' if 'dark' in u else 'light'}}
    best, score = None, 0
    for s in req.get('slides', []):
        words = set(re.findall(r'[a-z0-9]+', s.get('title', '').lower())) - {'the', 'and', 'of', 'a', 'to', 'slide'}
        sc = sum(1 for w in words if w in u)
        if sc > score:
            best, score = s, sc
    if best:
        return {'action': 'go_to_slide', 'input': {'slide': best['n']}}
    return {'action': 'do_nothing', 'input': {'reason': 'mock: no slide title matched'}}


def ask_claude(req):
    body = {'model': MODEL, 'max_tokens': 300, 'system': SYSTEM, 'tools': TOOLS, 'tool_choice': {'type': 'any'},
            'messages': [{'role': 'user', 'content': describe(req)}]}
    r = urllib.request.Request('https://api.anthropic.com/v1/messages', data=json.dumps(body).encode(),
                               headers={'x-api-key': KEY, 'anthropic-version': '2023-06-01', 'content-type': 'application/json'})
    with urllib.request.urlopen(r, timeout=12) as resp:
        out = json.load(resp)
    for block in out.get('content', []):
        if block.get('type') == 'tool_use':
            return {'action': block['name'], 'input': block.get('input', {})}
    return {'action': 'do_nothing', 'input': {'reason': 'no tool call'}}


class Handler(http.server.SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, *args):
        pass

    def send_json(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path.startswith('/claude/status'):
            return self.send_json(200, {'enabled': bool(KEY) or MOCK, 'model': 'mock' if MOCK else MODEL})
        return super().do_GET()

    def do_POST(self):
        if not self.path.startswith('/claude/command'):
            return self.send_json(404, {'error': 'not found'})
        try:
            req = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
            if MOCK:
                return self.send_json(200, mock(req))
            if not KEY:
                return self.send_json(503, {'error': 'no ANTHROPIC_API_KEY (environment or .env)'})
            return self.send_json(200, ask_claude(req))
        except urllib.error.HTTPError as e:
            return self.send_json(502, {'error': f'Anthropic API {e.code}: {e.read()[:300].decode(errors="replace")}'})
        except Exception as e:  # noqa: BLE001 — report any failure to the page instead of dropping the request
            return self.send_json(500, {'error': str(e)})


class Server(http.server.ThreadingHTTPServer):
    # the default backlog of 5 makes some of a page's parallel requests fail now and then (a script silently missing)
    request_queue_size = 128
    daemon_threads = True


print(f'Serving {root} at http://localhost:{port}/  (close this window to stop)')
print(f'Claude control: {"mock" if MOCK else (MODEL if KEY else "off (no ANTHROPIC_API_KEY)")}')
Server(('127.0.0.1', port), functools.partial(Handler, directory=root)).serve_forever()
