# Hands-free control: how snap detection works

- `snap.js` owns the microphone: one `getUserMedia` with echo cancellation, noise suppression and AGC off, so transients survive.
- It runs `SnapDetector` in an AudioWorklet: high-band (>2 kHz) and low-band (<700 Hz) energy per 128-sample block.
- A snap is judged ~85 ms after onset on loudness over the floor, lead over the preceding 100 ms, brightness, decay, width, and the absence of a second click (keys make two).
- Sensitivity is a slider in the sound panel (`S`).
