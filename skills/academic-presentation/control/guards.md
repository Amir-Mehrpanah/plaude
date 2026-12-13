# Hands-free control: guards against stray moves

Every stray move has a cause; each known cause has a guard, and every slide change is logged with its cause (`Deck.moves`, the list in the `S` panel) so a new one can be traced:
- a snap within 650 ms of a key or click is ignored (it was the click);
- clicks on the slide are ignored while listening;
- sound only acts while the deck (or its presenter window) is the window in front (`Deck.focused()`);
- a snap within 1 s after an auto-build appeared is ignored (the build's sound, or the presenter's reaction);
- commands debounce 1.2 s;
- "let's pause here" stops everything until "let's continue".
