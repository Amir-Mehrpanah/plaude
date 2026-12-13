# Version control for a deck

- Make a baseline commit before a review pass.
- Do revision passes on a branch, each kind of change in its own commit.
- Merge into main when the user says so.
- Tell the user how to diff and revert. Report what changed, where, and that it was checked in the browser.
- Keep `.env` (API key), `dist/` and downloaded models out of git.
