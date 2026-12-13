#!/usr/bin/env python3
"""Synthesise spoken test clips for voice control with macOS `say` (four accents) into ./wav plus cases.json.

usage: python3 make_clips.py [out_dir]

Each case is a command said on its own, a sentence that merely contains a command phrase (must be ignored), or a
"Claude, ..." request. Run e2e.mjs afterwards. Edit CASES when you add phrases (DECK_PHRASES); the 'lucky' cases
are an example of a deck's own phrase.
"""
import json, os, subprocess, sys

out = sys.argv[1] if len(sys.argv) > 1 else '.'
VOICES = {'us': 'Samantha', 'uk': 'Daniel', 'au': 'Karen', 'in': 'Rishi'}
CASES = [
    ('next', 'next slide'), ('next', 'okay, next slide'), ('next', 'next slide please'),
    ('prev', 'previous slide'), ('prev', 'go back'), ('undo', 'run it back'),
    ('dark', 'dark mode please'), ('light', 'light mode please'),
    ('pause', "let's pause here"), ('resume', "let's continue"),
    ('lucky', "I'm feeling lucky"), ('lucky', 'lucky puffins'),
    (None, 'on the next slide we will see the results'), (None, 'so the next slide shows the loss'),
    (None, 'this works in dark mode as well'), (None, "let's continue with the second method"),
    (None, 'the puffin is a lucky bird'), (None, "I'm feeling great about this result"),
    (None, 'we go back to the anchor and its positive'), (None, 'the gradient pushes the negatives apart'),
    (None, 'the gradient flows back through the encoder'), (None, 'the cloud of points spreads out'),
    (None, 'we clawed back two points of accuracy'), (None, 'clearly the loss goes down'),
    ('claude', 'Claude, go to the slide about temperature'), ('claude', 'Claude, show me the summary slide'),
    ('claude', 'hey Claude, go back to the SimCLR slide'),
    ('claude', 'okay Claude, switch to dark mode'), ('claude', 'Claude, take me to the MoCo slide'),
]
os.makedirs(os.path.join(out, 'wav'), exist_ok=True)
meta = []
for vk, v in VOICES.items():
    for i, (want, text) in enumerate(CASES):
        base = os.path.join(out, 'wav', f'{vk}-{i:02d}')
        subprocess.run(['say', '-v', v, '-o', base + '.aiff', text], check=True)
        subprocess.run(['afconvert', '-f', 'WAVE', '-d', 'LEI16@16000', '-c', '1', base + '.aiff', base + '.wav'], check=True)
        os.remove(base + '.aiff')
        meta.append({'file': f'wav/{vk}-{i:02d}.wav', 'voice': vk, 'want': want, 'text': text})
json.dump(meta, open(os.path.join(out, 'cases.json'), 'w'), indent=1)
print(len(meta), 'clips in', os.path.abspath(out))
