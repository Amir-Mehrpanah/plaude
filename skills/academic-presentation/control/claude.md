# Hands-free control: "Claude, …" requests

- The presenter says "Claude, …" (or "hey Claude, …"). The free transcript goes to `serve.py`, then to the Anthropic Messages API.
- The request carries the slide list (number, title, section, first 200 characters of notes), the current slide/build and theme, and five tools: `go_to_slide`, `step`, `set_theme`, `replay_slide`, `do_nothing`.
- `tool_choice: any` forces exactly one tool; the system prompt says to expect misheard words and to call `do_nothing` when unsure.
- The page runs the chosen action through `Deck.via`, so it is logged and "run it back" undoes it. The indicator pulses while Claude thinks.
- Enable: `ANTHROPIC_API_KEY` in the environment or a `.env` line next to `serve.py` / in the deck folder, then restart the launcher.
- The key stays in the server (`serve.py`); `.env` is gitignored and never bundled.
- Default model `claude-haiku-5-5` (latency matters on stage); `CLAUDE_MODEL` overrides.
- `CLAUDE_MOCK=1` matches title words locally for testing without a key.
- Good uses: jumping to a slide by description during questions. The fixed phrases stay faster and offline for routine navigation.
