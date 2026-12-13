# Review a deck

Use before handing over a deck and when asked for a pass over the whole presentation. Verify in a browser:
- run the automated sweep (`pass=automated`);
- look at every slide at its last build, in light and dark (`pass=visual`);
- confirm the user will actually see the change, not a cached copy of the old script.

The passes, each routed by `pass=…`: `automated`, `visual`, `pacing`, `control` (when the presenter uses snaps or voice), `wording`, `scope`, `git`.
