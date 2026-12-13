# Hands-free control: troubleshooting

| Symptom | Cause / fix |
|---|---|
| "Microphone unavailable" though allowed | another app holds it, or file://; the toast names the exact error |
| permission asked again mid-talk | opened as a file; use the launcher |
| voice does nothing, snaps work | `voice.js` failed to load (old servers with backlog 5), or the model is still loading; the panel shows status |
| slide moved by itself | open `S`: the slide-change list shows the cause of each move |
| phrase not recognised | word not in the model's vocabulary, or said inside a sentence; check `Deck.voice.recent` |
