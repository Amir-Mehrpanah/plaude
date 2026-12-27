# Post an issue or a comment, only after a yes

- Treat every issue as public. Leave out names of people and of other projects, paths, tokens, and text from plans,
  chats or any project but `R` itself; check command output too. Say what a private folder is for, never its
  path: a hook of the user's may stop a command that names one.
- Show the user `R`, the title and the exact text, and wait for their yes to that text. "File it" said before
  they saw it is not a yes. After any change, show it again.
- Send the text on stdin, never as an argument. For `MARKER` pick a word that is on no line of the text, and check
  that before you run it: the shell runs whatever follows such a line. In a title or search write `’` for `'`.

      gh issue create -R R --title '<title>' --body-file - <<'MARKER'
      <text>
      MARKER

      gh issue comment <n> -R R --body-file - <<'MARKER'
      <text>
      MARKER

- To `create` add `--label='<label>'` with the form's label (none that has a `'` itself), else `bug` or `enhancement`, only if `gh label list -R R` has it and
  `gh api repos/R --jq .permissions.push` prints `true`.
- If it fails, look whether it was posted before you try again.
- If `gh` is missing or signed out, say once: install it from https://cli.github.com, then run `gh auth login`.
  Meanwhile give a link that opens the filled-in issue, each value URL-encoded:
  `https://github.com/R/issues/new?template=<form file>&title=<title>&<field id>=<text>`, or without a form
  `?title=<title>&body=<text>`. Leave long output out of the link and give it to paste. For a reply, give the
  issue's link and the text.
