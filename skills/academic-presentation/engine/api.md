# Engine: the `Deck` API and events

- `Deck.go(i, step)`, `Deck.next()`, `Deck.prev()`, `Deck.replay()`, `Deck.setTheme('dark'|'light')`, `Deck.toast(msg, ms)`.
- `Deck.via(cause, fn)` runs a navigation and records its cause; every slide change lands in `Deck.moves` (time, from, to, cause), shown in the snap panel (`S`) and the console. Use it for any new input.
- `Deck.runBack()` undoes the last slide change (slide and build); `Deck.back` is its stack.
- `Deck.focused()`: the deck (or its presenter window) is the window in front; sound commands only act then.
- `Deck.view`: the window rectangle in stage coordinates, for slides that bleed past the stage.
- Event `deck:end`: on the last slide when "next" is pressed at its last build (a final slide may react).
- Event `deck:lucky` on `window`: when the presenter says "I'm feeling lucky" (a deck may react, e.g. a random draw).
