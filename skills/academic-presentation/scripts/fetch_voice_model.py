#!/usr/bin/env python3
"""Download the offline speech recogniser into a deck's assets/ folder: the Vosk small English model (about 41 MB)
and vosk-browser's script (about 6 MB). Ask the user before running it.

usage: python3 fetch_voice_model.py <deck_folder>

voice.js looks for assets/vosk.js and assets/vosk-model-small-en-us-0.15.tar.gz first and only downloads them from the
internet when they are missing; local copies make voice control work without network at the venue and start faster.
Don't commit them (add assets/vosk* to .gitignore).
"""
import os, sys, urllib.request

FILES = ['https://cdn.jsdelivr.net/npm/vosk-browser@0.0.8/dist/vosk.js',
         'https://ccoreilly.github.io/vosk-browser/models/vosk-model-small-en-us-0.15.tar.gz']
deck = sys.argv[1] if len(sys.argv) > 1 else '.'
os.makedirs(os.path.join(deck, 'assets'), exist_ok=True)
for url in FILES:
    dest = os.path.join(deck, 'assets', os.path.basename(url))
    if os.path.exists(dest):
        print('already there:', dest)
        continue
    print('downloading', url)
    urllib.request.urlretrieve(url, dest + '.part')
    os.replace(dest + '.part', dest)
    print(f'{os.path.getsize(dest) / 1e6:.1f} MB -> {dest}')
