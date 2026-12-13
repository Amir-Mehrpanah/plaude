# Hands-free control: how speech recognition works

`voice.js` recognises speech offline with Vosk (vosk-browser 0.0.8 + the 41 MB small English model) and runs two recognisers on the same audio:
- a **grammar recogniser** limited to the phrases, fillers, the wake word and `[unk]`. A command said alone decodes exactly; anything else decodes with `[unk]` in it and is rejected. This removes the false triggers that a free-text recogniser + substring match gives (a phrase inside a sentence, near-misses).
- a **free recogniser** transcribing the same utterance, used to cross-check and as the text sent to Claude. A leading `[unk]` from a breath is accepted only if the free transcript is about as short as the command; when both agree, the command wins.

Details:
- The two results of one utterance are paired within ~1.2 s.
- The grammar recogniser sometimes splits an utterance in two ("[unk] claude [unk]", "[unk] slide"); segments that arrive before the free transcript are joined, not replaced.
- The wake word must open **both** transcripts; the grammar recogniser alone can hear "claude" inside other words.
- The worklet tap feeds zeros when there is no input, so utterances always end and produce final results.
- **Fallback:** if Vosk cannot load (offline and no local model) the browser's Web Speech API takes over, matched strictly (the whole utterance must be the phrase), with on-device recognition and phrase boosting where supported.
- Recogniser files: `assets/vosk.js` and `assets/vosk-model-small-en-us-0.15.tar.gz` if present, else the public copies.
- For a venue without Wi-Fi, offer `python3 <skill-dir>/scripts/fetch_voice_model.py <deck>`: a local speech model, about 47 MB to download. Ask first, and keep the files out of git.
