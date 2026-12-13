# Hands-free control: overview

The user presents without a clicker. The template listens to the microphone (`s` toggles, `S` opens the panel) and moves the deck on a finger snap, on a few fixed spoken phrases, or on a free request addressed to Claude (`snap.js`, `voice.js`). Navigation between slides only ever happens on one of these, a key or a click. Builds inside a slide play on their own (`data-auto`).

| Input | Effect |
|---|---|
| finger snap | next build, or next slide when the builds are done |
| "next slide" / "previous slide", "go back" | slide forward / back |
| "run it back" | undo the last slide change (emergency back) |
| "dark mode please" / "light mode please" | theme |
| "let's pause here" / "let's continue" | failsafe: snaps and phrases do nothing in between (indicator turns amber) |
| "Claude, go to the slide about …" | Claude chooses one action from the slide list (`control=claude`) |
| a deck's own phrase (`DECK_PHRASES`) | `deck:<name>` event for the deck's script (`control=phrase`) |

- Fillers ("okay", "so", "please", "now") may stand around a phrase. A phrase inside a sentence ("on the next slide we will see…") does nothing.
- **Use only the phrases the user gives.** Keep the phrase list to what the user asked for, and show no on-screen hints about the controls.
- **Every stray move is a bug with a cause.** The `S` panel logs every slide change with its cause; read it, find the cause, add a guard, and test with clips (`control=guards`, `control=test`).
- Present from localhost (`serve.py`, the launcher `start-deck.command`), never file://. Browsers never remember microphone permission for files, and Web Speech restarts ask again mid-talk. The panel and toast explain this when the deck is opened as a file.

Further topics, routed by `control=…`: `snap`, `voice`, `phrase`, `claude`, `guards`, `test`, `trouble`.
