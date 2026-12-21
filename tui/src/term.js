// Terminal set-up undo and the exits that must run it. The tui turns on the
// alternate screen, SGR mouse reporting, bracketed paste and modifyOtherKeys; any
// way out -- /exit, Ctrl+D, SIGTERM, SIGINT (`kill -INT`; Ctrl+C is a key in raw
// mode), SIGHUP (the terminal closed) or a crash -- must turn them off again, or
// the shell is left reading mouse reports as typed text.
export const EXIT_SIGNALS = ['SIGTERM', 'SIGINT', 'SIGHUP'];

// restore() writes the undo sequences once; a second call (a signal during exit, a
// crash in an exit handler) is a no-op. Writes to a closed terminal (SIGHUP) are
// swallowed.
export function makeRestore({ out, stdin, fullscreen, onRestore = () => {} }) {
  let done = false;
  return () => {
    if (done) return false;
    done = true;
    try { onRestore(); } catch {}
    try {
      out.write('\x1b[?1000l\x1b[?1006l\x1b[?1003l');
      if (fullscreen) out.write('\x1b[?1049l');
      out.write('\x1b[?25h\x1b[?2004l\x1b[>4m\n');
    } catch {}
    try { stdin.setRawMode(false); } catch {}
    return true;
  };
}

// Every exit signal goes to onSignal(name) (the app's exit, which restores).
export function trapSignals(proc, onSignal) {
  for (const s of EXIT_SIGNALS) proc.on(s, () => onSignal(s));
}
